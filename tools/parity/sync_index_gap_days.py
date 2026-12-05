"""补指数日 K 缺口（kline_index_daily / kline_index_enriched）。

只走盘后定稿口径：TickFlow 批量日 K（adjust=none），覆盖指定交易日的指数分区；
不做盘中写入（今日且未到 15:05 直接拒绝）。

用法：
    python tools/parity/sync_index_gap_days.py --days 2026-12-02,2026-12-03 --dry-run
    python tools/parity/sync_index_gap_days.py --days 2026-12-02,2026-12-03

标的池取最近一个已有指数分区里的 symbol 集合（与看板/闸门实际使用的指数一致），
避免重新拉取 instruments 维表。
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

import polars as pl  # noqa: E402

from app.market_time import CN_TZ, is_close_final  # noqa: E402
from app.tickflow.capabilities import Cap, CapabilityLimits, CapabilitySet  # noqa: E402
from app.tickflow.repository import DataStore, KlineRepository  # noqa: E402

CLOSE_FINAL = time(15, 5)


def _index_symbols(data_dir: Path) -> list[str]:
    base = data_dir / "kline_index_daily"
    parts = sorted(base.glob("date=*"))
    if not parts:
        raise SystemExit("kline_index_daily 无任何分区，无法推断指数标的池")
    df = pl.read_parquet(parts[-1] / "part.parquet")
    syms = sorted({str(s) for s in df["symbol"].to_list()})
    print(f"标的池: {len(syms)} 只指数（取自 {parts[-1].name}）", flush=True)
    return syms


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", required=True, help="逗号分隔交易日，如 2026-12-02,2026-12-03")
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    days = [date.fromisoformat(x.strip()) for x in args.days.split(",") if x.strip()]
    now = datetime.now(CN_TZ)
    for day in days:
        if day >= now.date() and not (day == now.date() and is_close_final(now)):
            raise SystemExit(f"拒绝写入未定稿日 {day}（今日且未到 15:05，或未来日）")

    symbols = _index_symbols(data_dir)
    if args.dry_run:
        print("dry-run: 不拉取")
        return 0

    from app.services import index_sync

    capset = CapabilitySet({Cap.KLINE_DAILY_BATCH: CapabilityLimits(rpm=60, batch=100)})
    repo = KlineRepository(DataStore(data_dir))

    for day in days:
        start = datetime.combine(day, time(0, 0), tzinfo=CN_TZ)
        end = datetime.combine(day, CLOSE_FINAL, tzinfo=CN_TZ)
        print(f"\n=== {day} 指数日K ===", flush=True)
        rows = index_sync.sync_and_persist_index_daily(
            repo, capset,
            start_date=start, end_date=end,
            symbols_override=symbols,
        )
        part = data_dir / "kline_index_daily" / f"date={day.isoformat()}" / "part.parquet"
        n = pl.read_parquet(part).height if part.exists() else 0
        print(f"{day}: 拉取 {rows} 行, 分区 {n} 行", flush=True)

    last = sorted((data_dir / "kline_index_daily").glob("date=*"))[-1].name
    last_enr = sorted((data_dir / "kline_index_enriched").glob("date=*"))[-1].name
    print(f"\n最新指数分区: {last} / enriched: {last_enr}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
