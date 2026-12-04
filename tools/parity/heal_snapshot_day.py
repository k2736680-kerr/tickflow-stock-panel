"""自愈单个「盘中快照」日 K 分区：用定稿历史日 K 重写该日。

用法（在任意目录执行，需用 backend venv 的 python）：
    python tools/parity/heal_snapshot_day.py --day 2026-12-02 --dry-run
    python tools/parity/heal_snapshot_day.py --day 2026-12-02

流程：
1. 校验分区确实是盘中快照（max(quote_ts) 早于当日 15:00），否则默认拒绝；
2. 把脏分区拷到仓库外备份目录并写 SHA256；
3. 删除脏分区；
4. 用批量历史日 K（adjust=none，同一 tickflow 通道）重拉当日，merge-upsert 落盘；
5. 打印行数 / quote_ts / 单只抽样，供对拍复核。

只写目标日的 kline_daily 分区，不动 enriched、不动数据源配置。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

import polars as pl  # noqa: E402

from app.market_time import CN_TZ  # noqa: E402

CLOSE_CUTOFF_HOUR = 15  # 当日 15:00 视为收盘定稿线


def _cutoff_ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, CLOSE_CUTOFF_HOUR, 0,
                        tzinfo=CN_TZ).timestamp() * 1000)


def _partition(data_dir, day: date):
    return data_dir / "kline_daily" / f"date={day.isoformat()}" / "part.parquet"


def _sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _cn_symbols(data_dir) -> list[str]:
    files = sorted((data_dir / "instruments").glob("**/*.parquet"))
    if not files:
        raise SystemExit("instruments 为空，无法确定标的池")
    df = pl.concat([pl.read_parquet(f) for f in files], how="diagonal_relaxed")
    syms = {str(s) for s in df["symbol"].to_list() if str(s).endswith((".SH", ".SZ", ".BJ"))}
    return sorted(syms)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="要自愈的交易日，如 2026-12-02")
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    ap.add_argument("--backup-dir",
                    default=r"D:\AutoTestTools\Projects\stockdesk-backup\p1-dirty")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true", help="分区不是快照也重写")
    ap.add_argument("--batch", type=int, default=100, help="每批标的数（none 档上限 100）")
    ap.add_argument("--rpm", type=int, default=60, help="每分钟批次数（none 档 60）")
    ap.add_argument("--retry-rounds", type=int, default=2, help="限频缺票的补拉轮数")
    ap.add_argument("--retry-rpm", type=int, default=30, help="补拉轮使用的保守 rpm")
    args = ap.parse_args()

    day = date.fromisoformat(args.day)
    data_dir = Path(args.data_dir)
    part = _partition(data_dir, day)
    df = None
    qts = None

    if part.exists():
        df = pl.read_parquet(part)
        qts = df["quote_ts"].max() if "quote_ts" in df.columns else None
        qts = int(qts) if qts is not None else None
        is_snapshot = qts is not None and qts < _cutoff_ms(day)
        print(f"分区: {part}")
        print(f"  行数={df.height}  quote_ts={qts}  判为快照={is_snapshot}")
        if not is_snapshot and not args.force:
            raise SystemExit("该分区不像盘中快照（quote_ts 缺失或已过 15:00），拒绝重写；确需重写加 --force")
    else:
        print(f"分区不存在（可能上一轮已删）: {part}；跳过快照校验与备份，直接重拉", flush=True)

    if args.dry_run:
        print("dry-run: 不备份、不删除、不拉取")
        return 0

    # 1) 备份脏分区（仓库外）
    if df is not None:
        backup_dir = Path(args.backup_dir) / day.isoformat()
        backup_dir.mkdir(parents=True, exist_ok=True)
        bak = backup_dir / "part.parquet"
        shutil.copy2(part, bak)
        meta = {
            "day": day.isoformat(),
            "rows": df.height,
            "quote_ts": qts,
            "sha256": _sha256(bak),
            "source": str(part),
        }
        (backup_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已备份: {bak} (sha256={meta['sha256'][:16]}…)")

        # 2) 删除脏分区，保证重写后不残留旧快照行
        part.unlink()

    # 3) 用定稿历史日 K 重拉当日（与盘后管道同一路径：TickFlow 批量日 K, adjust=none）
    #    显式走 kline_sync.sync_daily_batch，而不是 sync_and_persist_daily_batch：
    #    后者会读 preferences（本机当前是 stocksdk），换源会破坏与基线一致的口径。
    from app.services import kline_sync
    from app.tickflow.repository import DataStore, KlineRepository

    symbols = _cn_symbols(data_dir)
    print(f"标的池 A 股 {len(symbols)} 只; 批量 {args.batch} 只/次, {args.rpm} 次/分", flush=True)
    print("数据源: TickFlow free-api, adjust=none（与历史分区同源）", flush=True)

    repo = KlineRepository(DataStore(data_dir))
    start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=CN_TZ)
    end = datetime(day.year, day.month, day.day, 15, 5, tzinfo=CN_TZ)

    def _progress(cur: int, tot: int) -> None:
        print(f"  批次 {cur}/{tot}", flush=True)

    fetched = kline_sync.sync_daily_batch(
        symbols, batch_size=args.batch, rpm=args.rpm,
        start_time=start, end_time=end, on_chunk_done=_progress)

    # free-api 60/min 硬限频会随机拒掉几批（实测 56 批里掉 3 批 ≈300 只）。
    # 按「已拿到的 symbol」补拉，最多 args.retry_rounds 轮，避免缺票被当成"当日无数据"。
    frames = [fetched] if fetched.height else []
    for rnd in range(1, args.retry_rounds + 1):
        got = set(pl.concat(frames, how="diagonal_relaxed")["symbol"].to_list()) if frames else set()
        pending = [s for s in symbols if s not in got]
        if not pending:
            break
        print(f"  补拉第 {rnd} 轮: 缺 {len(pending)} 只, rpm={args.retry_rpm}", flush=True)
        more = kline_sync.sync_daily_batch(
            pending, batch_size=args.batch, rpm=args.retry_rpm,
            start_time=start, end_time=end)
        if more.height:
            frames.append(more)

    if not frames:
        raise SystemExit("拉取为空，自愈失败（备份仍在，可重试）")
    fetched = pl.concat(frames, how="diagonal_relaxed").unique(
        subset=["symbol", "date"], keep="last").filter(pl.col("date") == day)
    if fetched.is_empty():
        raise SystemExit(f"拉取结果不含 {day}，自愈失败")

    missing = sorted(set(symbols) - set(fetched["symbol"].to_list()))
    print(f"未取到 {len(missing)} 只（无当日成交/停牌或仍被限频）: {missing[:10]}", flush=True)

    repo.append_daily(fetched)
    rows = fetched.height
    print(f"写入 {rows} 行", flush=True)

    if not part.exists():
        raise SystemExit("重写后分区仍不存在，自愈失败")
    new_df = pl.read_parquet(part)
    new_qts = int(new_df["quote_ts"].max()) if "quote_ts" in new_df.columns and new_df.height else None
    print(f"重写后: 行数={new_df.height}  quote_ts={new_qts} (None=历史批量写入，符合预期)")
    sample = new_df.filter(pl.col("symbol") == "300270.SZ")
    if sample.height:
        print(f"抽样 300270.SZ: close={sample['close'][0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
