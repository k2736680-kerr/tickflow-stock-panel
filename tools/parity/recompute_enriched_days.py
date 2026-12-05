"""按日期区间重算 kline_daily_enriched（修复 adj_factor 形态后使用）。

只重写指定日期的 enriched 分区，日 K 分区一律不动；写前把旧分区备份到
`stockdesk-backup/enriched-dirty/<date>/`。同一天若原分区混有港股/美股行
（旧多市场分区），保留这些行，只替换 A 股行。

用法：
    python tools/parity/recompute_enriched_days.py --days 2026-11-04:2026-12-01
    python tools/parity/recompute_enriched_days.py --days 2026-11-04:2026-12-01 --dry-run
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import polars as pl

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.enriched_generation import EnrichedPublication  # noqa: E402
from app.indicators.pipeline import (  # noqa: E402
    _load_factors,
    _select_storage_cols,
    compute_enriched,
)
from app.parquet import scan_daily_parquet, scan_parquet_compat  # noqa: E402
from app.share_capital import load_share_history  # noqa: E402

CN_SUFFIX = [".SH", ".SZ", ".BJ"]


def _is_cn(col: str = "symbol") -> pl.Expr:
    return pl.col(col).str.slice(-3).is_in(CN_SUFFIX)


def _parse_days(text: str) -> list[date]:
    if ":" in text:
        a, b = text.split(":", 1)
        start, end = date.fromisoformat(a), date.fromisoformat(b)
        out: list[date] = []
        cur = start
        while cur <= end:
            out.append(cur)
            cur += timedelta(days=1)
        return out
    return [date.fromisoformat(x) for x in text.split(",") if x.strip()]


def _daily_dates(data_dir: Path) -> list[date]:
    out: list[date] = []
    for p in (data_dir / "kline_daily").glob("date=*"):
        try:
            out.append(date.fromisoformat(p.name[5:]))
        except ValueError:
            continue
    return sorted(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", required=True, help="如 2026-11-04:2026-12-01 或 逗号分隔")
    ap.add_argument("--data-dir", default=str(REPO_ROOT / "data"))
    ap.add_argument("--backup-dir", default=str(REPO_ROOT.parent / "stockdesk-backup" / "enriched-dirty"))
    ap.add_argument("--warmup-days", type=int, default=120)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    want = [d for d in _parse_days(args.days) if d in set(_daily_dates(data_dir))]
    if not want:
        raise SystemExit("指定区间内没有 kline_daily 分区")

    warm_start = min(want) - timedelta(days=args.warmup_days)
    daily_glob = str(data_dir / "kline_daily" / "**" / "*.parquet")
    cast = pl.ScanCastOptions(integer_cast="allow-float")
    raw = (
        scan_daily_parquet(daily_glob, cast_options=cast)
        .filter((pl.col("date") >= warm_start) & (pl.col("date") <= max(want)))
        .sort(["symbol", "date"])
        .collect()
    )
    if raw.is_empty():
        raise SystemExit("日 K 读取为空")

    factors = _load_factors(data_dir / "adj_factor" / "all.parquet")
    instruments = pl.DataFrame()
    try:
        instruments = scan_parquet_compat(
            str(data_dir / "instruments" / "**" / "*.parquet"), cast_options=cast
        ).collect()
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] instruments 读取失败: {exc}")
    shares = load_share_history(data_dir)

    enriched = compute_enriched(
        raw, factors=factors, instruments=instruments, historical_shares=shares
    )
    for day in want:
        part = enriched.filter(pl.col("date") == day)
        if part.is_empty():
            print(f"{day} 无行，跳过")
            continue
        part = _select_storage_cols(part)
        cn = part.filter(_is_cn())
        out = data_dir / "kline_daily_enriched" / f"date={day.isoformat()}" / "part.parquet"
        keep = pl.DataFrame()
        if out.exists():
            old = pl.read_parquet(out)
            keep = old.filter(~_is_cn())
        merged = pl.concat([keep, cn], how="diagonal_relaxed") if keep.height else cn
        diff = (merged["close"] / merged["raw_close"] - 1).abs().max() if merged.height else 0.0
        print(
            f"{day} rows={merged.height} (cn={cn.height}, keep_other={keep.height}) "
            f"max|adj/raw-1|={diff:.6f}"
        )
        if args.dry_run:
            continue
        target = Path(args.backup_dir) / day.isoformat()
        target.mkdir(parents=True, exist_ok=True)
        if out.exists():
            shutil.copy2(out, target / "part.parquet")
        pub = EnrichedPublication(data_dir, "stock")
        pub.begin()
        pub.write_parquet(merged, out)
        pub.commit()

    print(f"完成 {len(want)} 天，dry_run={args.dry_run}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
