"""E1 日更闭环 CLI：定稿日推荐 → 记账 → 复盘到期名单。

只用定稿日 K（kline_daily / kline_daily_enriched），读的都是盘后落盘分区；
策略逻辑不在这里，直接复用 `beginner_picks.build_beginner_picks` 与
`beginner_pick_review`（归档 + 结算），本脚本只负责定稿校验、串起来、打印。

用法：
    python tools/e1_daily.py run                 # 对最新定稿日跑推荐并记账
    python tools/e1_daily.py run --as-of 2026-12-04
    python tools/e1_daily.py run --dry-run       # 只算不写账本
    python tools/e1_daily.py review              # 结算所有到期名单并打印
    python tools/e1_daily.py review --limit 10
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.tickflow.repository import DataStore, KlineRepository  # noqa: E402


def _repo(data_dir: Path) -> KlineRepository:
    return KlineRepository(DataStore(data_dir))


def _fmt_pct(value) -> str:
    try:
        return f"{float(value) * 100:.2f}%"
    except (TypeError, ValueError):
        return "—"


def _print_session(session: dict) -> None:
    print(f"\n[账本 as_of={session.get('as_of')}]")
    print(f"  verdict   : {session.get('verdict')}   pick_mode={session.get('pick_mode')}")
    print(f"  csi_band  : {session.get('csi_band')}   g1={session.get('g1')}")
    for gate in session.get("gates") or []:
        print(f"  闸门 {gate.get('id'):<14} ok={gate.get('ok')}  {gate.get('detail')}")
    print(f"  漏斗      : {json.dumps(session.get('funnel') or {}, ensure_ascii=False)}")
    picks = session.get("picks") or []
    print(f"  名单      : {len(picks)} 只")
    for p in picks:
        price = p.get("signal_close")
        if price is None:
            price = p.get("close")
        print(
            f"    {p.get('symbol')} {p.get('name')} "
            f"信号价={price} dd60={_fmt_pct(p.get('dd60'))} "
            f"amt_q={p.get('amt_q')} 量比={p.get('vol_ratio_5d')}"
        )
        for reason in (p.get("reasons") or [])[:5]:
            print(f"      · {reason}")
        if p.get("status"):
            print(
                f"      复盘: status={p.get('status')} tp_hit={p.get('tp_hit')} "
                f"tp_date={p.get('tp_date')} 检查天数={p.get('tp_checked_days')}"
            )
    print(f"  settled   : {session.get('settled')}   buy_date={session.get('buy_date')}")


def cmd_run(args) -> int:
    data_dir = Path(args.data_dir)
    repo = _repo(data_dir)
    from app.services import e1_daily_loop

    try:
        payload = e1_daily_loop.run_once(
            repo, data_dir, as_of=args.as_of, rebuild=args.rebuild, dry_run=args.dry_run,
        )
    except e1_daily_loop.E1NotReady as exc:
        raise SystemExit(str(exc)) from exc
    from app.services.beginner_pick_review import load_log_readonly

    target = payload.get("as_of")
    print(f"定稿日 {target}：信号价=当日收盘（15:05 后定稿分区）")
    print(f"规则：次日开盘买（涨超 {payload.get('open_gap_skip')} 不追）、买入当天不可卖、"
          f"下一交易日起挂 +{payload.get('take_profit')}，否则最多 {payload.get('hold_trading_days')} 个交易日")
    print(f"headline：{payload.get('headline')}")
    print(f"signal_note：{payload.get('signal_note')}")

    if args.dry_run:
        tmp = dict(payload)
        _print_session({"as_of": tmp.get("as_of"), "verdict": tmp.get("verdict"),
                        "pick_mode": tmp.get("pick_mode"), "csi_band": tmp.get("csi_band"),
                        "g1": tmp.get("g1"), "gates": tmp.get("gates"),
                        "funnel": tmp.get("funnel"), "picks": tmp.get("picks"), "settled": None})
        print("\ndry-run：未写账本")
        return 0

    if args.rebuild:
        print("已按当前定稿数据重定版当日快照（--rebuild）")

    log = load_log_readonly(data_dir)
    session = next((s for s in log.get("sessions") or [] if s.get("as_of") == target), None)
    if session is None:
        raise SystemExit("账本写入后未找到该 as_of 的 session，写入失败")
    _print_session(session)
    print(f"\n已写入 {data_dir / 'user_data' / 'tickflow.db'} :: beginner_sessions(as_of={target})")
    return 0


def _review_state(pick: dict) -> str:
    status = pick.get("status")
    if status is None:
        return "待成交/待数据"
    if status == "skipped_gap":
        return "未成交(高开超限)"
    if status == "pending":
        return "待成交/待数据"
    if pick.get("tp_hit") is True:
        return "命中(+5%止盈)"
    checked = int(pick.get("tp_checked_days") or 0)
    if checked >= 20:
        return "未命中(20日到期)"
    if checked > 0:
        return f"仍持有({checked}/20)"
    return "仍持有"


def cmd_review(args) -> int:
    data_dir = Path(args.data_dir)
    repo = _repo(data_dir)
    from app.services import e1_daily_loop
    from app.services.beginner_pick_review import summarize

    log = e1_daily_loop.review_log(repo, data_dir)
    sessions = [s for s in log.get("sessions") or [] if isinstance(s, dict)]
    sessions.sort(key=lambda s: str(s.get("as_of") or ""), reverse=True)
    if args.as_of:
        sessions = [s for s in sessions if s.get("as_of") == args.as_of]

    print("as_of      | symbol     | 信号价 | 买入开盘 | 状态                | tp日期     | 检查天 | T+1 vs 买入")
    shown = 0
    for session in sessions:
        for pick in session.get("picks") or []:
            if shown >= args.limit:
                break
            print(
                f"{session.get('as_of'):<10} | {pick.get('symbol'):<10} | "
                f"{str(pick.get('signal_close')):<6} | {str(pick.get('buy_open')):<8} | "
                f"{_review_state(pick):<18} | {str(pick.get('tp_date') or '—'):<10} | "
                f"{str(pick.get('tp_checked_days') or 0):<6} | {_fmt_pct(pick.get('tplus1_vs_buy'))}"
            )
            shown += 1
        if shown >= args.limit:
            break
    if shown == 0:
        print("（所选范围内没有带名单的已归档推荐日）")

    stats = summarize(log)
    counts: dict[str, int] = {}
    for session in sessions:
        for pick in session.get("picks") or []:
            state = _review_state(pick)
            key = state.split("(")[0]
            counts[key] = counts.get(key, 0) + 1
    print("\n按「可卖日 +5% / 最多 20 日」口径：")
    for key in ("命中", "未命中", "未成交", "仍持有", "待成交/待数据"):
        if key in counts:
            print(f"  {key}: {counts[key]}")
    print(f"\n账本合计：日志 {stats['days_logged']} 天，已结算且有名单 {stats['days_settled']} 天，"
          f"结算票 {stats['picks_settled']}，空仓日 {stats['empty_days']}")
    print(f"（参考）次日收盘红 {stats['next_close_win']}/{stats['picks_settled']}"
          f" = {_fmt_pct(stats['next_close_win_rate'])}"
          "，这是记录字段，不是止盈命中率，别当胜率用")
    print(f"规则变更门槛：{stats['rule_change']['note']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="E1 日更闭环")
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="对最新定稿日跑推荐并记账")
    run.add_argument("--as-of", help="指定定稿日（必须是最新定稿日）")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--rebuild", action="store_true",
                     help="按当前定稿数据重定版当日快照（仅数据口径被纠正时用）")
    run.set_defaults(func=cmd_run)

    rev = sub.add_parser("review", help="结算到期名单并打印")
    rev.add_argument("--as-of", help="只看某一天")
    rev.add_argument("--limit", type=int, default=20)
    rev.set_defaults(func=cmd_review)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
