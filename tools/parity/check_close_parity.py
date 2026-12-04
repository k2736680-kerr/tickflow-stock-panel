"""只读对拍：stockdesk 分区日线 vs 34 的 tsys_data.db（同复权口径收盘价）。

只读两侧数据，不写行情、不改 provider 配置、不写数据库。

口径约定（写进报告）：
- stockdesk: TickFlow `adjust="none"` 原始价，字段 close，symbol 形如 `000001.SZ`
- 34: `fetch_daily` 默认新浪 `CN_MarketData.getKLineData`（不复权）为主，东财前复权为备
- 主判定只接受「不复权 vs 不复权」，`abs(diff) <= 1e-6` 计为零误差
- 前复权回退票、单侧存在的票，单独出表，禁止混进零误差

用法：
    python tools/parity/check_close_parity.py --days 2026-12-02
    python tools/parity/check_close_parity.py --days 2026-12-02,2026-06-30,2025-11-04
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
from pathlib import Path

import polars as pl

DEFAULT_SD = Path(__file__).resolve().parents[2]  # 仓库根，换机器无需改路径
DEFAULT_DB34 = Path(
    r"D:\AutoTestTools\Projects\测试乱七八糟\34\trading_system\data\tsys_data.db")
TOL = 1e-6


CN_SYMBOL = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$")


def norm_cn_symbol(raw: str) -> str | None:
    """只接受 A 股：`000001.SZ` / `600000.SH` / `920001.BJ`。港美股一律排除。"""
    m = CN_SYMBOL.match(str(raw).strip().upper())
    return m.group(1) if m else None


def norm_code(raw: str) -> str | None:
    """34 侧代码：纯 6 位数字（未带后缀）。"""
    s = str(raw).strip().upper()
    s = re.sub(r"^(SH|SZ|BJ)", "", s)
    s = s.split(".")[0]
    if not s.isdigit():
        return None
    s = s.zfill(6)
    return s if len(s) == 6 else None


def load_sd(root: Path, day: str) -> tuple[pl.DataFrame, dict]:
    part = root / "data" / "kline_daily" / f"date={day}"
    files = sorted(part.glob("*.parquet"))
    if not files:
        raise SystemExit(f"stockdesk 无 {day} 分区")
    df = pl.read_parquet([str(f) for f in files])
    qts = df["quote_ts"].max() if "quote_ts" in df.columns else None
    cn_df = (
        df.with_columns(
            pl.col("symbol").map_elements(norm_cn_symbol, return_dtype=pl.String).alias("code"),
            pl.col("close").cast(pl.Float64),
        )
        .drop_nulls("code")
        .unique(subset=["code"], keep="first")
        .select(["code", "close"])
    )
    meta = {
        "raw_rows": df.height,
        "non_cn_rows": df.height - cn_df.height,
        "quote_ts": int(qts) if qts is not None else None,
        "partition_mtime": max(f.stat().st_mtime for f in files),
    }
    return cn_df, meta


def load_34(db: Path, day: str) -> pl.DataFrame:
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = con.execute(
        "select code, close from daily where date = ?", (day,)).fetchall()
    con.close()
    return pl.DataFrame(
        {"code": [norm_code(r[0]) for r in rows], "close_34": [r[1] for r in rows]},
        schema={"code": pl.String, "close_34": pl.Float64},
    ).drop_nulls("code").unique(subset=["code"], keep="first")


def compare(day: str, root: Path, db: Path) -> dict:
    sd, meta = load_sd(root, day)
    sd = sd.rename({"close": "close_sd"})
    d34 = load_34(db, day)
    joined = sd.join(d34, on="code", how="inner").with_columns(
        (pl.col("close_sd") - pl.col("close_34")).alias("diff")
    )
    only_sd = sd.join(d34, on="code", how="anti")
    only_34 = d34.join(sd, on="code", how="anti")

    exact = joined.filter(pl.col("diff").abs() <= TOL)
    diff = joined.filter(pl.col("diff").abs() > TOL).with_columns(
        (pl.col("diff") / pl.col("close_34") * 100).alias("pct")
    ).sort(pl.col("pct").abs(), descending=True)

    def prefixes(frame: pl.DataFrame, col: str = "code") -> dict:
        out: dict[str, int] = {}
        for code in frame[col].to_list():
            out[code[:3]] = out.get(code[:3], 0) + 1
        return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))[:8])

    return {
        "day": day,
        "stockdesk_rows": sd.height,
        "stockdesk_raw_rows": meta["raw_rows"],
        "stockdesk_non_cn_rows": meta["non_cn_rows"],
        "stockdesk_quote_ts": meta["quote_ts"],
        "stockdesk_partition_mtime": meta["partition_mtime"],
        "db34_rows": d34.height,
        "both": joined.height,
        "only_stockdesk": only_sd.height,
        "only_34": only_34.height,
        "exact_zero": exact.height,
        "diff_count": diff.height,
        "exact_ratio_of_both": round(exact.height / joined.height, 6) if joined.height else None,
        "max_abs_diff": float(joined["diff"].abs().max()) if joined.height else None,
        "mean_abs_pct": round(float(diff["pct"].abs().mean()), 6) if diff.height else 0.0,
        "only_stockdesk_prefix": prefixes(only_sd),
        "only_34_prefix": prefixes(only_34),
        "diff_top": diff.head(30).to_dicts(),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", default="2026-12-02")
    ap.add_argument("--root", default=str(DEFAULT_SD))
    ap.add_argument("--db34", default=str(DEFAULT_DB34))
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    root, db = Path(args.root), Path(args.db34)
    days = [d.strip() for d in args.days.split(",") if d.strip()]
    results = [compare(d, root, db) for d in days]

    for r in results:
        print(f"\n=== {r['day']} ===")
        print(f"  stockdesk={r['stockdesk_rows']} (raw {r['stockdesk_raw_rows']},"
              f" 非A股 {r['stockdesk_non_cn_rows']})  34={r['db34_rows']}  交集={r['both']}")
        print(f"  分区 mtime={r['stockdesk_partition_mtime']:.0f} quote_ts={r['stockdesk_quote_ts']}")
        print(f"  单侧仅 stockdesk={r['only_stockdesk']} {r['only_stockdesk_prefix']}")
        print(f"  单侧仅 34={r['only_34']} {r['only_34_prefix']}")
        print(f"  零误差={r['exact_zero']}/{r['both']} ({r['exact_ratio_of_both']})"
              f"  差异={r['diff_count']}  max|diff|={r['max_abs_diff']}")
        if r["diff_count"]:
            print("  差异 Top5:", [
                {k: d[k] for k in ("code", "close_sd", "close_34", "pct")}
                for d in r["diff_top"][:5]])

    payload = {"tol": TOL, "results": results}
    out = Path(args.out) if args.out else root / "docs" / "parity" / f"parity-{days[0]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
