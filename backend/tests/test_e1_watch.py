"""E1 盘中提醒：规则判定 + 只读护栏。

锁三件事：
1. 买入日开盘涨超 1.5% → 明确「不追」，未超 → 「可买」；
2. 不是买入日拿到的 open 不能替他日下结论（周六看到的是周五开盘价）；
3. 提醒只读：绝不调 flush/merge 写日 K，账本 payload 一字不变。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import date
from pathlib import Path

from app.services import e1_watch
from app.tickflow import repository as repo_mod

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "data"
DB = DATA / "user_data" / "tickflow.db"


def _item(**kw):
    base = {
        "as_of": "2026-12-04",
        "symbol": "002888.SZ",
        "name": "惠威科技",
        "signal_close": 14.95,
        "buy_open": None,
        "buy_date": None,
        "checked_days": 0,
        "kind": e1_watch.KIND_BUY,
        "buy_day": date(2026, 12, 7),
    }
    base.update(kw)
    return base


def test_open_over_ceiling_blocks_chase():
    """信号 14.95 → 上限 15.17；开盘 15.30 → 不追。"""
    out = e1_watch.evaluate(_item(), {"open": 15.30, "last_price": 15.35}, today=date(2026, 12, 7))

    assert out["action"] == "不追"
    assert "15.17" in out["detail"]
    assert out["gap"] == 0.0234


def test_open_within_ceiling_is_buyable():
    """开盘 15.00 ≤ 15.17 → 可买。"""
    out = e1_watch.evaluate(_item(), {"open": 15.00, "last_price": 15.02}, today=date(2026, 12, 7))

    assert out["action"] == "可买"
    assert "15.17" in out["detail"]


def test_stale_open_is_not_used_before_buy_day():
    """周六（12-05）看到的是 12-04 的开盘价，不能拿来判 12-07 的 1.5%。"""
    out = e1_watch.evaluate(_item(), {"open": 15.30, "last_price": 15.30}, today=date(2026, 12, 5))

    assert out["action"] == "待开盘"
    assert "2026-12-07" in out["detail"]
    assert out["price"] is None


def test_buy_window_missed_is_flagged():
    out = e1_watch.evaluate(_item(), {"open": 15.00}, today=date(2026, 12, 8))

    assert out["action"] == "买点已过"
    assert "未结算" in out["detail"]


def test_hold_reports_distance_to_take_profit():
    item = _item(kind=e1_watch.KIND_HOLD, buy_open=26.39, buy_date="2026-12-01", checked_days=3)

    below = e1_watch.evaluate(item, {"last_price": 26.00}, today=date(2026, 12, 5))
    assert below["action"] == "继续持有"
    assert below["tp_price"] == 27.7095
    assert "还差 6.57%" in below["detail"]
    assert below["days_left"] == 17

    above = e1_watch.evaluate(item, {"last_price": 27.80}, today=date(2026, 12, 5))
    assert above["action"] == "已到止盈价"


def test_watch_is_read_only(monkeypatch):
    """任何路径不得写定稿日 K；账本 payload 必须逐字节不变。"""
    if not DB.exists():
        import pytest

        pytest.skip("本机无账本")

    def _boom(*a, **k):
        raise AssertionError("盘中提醒不得写日 K")

    monkeypatch.setattr(repo_mod.KlineRepository, "flush_live_daily", _boom)
    monkeypatch.setattr(repo_mod.KlineRepository, "merge_live_daily_asset", _boom)

    def digest() -> str:
        con = sqlite3.connect(DB)
        try:
            rows = con.execute("select as_of, payload from beginner_sessions order by as_of").fetchall()
        finally:
            con.close()
        return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()

    before = digest()
    result = e1_watch.run_watch(DATA, quotes={"002888.SZ": {"open": 15.30, "last_price": 15.30}},
                                today=date(2026, 12, 7))
    after = digest()

    assert before == after
    assert result["ledger_days"] > 0
    assert any(r["symbol"] == "002888.SZ" for r in result["results"])
