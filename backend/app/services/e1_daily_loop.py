"""E1 日更闭环的薄封装：定稿校验 → 推荐记账 → 到期复盘。

策略逻辑一行都不在这里：推荐复用 `beginner_picks.build_beginner_picks`，
记账/结算复用 `beginner_pick_review.attach_review / settle_log`。本模块只负责
把「什么时候允许跑、跑完记什么、失败为什么」讲清楚，供盘后管道和 CLI 共用：

1. `as_of` 必须等于最新定稿日（`kline_daily` 最大分区）；
2. `kline_daily_enriched` 不得落后于日 K（否则指标没算完）；
3. 目标日是「今天」且未过 15:05 一律拒绝 —— 不写账本；
4. 记账走 `attach_review`（内部 `pin_or_restore` + `save_snapshot_if_absent`
   幂等：同一定稿日重复跑不会改已定版名单，只补结算字段）；
5. 复盘走 `settle_log`（可卖日 +5% / 最多 20 日）。

`run_and_review` 不抛异常：返回 `status=written|skipped|failed` + 原因，
让盘后管道能把 E1 步骤结果写进任务结果里，失败不再静默。
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from app.market_time import CN_TZ, is_close_final

logger = logging.getLogger(__name__)


class E1NotReady(RuntimeError):
    """定稿条件不满足：跳过并记录原因，不写账本。"""


def _partitions(base: Path) -> list[date]:
    out: list[date] = []
    if not base.exists():
        return out
    for name in base.glob("date=*"):
        try:
            out.append(date.fromisoformat(name.name[5:]))
        except ValueError:
            continue
    return sorted(out)


def latest_final_day(data_dir: Path) -> tuple[date, date]:
    """(日 K 最新定稿日, enriched 最新日)。"""
    kline = _partitions(Path(data_dir) / "kline_daily")
    enriched = _partitions(Path(data_dir) / "kline_daily_enriched")
    if not kline:
        raise E1NotReady("kline_daily 无任何分区，先跑盘后管道")
    if not enriched:
        raise E1NotReady("kline_daily_enriched 无分区，先跑 indicators 管道")
    return kline[-1], enriched[-1]


def check_final(day: date, now: datetime | None = None) -> None:
    """目标日必须已收盘定稿：未来日 / 今日未过 15:05 一律拒绝。"""
    now = now or datetime.now(CN_TZ)
    if day > now.date():
        raise E1NotReady(f"{day} 是未来日期，拒绝")
    if day == now.date() and not is_close_final(now):
        raise E1NotReady(f"{day} 是今日且未到 15:05，当日 K 未定稿，拒绝出推荐")


def resolve_target(data_dir: Path, as_of: str | date | None = None) -> date:
    """校验并返回本次可用的定稿日；不满足条件抛 E1NotReady。"""
    latest, latest_enriched = latest_final_day(data_dir)
    target = as_of if isinstance(as_of, date) else (
        date.fromisoformat(as_of) if as_of else latest
    )
    check_final(target)
    if target != latest:
        raise E1NotReady(
            f"指定日 {target} 不是最新定稿日（最新 {latest}）；补历史请用回放工具，不在此造数"
        )
    if latest_enriched != latest:
        raise E1NotReady(
            f"enriched 最新 {latest_enriched} 落后于日 K {latest}，先跑 run_pipeline(new_dates_only=True)"
        )
    return target


def run_once(
    repo: Any,
    data_dir: Path,
    as_of: str | date | None = None,
    rebuild: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """对最新定稿日跑 E1 推荐并写账本（等价 CLI `run`）；dry_run 只算不写。"""
    from app.services.beginner_picks import build_beginner_picks
    from app.services.beginner_pick_review import attach_review

    data_dir = Path(data_dir)
    target = resolve_target(data_dir, as_of)
    payload = build_beginner_picks(repo, data_dir)
    if str(payload.get("as_of")) != target.isoformat():
        raise E1NotReady(
            f"推荐 as_of={payload.get('as_of')} 与目标 {target} 不一致，中止（疑似混用旧分区）"
        )
    if dry_run:
        return payload
    if rebuild:
        # 仅当当日定稿数据事后被纠正时用；正常日更绝不带这个开关。
        from app.services.beginner_pick_review import overwrite_snapshot

        overwrite_snapshot(data_dir, payload)
    attach_review(repo, data_dir, payload)
    return payload


def review_log(repo: Any, data_dir: Path) -> dict[str, Any]:
    """结算所有到期名单并返回完整账本（CLI 展示用）。"""
    from app.services.beginner_pick_review import settle_log

    return settle_log(repo, Path(data_dir))


def review_once(repo: Any, data_dir: Path) -> dict[str, Any]:
    """结算所有到期名单（等价 CLI `review`），返回摘要而非全量日志。"""
    from app.services.beginner_pick_review import summarize

    log = review_log(repo, Path(data_dir))
    sessions = [s for s in log.get("sessions") or [] if isinstance(s, dict)]
    settled_picks = sum(
        1
        for s in sessions
        for p in (s.get("picks") or [])
        if isinstance(p, dict) and p.get("status") == "settled"
    )
    return {
        "sessions": len(sessions),
        "settled_picks": settled_picks,
        "stats": summarize(log),
    }


def _picks_brief(payload: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in payload.get("picks") or []:
        if not isinstance(row, dict):
            continue
        out.append({
            "symbol": row.get("symbol"),
            "name": row.get("name"),
            "signal_close": row.get("close") if row.get("close") is not None else row.get("signal_close"),
        })
    return out


def run_and_review(repo: Any, as_of: str | date | None = None) -> dict[str, Any]:
    """盘后管道调用入口：能跑就记账，跑不了记原因；复盘总是尽力结算。

    返回字段写入管道结果（job_store 可见）：
      status  : written（有票或无票都已落库） / skipped（未定稿等） / failed（异常）
      as_of / verdict / pick_count / picks / reason / review / elapsed_ms
    """
    started = time.monotonic()
    data_dir = Path(repo.store.data_dir)
    result: dict[str, Any] = {
        "status": "skipped",
        "as_of": None,
        "verdict": None,
        "pick_count": 0,
        "picks": [],
        "reason": None,
        "review": None,
    }

    try:
        payload = run_once(repo, data_dir, as_of=as_of)
    except E1NotReady as exc:
        result["reason"] = str(exc)
        logger.warning("e1_daily skipped: %s", exc)
    except Exception as exc:  # noqa: BLE001
        result["status"] = "failed"
        result["reason"] = f"{type(exc).__name__}: {exc}"
        logger.exception("e1_daily failed")
    else:
        result.update({
            "status": "written",
            "as_of": payload.get("as_of"),
            "verdict": payload.get("verdict"),
            "pick_count": len(payload.get("picks") or []),
            "picks": _picks_brief(payload),
        })
        logger.info(
            "e1_daily written: as_of=%s verdict=%s picks=%d",
            result["as_of"], result["verdict"], result["pick_count"],
        )

    # 复盘独立于「今日推荐」：即使今天未定稿（如盘中/数据未到），
    # 到期名单仍应尽力结算，否则阈值验证会停摆。
    try:
        result["review"] = review_once(repo, data_dir)
    except Exception as exc:  # noqa: BLE001
        result["review"] = {"error": f"{type(exc).__name__}: {exc}"}
        logger.exception("e1_daily review failed")
        if result["status"] != "failed":
            result["status"] = "failed"
            result["reason"] = result["reason"] or f"review: {exc}"

    result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return result
