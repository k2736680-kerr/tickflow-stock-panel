"""adj_factor 形态判别与前复权应用（禁止对累计水平 cum_prod）。"""
from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from app.indicators.pipeline import _apply_adj_factor, _factor_shape


def _raw(days: int = 6) -> pl.DataFrame:
    start = date(2026, 11, 2)
    dates = [start + timedelta(days=i) for i in range(days)]
    closes = [10.0, 10.0, 5.0, 5.0, 5.0, 5.0][:days]
    return pl.DataFrame(
        {
            "symbol": ["600000.SH"] * days,
            "date": dates,
            "open": closes,
            "high": closes,
            "low": closes,
            "close": closes,
            "volume": [100.0] * days,
            "amount": [1000.0] * days,
        }
    ).with_columns(pl.col("date").cast(pl.Date))


def test_shape_ratio_sparse_events():
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"],
            "trade_date": [date(2026, 11, 4)],
            "ex_factor": [0.5],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))
    assert _factor_shape(f) == "ratio"


def test_shape_level_dense_constant_between_events():
    dates = [date(2026, 11, 2) + timedelta(days=i) for i in range(6)]
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"] * 6,
            "trade_date": dates,
            "ex_factor": [100.0, 100.0, 200.0, 200.0, 200.0, 200.0],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))
    assert _factor_shape(f) == "level"


def test_shape_invalid_drifting_levels():
    dates = [date(2026, 11, 2) + timedelta(days=i) for i in range(6)]
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"] * 6,
            "trade_date": dates,
            "ex_factor": [164.28, 164.78, 164.51, 163.60, 162.88, 163.03],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))
    assert _factor_shape(f) == "invalid"


def test_level_adjust_keeps_series_continuous():
    raw = _raw()
    dates = [date(2026, 11, 2) + timedelta(days=i) for i in range(6)]
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"] * 6,
            "trade_date": dates,
            "ex_factor": [100.0, 100.0, 200.0, 200.0, 200.0, 200.0],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))

    out = _apply_adj_factor(raw, f).sort("date")
    # 最新一日保持原价；除权日前一天按 100/200 缩放
    assert out["close"].to_list() == [5.0, 5.0, 5.0, 5.0, 5.0, 5.0]
    assert out["ex_rights"].to_list() == [False, False, True, False, False, False]


def test_ratio_adjust_keeps_series_continuous():
    raw = _raw()
    # ex_factor 是 pre/post 比值：10 送 10 记 2.0
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"],
            "trade_date": [date(2026, 11, 4)],
            "ex_factor": [2.0],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))

    out = _apply_adj_factor(raw, f).sort("date")
    closes = out["close"].to_list()
    assert closes[-1] == 5.0
    # 除权前后都不应出现 ±50% 的跳空
    assert closes == [5.0, 5.0, 5.0, 5.0, 5.0, 5.0]
    assert out["ex_rights"].to_list() == [False, False, True, False, False, False]


def test_invalid_factor_is_ignored():
    raw = _raw().with_columns(pl.col("close").cast(pl.Float64))
    dates = [date(2026, 11, 2) + timedelta(days=i) for i in range(6)]
    f = pl.DataFrame(
        {
            "symbol": ["600000.SH"] * 6,
            "trade_date": dates,
            "ex_factor": [164.28, 164.78, 164.51, 163.60, 162.88, 163.03],
        }
    ).with_columns(pl.col("trade_date").cast(pl.Date))

    out = _apply_adj_factor(raw, f).sort("date")
    assert out["close"].to_list() == raw.sort("date")["close"].to_list()
    assert "ex_rights" not in out.columns


def test_empty_factors_pass_through():
    raw = _raw()
    out = _apply_adj_factor(raw, pl.DataFrame())
    assert out.equals(raw)
