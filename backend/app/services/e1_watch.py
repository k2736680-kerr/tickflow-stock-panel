"""盘中提醒：把账本里「待买入 / 未到期持仓」跟实时价对照，只读不写。

范围（严格）：
- 只读 `data/user_data/tickflow.db` 的 `beginner_sessions`；
- 只调实时行情（`realtime_data_provider` 配置的源），**不碰日 K**：
  绝不调用 `flush_live_daily*` / `merge_live_daily*`，不写定稿分区；
- 不改 verdict / picks / settled，不 run --rebuild，不推 AI。

口径（与账本规则同一份常量，不另写一套）：
- 待买入：以下一交易日**开盘价**买入；开盘价相对信号价涨超 `OPEN_GAP_SKIP`(1.5%) 即「不追」，
  否则「可买」；买入上限 = 信号价 ×(1+1.5%)；
- 已买入未到期：止盈价 = 买入开盘 ×(1+`TAKE_PROFIT`)(5%)，最多 `HOLD_TRADING_DAYS`(20) 个交易日；
  只展示「已到止盈价 / 还差多少 / 剩几天」，不自动改状态（结算仍由盘后管道做）。
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.services.beginner_picks import HOLD_TRADING_DAYS, OPEN_GAP_SKIP, TAKE_PROFIT

logger = logging.getLogger(__name__)

KIND_BUY = "buy"
KIND_HOLD = "hold"
KIND_DROPPED = "dropped"

KIND_LABELS = {KIND_BUY: "待买入", KIND_HOLD: "持仓中", KIND_DROPPED: "已放弃"}


def next_trading_day(day: date) -> date:
    """信号日的下一交易日（只跳周末，节假日由数据缺失自然体现）。"""
    nxt = day + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def pending_items(log: dict[str, Any]) -> list[dict[str, Any]]:
    """从账本挑出还需要盯的票：待买入 / 未到期持仓 / 已放弃（仅供展示）。"""
    items: list[dict[str, Any]] = []
    for session in log.get("sessions") or []:
        if not isinstance(session, dict):
            continue
        as_of = str(session.get("as_of") or "")
        for pick in session.get("picks") or []:
            if not isinstance(pick, dict) or not pick.get("symbol"):
                continue
            base = {
                "as_of": as_of,
                "symbol": str(pick["symbol"]),
                "name": pick.get("name") or pick.get("symbol"),
                "signal_close": pick.get("signal_close"),
                "buy_open": pick.get("buy_open"),
                "buy_date": pick.get("buy_date"),
                "checked_days": int(pick.get("tp_checked_days") or 0),
            }
            if pick.get("skipped_gap"):
                base.update(kind=KIND_DROPPED, reason="开盘涨超 1.5%，按规则不追")
            elif base["buy_open"] is None:
                try:
                    base["buy_day"] = next_trading_day(date.fromisoformat(as_of))
                except ValueError:
                    base["buy_day"] = None
                base.update(kind=KIND_BUY)
            elif pick.get("tp_hit") is True:
                continue
            elif base["checked_days"] >= HOLD_TRADING_DAYS:
                continue
            else:
                base.update(kind=KIND_HOLD)
            items.append(base)
    items.sort(key=lambda x: (0 if x["kind"] == KIND_BUY else 1, x["as_of"]))
    return items


def _buy_ceiling(signal_close: float | None) -> float | None:
    if not signal_close:
        return None
    # 买入上限按 A 股报价精度（分）展示：14.95 × 1.015 = 15.1742 → 15.17
    return round(float(signal_close) * (1.0 + OPEN_GAP_SKIP), 2)


def evaluate(item: dict[str, Any], quote: dict[str, Any] | None,
             today: date | None = None) -> dict[str, Any]:
    """把一条账本项 + 一笔实时价，判成给用户看的结论（纯函数，便于测试）。

    待买入只在「买入日当天」用开盘价判 1.5% 上限：其他日子拿到的 open 是别的
    交易日的，不能拿来替 002888 这类新信号做「不追/可买」的结论。
    """
    today = today or date.today()
    out = dict(item)
    out["price"] = None
    out["price_source"] = None
    out["action"] = ""
    out["detail"] = ""

    if item["kind"] == KIND_DROPPED:
        out["action"] = "已放弃"
        out["detail"] = item.get("reason") or "开盘涨超上限，按规则不追"
        return out

    signal = item.get("signal_close")
    ceiling = _buy_ceiling(signal)

    if item["kind"] == KIND_BUY:
        buy_day = item.get("buy_day")
        out["ceiling"] = ceiling
        if buy_day and today < buy_day:
            out["action"] = "待开盘"
            out["detail"] = (
                f"买入日 {buy_day}：开盘价 ≤ 上限 {ceiling} 才买，涨超 "
                f"{OPEN_GAP_SKIP * 100:.1f}% 就放弃"
            )
            return out
        if buy_day and today > buy_day:
            out["action"] = "买点已过"
            out["detail"] = (
                f"买入日 {buy_day} 已过，账本还没有成交价（未结算）；"
                f"上限 {ceiling}，请盘后复盘核对是否成交"
            )
            return out

        open_px = (quote or {}).get("open")
        last_px = (quote or {}).get("last_price")
        price = open_px if open_px else last_px
        source = "开盘价" if open_px else "现价"
        out["price"], out["price_source"] = price, source
        if not price or not signal:
            out["action"] = "无行情"
            out["detail"] = f"上限 {ceiling}；未拿到实时价，开盘后请手工核对"
            return out
        gap = float(price) / float(signal) - 1.0
        out["gap"] = round(gap, 4)
        if gap > OPEN_GAP_SKIP:
            out["action"] = "不追"
            out["detail"] = (
                f"{source} {price} 比信号价 {signal} 高 {gap * 100:.2f}%，"
                f"超过 {OPEN_GAP_SKIP * 100:.1f}% 上限 {ceiling}，放弃这一笔"
            )
        else:
            out["action"] = "可买"
            out["detail"] = (
                f"{source} {price} 未超上限 {ceiling}（{gap * 100:+.2f}%），"
                f"可按开盘价买入；买入当天不能卖"
            )
        return out

    # 持仓中
    last_px = (quote or {}).get("last_price")
    out["price"], out["price_source"] = last_px, "现价"
    buy_open = item.get("buy_open")
    tp_price = round(float(buy_open) * (1.0 + TAKE_PROFIT), 4) if buy_open else None
    out["tp_price"] = tp_price
    left = max(HOLD_TRADING_DAYS - item.get("checked_days", 0), 0)
    out["days_left"] = left
    if not last_px or not tp_price:
        out["action"] = "无行情"
        out["detail"] = f"止盈价 {tp_price}，剩余 {left} 个交易日；未拿到实时价"
        return out
    if float(last_px) >= tp_price:
        out["action"] = "已到止盈价"
        out["detail"] = (
            f"现价 {last_px} ≥ 止盈价 {tp_price}（买入 {buy_open} 的 +5%），"
            f"下一可卖日可挂单；剩余 {left} 个交易日"
        )
    else:
        gap = tp_price / float(last_px) - 1.0
        out["action"] = "继续持有"
        out["detail"] = (
            f"现价 {last_px} 距止盈价 {tp_price} 还差 {gap * 100:.2f}%，"
            f"已持有 {item.get('checked_days', 0)}/{HOLD_TRADING_DAYS} 个交易日（剩 {left}）"
        )
    return out


def render(results: list[dict[str, Any]], as_of_hint: str | None = None,
           today: date | None = None) -> str:
    """纯文本报告：一条一行，给 CLI / 通知直接用。"""
    head = "E1 盘中提醒" + (f"（账本最新 {as_of_hint}）" if as_of_hint else "")
    lines = [head]
    if not results:
        lines.append("  没有需要盯的票：待买入 0 / 持仓中 0。")
        return "\n".join(lines)
    for r in results:
        label = KIND_LABELS.get(r["kind"], r["kind"])
        price = f"{r.get('price')}" if r.get("price") is not None else "—"
        lines.append(
            f"  [{label}] {r['symbol']} {r['name']}｜信号 {r.get('signal_close')}"
            f"（{r['as_of']}）｜{r.get('price_source') or '价'} {price}"
            f"｜{r['action']}：{r['detail']}"
        )
    buy_n = sum(1 for r in results if r["kind"] == KIND_BUY)
    hold_n = sum(1 for r in results if r["kind"] == KIND_HOLD)
    lines.append(f"  合计：待买入 {buy_n} 只 / 持仓中 {hold_n} 只。仅提醒，不改账本。")
    if today and today.weekday() >= 5:
        lines.append("  注：今天非交易日，「现价」是上一交易日收盘快照，开盘判断要到买入日再看。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 实时行情

def _norm_quote(row: dict[str, Any]) -> dict[str, Any] | None:
    symbol = row.get("symbol")
    if not symbol:
        return None
    def _f(key):
        v = row.get(key)
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None
    return {
        "symbol": str(symbol),
        "open": _f("open"),
        "last_price": _f("last_price") or _f("price"),
        "prev_close": _f("prev_close"),
    }


def fetch_quotes(symbols: list[str]) -> tuple[dict[str, dict[str, Any]], str | None]:
    """只读实时价。返回 ({symbol: quote}, 失败原因)。绝不写日 K。"""
    from app.services import preferences

    symbols = [s for s in symbols if s]
    if not symbols:
        return {}, None
    provider = preferences.get_realtime_data_provider()

    if provider != "tickflow":
        try:
            from app.data_providers.custom import loader

            if loader.provider_has_dataset(provider, "realtime"):
                rows = loader.get_provider(provider).get_realtime() or []
                want = set(symbols)
                got = {}
                for row in rows:
                    q = _norm_quote(row)
                    if q and q["symbol"] in want:
                        got[q["symbol"]] = q
                if got:
                    return got, None
                return {}, f"{provider} 全市场快照里没找到 {'/'.join(symbols)}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("实时行情(%s)拉取失败: %s", provider, exc)
            return {}, f"{provider} 实时行情失败：{exc}"

    try:
        from app.tickflow.client import get_paid_realtime_client

        tf = get_paid_realtime_client()
        if tf is None:
            return {}, "未配置付费实时行情 Key"
        resp = tf.quotes.get(symbols=symbols) or []
        got = {}
        for row in resp:
            q = _norm_quote(row)
            if q:
                got[q["symbol"]] = q
        return got, (None if got else "实时行情返回为空")
    except Exception as exc:  # noqa: BLE001
        logger.warning("实时行情拉取失败: %s", exc)
        return {}, f"实时行情失败：{exc}"


def latest_as_of(log: dict[str, Any]) -> str | None:
    days = [str(s.get("as_of")) for s in log.get("sessions") or [] if isinstance(s, dict)]
    return max(days) if days else None


def run_watch(data_dir: Path, quotes: dict[str, dict[str, Any]] | None = None,
              today: date | None = None) -> dict[str, Any]:
    """一次性盘中检查。quotes 传入时不联网（测试/离线用）。"""
    from app.services.beginner_pick_review import load_log_readonly

    today = today or date.today()
    log = load_log_readonly(Path(data_dir))
    items = pending_items(log)
    error = None
    if quotes is None:
        quotes, error = fetch_quotes([i["symbol"] for i in items])
    results = [evaluate(item, (quotes or {}).get(item["symbol"]), today=today) for item in items]
    return {
        "as_of": latest_as_of(log),
        "results": results,
        "quote_error": error,
        "text": render(results, latest_as_of(log), today=today),
        "ledger_days": len(log.get("sessions") or []),
        "today": today.isoformat(),
    }
