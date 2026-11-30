from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from app.services import beginner_pick_review as review


def _partition(tmp_path: Path, as_of: str, hour: int) -> None:
    """造一个日K分区, mtime 设为指定小时, 供收盘判定使用。"""
    part = tmp_path / "kline_daily" / f"date={as_of}" / "part.parquet"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(b"")
    ts = datetime.fromisoformat(f"{as_of}T{hour:02d}:00:00").timestamp()
    os.utime(part, (ts, ts))


def _payload(as_of: str, symbol: str, close: float, vol: int) -> dict:
    return {
        "as_of": as_of,
        "verdict": "open",
        "pick_mode": "e1",
        "headline": "今日深跌抄底",
        "picks": [{"symbol": symbol, "name": "测试票", "close": close}],
        "funnel": {"amt_q": 21, "vol": vol},
        "gates": [],
    }


def _no_settle(monkeypatch) -> None:
    monkeypatch.setattr(
        review, "settle_log", lambda repo, data_dir: review._empty_log()
    )


def test_same_as_of_is_pinned_after_first_call(tmp_path: Path, monkeypatch) -> None:
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-05", 16)
    first = review.attach_review(
        None, tmp_path, _payload("2026-11-05", "603900.SH", 5.46, 2)
    )
    second = review.attach_review(
        None, tmp_path, _payload("2026-11-05", "605286.SH", 22.88, 1)
    )
    assert first["picks"][0]["symbol"] == "603900.SH"
    assert second["picks"][0]["symbol"] == "603900.SH"
    assert second["funnel"] == {"amt_q": 21, "vol": 2}
    assert "live_review" in second


def test_snapshot_is_per_signal_day(tmp_path: Path, monkeypatch) -> None:
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-05", 16)
    _partition(tmp_path, "2026-11-06", 16)
    review.attach_review(None, tmp_path, _payload("2026-11-05", "603900.SH", 5.46, 2))
    other = review.attach_review(
        None, tmp_path, _payload("2026-11-06", "605286.SH", 22.88, 1)
    )
    assert other["picks"][0]["symbol"] == "605286.SH"
    assert review.load_snapshot(tmp_path, "2026-11-05")["picks"][0]["symbol"] == "603900.SH"
    assert review.load_snapshot(tmp_path, "2026-11-06")["picks"][0]["symbol"] == "605286.SH"


def test_snapshot_keeps_picks_and_refreshes_buy_instructions(tmp_path: Path, monkeypatch) -> None:
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-05", 16)
    first = _payload("2026-11-05", "603900.SH", 5.46, 2)
    first["signal_note"] = "盘中碰到 +5% 就卖"
    first["honesty"] = {"headline": "旧文案"}
    review.attach_review(None, tmp_path, first)
    second = _payload("2026-11-05", "605286.SH", 22.88, 1)
    second["signal_note"] = "买入当天卖不掉"
    second["honesty"] = {"headline": "当前买法"}
    second["how_to_use"] = ["从下一交易日挂止盈"]
    second["overlays"] = {"note": "回购只记录，不进名单"}
    out = review.attach_review(None, tmp_path, second)
    assert out["picks"][0]["symbol"] == "603900.SH"
    assert out["signal_note"] == "买入当天卖不掉"
    assert out["overlays"]["note"] == "回购只记录，不进名单"
    assert out["honesty"]["headline"] == "当前买法"
    assert out["how_to_use"] == ["从下一交易日挂止盈"]


def test_live_review_is_not_stored_in_snapshot(tmp_path: Path, monkeypatch) -> None:
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-05", 16)
    review.attach_review(None, tmp_path, _payload("2026-11-05", "603900.SH", 5.46, 2))
    snap = review.load_snapshot(tmp_path, "2026-11-05")
    assert "live_review" not in snap
    assert review.load_snapshot(tmp_path, "not-a-date") is None


def test_intraday_visit_does_not_pin_snapshot(tmp_path: Path, monkeypatch) -> None:
    """盘中访问只看实时候选, 不把盘中数据写成定版。"""
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-30", 13)
    out = review.attach_review(
        None, tmp_path, _payload("2026-11-30", "001366.SZ", 9.79, 1)
    )
    assert out["picks"][0]["symbol"] == "001366.SZ"
    assert review.load_snapshot(tmp_path, "2026-11-30") is None


def test_intraday_snapshot_is_overwritten_once_closed(tmp_path: Path, monkeypatch) -> None:
    """历史遗留的盘中定版, 在收盘数据到位后被正确名单替换。"""
    _no_settle(monkeypatch)
    review.save_snapshot_if_absent(
        tmp_path, _payload("2026-11-27", "000000.SZ", 1.0, 0)
    )
    # 把 archived_at 改写成信号日盘中时刻, 模拟历史事故
    conn = review._connect(tmp_path)
    conn.execute(
        "UPDATE beginner_snapshots SET archived_at=? WHERE as_of=?",
        ("2026-11-27T09:33:55", "2026-11-27"),
    )
    conn.commit()
    conn.close()
    _partition(tmp_path, "2026-11-27", 16)

    out = review.attach_review(
        None, tmp_path, _payload("2026-11-27", "603262.SH", 13.30, 3)
    )
    assert out["picks"][0]["symbol"] == "603262.SH"
    assert review.load_snapshot(tmp_path, "2026-11-27")["picks"][0]["symbol"] == "603262.SH"
    stamp = review._snapshot_archived_at(tmp_path, "2026-11-27")
    assert stamp is not None and stamp.date().isoformat() != "2026-11-27"


def test_closed_snapshot_not_overwritten_by_later_intraday(tmp_path: Path, monkeypatch) -> None:
    """已用收盘数据定版的名单, 后续盘中刷新不会改掉。"""
    _no_settle(monkeypatch)
    _partition(tmp_path, "2026-11-25", 18)
    first = review.attach_review(
        None, tmp_path, _payload("2026-11-25", "001366.SZ", 9.79, 1)
    )
    _partition(tmp_path, "2026-11-25", 10)  # 模拟次日又把分区 mtime 写成盘中
    second = review.attach_review(
        None, tmp_path, _payload("2026-11-25", "603262.SH", 13.30, 3)
    )
    assert first["picks"][0]["symbol"] == "001366.SZ"
    assert second["picks"][0]["symbol"] == "001366.SZ"
