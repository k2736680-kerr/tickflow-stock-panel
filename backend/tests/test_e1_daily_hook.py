"""盘后管道 → E1 自动记账/复盘 的挂接护栏。

锁三件事：
1. 未定稿（今日未过 15:05）不建推荐、不写账本；
2. 定稿后确实调用 build/attach（会落库），同一 as_of 重复跑不覆盖已定版名单；
3. 管道结果里带 e1_daily 状态，失败原因可见（不再静默吞掉）。
"""
from __future__ import annotations

import json
import sqlite3
from datetime import date
from types import SimpleNamespace

from app.jobs import daily_pipeline
from app.services import beginner_pick_review, beginner_picks, e1_daily_loop

DAY = date.today()  # 「今日」: 只有今天才受 15:05 定稿门控约束


def _mk_days(tmp_path, days):
    for d in days:
        (tmp_path / "kline_daily" / f"date={d}").mkdir(parents=True, exist_ok=True)
        (tmp_path / "kline_daily_enriched" / f"date={d}").mkdir(parents=True, exist_ok=True)


def _repo(tmp_path):
    return SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))


def _payload():
    return {
        "as_of": DAY.isoformat(),
        "verdict": "open",
        "pick_mode": "e1",
        "headline": "今日深跌抄底 1 只",
        "csi_band": "PANIC",
        "g1": -0.786,
        "funnel": {"dd60": 702, "e1_picks": 1},
        "gates": [],
        "picks": [{"symbol": "002888.SZ", "name": "惠威科技", "close": 14.95,
                   "dd60": -0.3317, "amt_q": 15.92, "vol_ratio_5d": 2.077}],
    }


def _sessions(tmp_path):
    conn = sqlite3.connect(tmp_path / "user_data" / "tickflow.db")
    try:
        rows = conn.execute("select as_of, payload from beginner_sessions").fetchall()
    finally:
        conn.close()
    return [(a, json.loads(p)) for a, p in rows]


def test_pre_close_skips_without_calling_picks(tmp_path, monkeypatch):
    """10:43 / 15:04：直接跳过，连 build 都不调，账本里没有当日行。"""
    _mk_days(tmp_path, [date(2026, 12, 3), DAY])
    monkeypatch.setattr(e1_daily_loop, "is_close_final", lambda now=None: False)
    called: list[int] = []
    monkeypatch.setattr(beginner_picks, "build_beginner_picks",
                        lambda repo, d: called.append(1) or _payload())
    monkeypatch.setattr(e1_daily_loop, "review_once", lambda repo, d: {"sessions": 0})

    result = e1_daily_loop.run_and_review(_repo(tmp_path))

    assert result["status"] == "skipped"
    assert "15:05" in result["reason"]
    assert called == []
    assert not (tmp_path / "user_data" / "tickflow.db").exists()


def test_enriched_lag_skips(tmp_path, monkeypatch):
    """enriched 落后于日 K：跳过并说明原因，不写账本。"""
    _mk_days(tmp_path, [date(2026, 12, 3), DAY])
    monkeypatch.setattr(e1_daily_loop, "is_close_final", lambda now=None: True)
    (tmp_path / "kline_daily_enriched" / f"date={DAY}").rmdir()
    monkeypatch.setattr(e1_daily_loop, "review_once", lambda repo, d: {"sessions": 0})

    result = e1_daily_loop.run_and_review(_repo(tmp_path))

    assert result["status"] == "skipped"
    assert "enriched" in result["reason"]


def test_final_day_writes_and_is_idempotent(tmp_path, monkeypatch):
    """定稿后落库；同一 as_of 再跑一次仍是同一行、同一信号价。"""
    _mk_days(tmp_path, [DAY])
    monkeypatch.setattr(e1_daily_loop, "is_close_final", lambda now=None: True)
    monkeypatch.setattr(beginner_pick_review, "_session_closed", lambda data_dir, as_of: True)
    monkeypatch.setattr(beginner_pick_review, "settle_log", lambda repo, d: {"sessions": []})
    monkeypatch.setattr(beginner_picks, "build_beginner_picks",
                        lambda repo, d: _payload())
    repo = _repo(tmp_path)

    first = e1_daily_loop.run_and_review(repo)
    second = e1_daily_loop.run_and_review(repo)

    assert first["status"] == "written" and first["verdict"] == "open"
    assert first["pick_count"] == 1
    assert first["picks"][0] == {"symbol": "002888.SZ", "name": "惠威科技", "signal_close": 14.95}
    assert second["status"] == "written"

    rows = _sessions(tmp_path)
    assert len(rows) == 1 and rows[0][0] == DAY.isoformat()
    assert rows[0][1]["verdict"] == "open"
    assert [p["symbol"] for p in rows[0][1]["picks"]] == ["002888.SZ"]
    assert rows[0][1]["picks"][0]["signal_close"] == 14.95


def test_e1_step_reports_written(tmp_path, monkeypatch):
    monkeypatch.setattr(e1_daily_loop, "run_and_review", lambda repo: {
        "status": "written", "as_of": DAY.isoformat(), "verdict": "open",
        "pick_count": 1, "picks": [], "review": {"stats": {"days_settled": 10, "picks_settled": 20}},
    })
    events: list[tuple] = []

    out = daily_pipeline._e1_step(None, lambda stage, pct, msg, **kw: events.append((stage, pct, msg)))

    assert out["status"] == "written"
    assert {e[0] for e in events} == {"e1_daily"}
    assert "名单 1 只" in events[-1][2]
    assert "结算票 20" in events[-1][2]


def test_e1_step_reports_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(e1_daily_loop, "run_and_review", lambda repo: {
        "status": "failed", "reason": "sqlite locked", "review": {},
    })
    events: list[tuple] = []

    out = daily_pipeline._e1_step(None, lambda stage, pct, msg, **kw: events.append((stage, pct, msg)))

    assert out["status"] == "failed"
    assert "E1 失败" in events[-1][2]
    assert "sqlite locked" in events[-1][2]


def test_e1_step_blocked_by_stage_errors(tmp_path, monkeypatch):
    """管道有软失败（日K/指数可疑）时 E1 不记账。"""
    called: list[int] = []
    monkeypatch.setattr(e1_daily_loop, "run_and_review", lambda repo: called.append(1) or {})
    events: list[tuple] = []

    out = daily_pipeline._e1_step(
        None, lambda stage, pct, msg, **kw: events.append((stage, pct, msg)),
        blocked_reason="index/etf sync: timeout",
    )

    assert out["status"] == "skipped"
    assert "index/etf sync" in out["reason"]
    assert called == []
    assert "E1 跳过" in events[-1][2]


def test_run_now_exposes_e1_status(tmp_path, monkeypatch):
    """job 级冒烟：run_now 结果里必须有 e1_daily（管道层可见成功/跳过/失败）。"""
    from app.services import kline_sync, preferences

    class _Capset:
        @staticmethod
        def has(cap):
            return False

    repo = SimpleNamespace(
        store=SimpleNamespace(data_dir=tmp_path),
        latest_daily_date=lambda: DAY,
        db=SimpleNamespace(execute=lambda *a, **k: None),
        rebuild_views=lambda: None,
    )
    monkeypatch.setattr(daily_pipeline.instrument_sync, "sync_instruments", lambda d: 0)
    monkeypatch.setattr(daily_pipeline, "_resolve_universe", lambda capset, repo: [])
    monkeypatch.setattr(preferences, "get_pipeline_pull_a_share", lambda: False)
    monkeypatch.setattr(preferences, "get_pipeline_pull_index", lambda: False)
    monkeypatch.setattr(preferences, "get_pipeline_pull_etf", lambda: False)
    monkeypatch.setattr(preferences, "get_minute_sync_enabled", lambda: False)
    monkeypatch.setattr(preferences, "get_pipeline_regime_enabled", lambda: False)
    monkeypatch.setattr(kline_sync, "probe_latest_daily_date", lambda: DAY)
    monkeypatch.setattr(daily_pipeline, "_e1_step",
                        lambda repo, emit, blocked_reason=None: {"status": "skipped", "reason": "unit"})
    monkeypatch.setattr(daily_pipeline, "run_pipeline", lambda **kw: 0)
    monkeypatch.setattr(daily_pipeline, "_refresh_views", lambda repo: None)
    monkeypatch.setattr(daily_pipeline, "_invalidate", lambda table=None: None)

    result = daily_pipeline.run_now(repo, _Capset())

    assert result["e1_daily"]["status"] == "skipped"
    assert result["e1_daily"]["reason"] == "unit"
