"""收盘定稿护栏 — 盘中快照不得写当日日 K。

背景: 2026-12-02 分区被 10:43 的实时快照整分区覆写 (close = last_price),
与 34 的收盘价对拍 6.1% 才吻合。34 的 refresh.py::drop_unclosed_today 早有
同款护栏, 本测试锁住 stockdesk 侧的两道闸: 服务入口 + repository 落盘入口。
"""
from __future__ import annotations

import threading
from datetime import date
from types import SimpleNamespace

import polars as pl

from app.services import kline_sync
from app.tickflow import repository as repo_mod


def _daily_df(day: date) -> pl.DataFrame:
    return pl.DataFrame({
        "symbol": ["300270.SZ"],
        "date": [day],
        "open": [7.40],
        "high": [8.00],
        "low": [7.40],
        "close": [7.96],
        "volume": [1.0],
        "amount": [1.0],
    })


class _FakeRepo:
    def __init__(self) -> None:
        self.flushed: list[pl.DataFrame] = []

    def flush_live_daily(self, df: pl.DataFrame) -> None:
        self.flushed.append(df)


class _FakeClient:
    class quotes:  # noqa: N801 - 模拟 SDK 命名
        @staticmethod
        def get_by_universes(universes):
            return [{
                "symbol": "300270.SZ",
                "open": 7.40, "high": 8.00, "low": 7.40,
                "last_price": 7.96, "volume": 1.0, "amount": 1.0,
            }]


def _bare_repo(tmp_path):
    repo = object.__new__(repo_mod.KlineRepository)
    repo.store = SimpleNamespace(data_dir=tmp_path)
    repo._write_lock = threading.Lock()
    return repo


def test_sync_daily_by_quotes_skips_before_close(monkeypatch):
    """10:43 调用: 不请求行情, 不落盘。"""
    monkeypatch.setattr(kline_sync, "is_close_final", lambda: False)
    # sync_daily_by_quotes 内部 from app.tickflow.client import get_client, 需打源头
    monkeypatch.setattr("app.tickflow.client.get_client", lambda: (_ for _ in ()).throw(
        AssertionError("盘中不应调用行情接口")
    ))
    repo = _FakeRepo()

    assert kline_sync.sync_daily_by_quotes(repo) == 0
    assert repo.flushed == []


def test_sync_daily_by_quotes_writes_after_close(monkeypatch):
    """15:05 之后: 正常拉取并落盘。"""
    monkeypatch.setattr(kline_sync, "is_close_final", lambda: True)
    monkeypatch.setattr("app.tickflow.client.get_client", lambda: _FakeClient())
    repo = _FakeRepo()

    assert kline_sync.sync_daily_by_quotes(repo) == 1
    assert len(repo.flushed) == 1
    assert repo.flushed[0]["close"][0] == 7.96


def test_flush_live_daily_blocks_today_before_close(tmp_path, monkeypatch):
    """repository 兜底: 盘中写当日分区被拒。"""
    monkeypatch.setattr(repo_mod, "cn_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(repo_mod, "is_close_final", lambda: False)
    repo = _bare_repo(tmp_path)

    repo.flush_live_daily(_daily_df(date(2026, 12, 2)))

    assert not (tmp_path / "kline_daily" / "date=2026-12-02" / "part.parquet").exists()


def test_flush_live_daily_allows_today_after_close(tmp_path, monkeypatch):
    monkeypatch.setattr(repo_mod, "cn_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(repo_mod, "is_close_final", lambda: True)
    repo = _bare_repo(tmp_path)

    repo.flush_live_daily(_daily_df(date(2026, 12, 2)))

    out = tmp_path / "kline_daily" / "date=2026-12-02" / "part.parquet"
    assert out.exists() and pl.read_parquet(out).height == 1


def test_flush_live_daily_historical_partition_not_blocked(tmp_path, monkeypatch):
    """补历史分区不受时间护栏影响 (只有「今天」才受限)。"""
    monkeypatch.setattr(repo_mod, "cn_today", lambda: date(2026, 12, 4))
    monkeypatch.setattr(repo_mod, "is_close_final", lambda: False)
    repo = _bare_repo(tmp_path)

    repo.flush_live_daily(_daily_df(date(2026, 12, 2)))

    assert (tmp_path / "kline_daily" / "date=2026-12-02" / "part.parquet").exists()


def test_merge_live_daily_blocks_today_before_close(tmp_path, monkeypatch):
    """自选实时 merge 旁路 (quote_service L907/916/923) 同样被拒。"""
    monkeypatch.setattr(repo_mod, "cn_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(repo_mod, "is_close_final", lambda: False)
    repo = _bare_repo(tmp_path)

    repo.merge_live_daily_asset("stock", _daily_df(date(2026, 12, 2)))

    assert not (tmp_path / "kline_daily" / "date=2026-12-02" / "part.parquet").exists()


def test_merge_live_daily_allows_today_after_close(tmp_path, monkeypatch):
    monkeypatch.setattr(repo_mod, "cn_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(repo_mod, "is_close_final", lambda: True)
    repo = _bare_repo(tmp_path)

    repo.merge_live_daily_asset("stock", _daily_df(date(2026, 12, 2)))

    out = tmp_path / "kline_daily" / "date=2026-12-02" / "part.parquet"
    assert out.exists() and pl.read_parquet(out).height == 1


def test_is_close_final_boundary():
    """15:04:59 未定稿, 15:05 定稿 (北京时间)。"""
    from datetime import datetime

    from app.market_time import CN_TZ, is_close_final

    assert not is_close_final(datetime(2026, 12, 2, 10, 43, tzinfo=CN_TZ))
    assert not is_close_final(datetime(2026, 12, 2, 15, 4, 59, tzinfo=CN_TZ))
    assert is_close_final(datetime(2026, 12, 2, 15, 5, 0, tzinfo=CN_TZ))
