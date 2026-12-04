"""只读盘点：stockdesk 分区行情 vs 34 的 SQLite 行情。

不写任何行情、不改 provider 配置。用法：
    python tools/parity/inspect_storage.py
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import polars as pl

STOCKDESK = Path(r"D:\AutoTestTools\Projects\stockdesk")
DB34 = Path(r"D:\AutoTestTools\Projects\测试乱七八糟\34\trading_system\data\tsys_data.db")


def partitions(root: Path) -> list[str]:
    if not root.exists():
        return []
    return sorted(p.name.split("=", 1)[1] for p in root.iterdir() if p.is_dir() and p.name.startswith("date="))


def inspect_parquet(root: Path, day: str) -> None:
    files = sorted((root / f"date={day}").glob("*.parquet"))
    print(f"\n[stockdesk] {root.name} date={day} files={len(files)}")
    if not files:
        return
    lazy = pl.scan_parquet(str(root / f"date={day}" / "*.parquet"))
    schema = lazy.collect_schema()
    print("  schema:", {k: str(v) for k, v in schema.items()})
    df = lazy.collect()
    print("  rows:", df.height)
    print("  symbols[:5]:", df["symbol"].head(5).to_list() if "symbol" in df.columns else "no symbol")
    print("  symbol dtype:", schema.get("symbol"))
    cols = [c for c in ("date", "trade_date", "open", "high", "low", "close", "volume", "amount") if c in df.columns]
    print(df.select(cols).head(3))


def inspect_db(path: Path) -> None:
    print(f"\n[34] {path}")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    cols = con.execute("PRAGMA table_info(daily)").fetchall()
    print("  daily schema:", [(c[1], c[2]) for c in cols])
    for q, label in (
        ("select count(*) from daily", "rows"),
        ("select min(date), max(date) from daily", "date range"),
        ("select count(distinct code) from daily", "codes"),
    ):
        print(f"  {label}:", con.execute(q).fetchone())
    print("  sample:", con.execute(
        "select * from daily order by date desc limit 3").fetchall())
    con.close()


if __name__ == "__main__":
    for name in ("kline_daily", "kline_daily_enriched"):
        root = STOCKDESK / "data" / name
        days = partitions(root)
        print(f"\n[{name}] partitions={len(days)} first={days[0] if days else '-'} last={days[-1] if days else '-'}")
    last = partitions(STOCKDESK / "data" / "kline_daily")[-1]
    inspect_parquet(STOCKDESK / "data" / "kline_daily", last)
    inspect_db(DB34)
