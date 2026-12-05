# E1 盘中提醒（只读）

盘后管道负责「定稿记账 + 到期结算」，盘中提醒负责「今天该不该开盘买、持仓还差多少」。
两者分工清楚，互不改数据。

## 什么时候跑

| 时点 | 看什么 | 期望输出 |
|---|---|---|
| 09:15~09:25（集合竞价） | 待买入票的「上限」 | 「待开盘：开盘价 ≤ 15.17 才买，涨超 1.5% 就放弃」 |
| 09:30 开盘后 | 开盘价是否超上限 | 「可买」/「不追（开盘价 15.30，超上限 15.17）」 |
| 盘中任意时刻 | 持仓距 +5% 还有多远、剩几个交易日 | 「继续持有：还差 6.57%，已持有 3/20」/「已到止盈价」 |
| 10:00 之后（复盘用） | 今天有没有漏执行 | 「买点已过，账本未结算」→ 去跑盘后管道核对 |

周末/节假日跑只会显示「待开盘」，不会拿上一个交易日的开盘价冒充买入日的价。

## 命令

```powershell
cd D:\AutoTestTools\Projects\stockdesk

# 联网拉实时价（realtime_data_provider 当前 = stocksdk）
backend\.venv\Scripts\python.exe tools\e1_watch.py

# 不联网，只看账本里还欠什么（待买入 / 持仓中 / 已放弃）
backend\.venv\Scripts\python.exe tools\e1_watch.py --offline

# 给脚本/通知用
backend\.venv\Scripts\python.exe tools\e1_watch.py --json
```

输出示例（2026-12-05 实跑）：

```
E1 盘中提醒（账本最新 2026-12-04）
  [待买入] 002888.SZ 惠威科技｜信号 14.95（2026-12-04）｜价 —｜待开盘：买入日 2026-12-07：开盘价 ≤ 上限 15.17 才买，涨超 1.5% 就放弃
  [持仓中] 603293.SH 埃泰克｜信号 26.72（2026-11-30）｜现价 25.63｜继续持有：现价 25.63 距止盈价 27.7095 还差 8.11%，已持有 3/20 个交易日（剩 17）
  合计：待买入 1 只 / 持仓中 3 只。仅提醒，不改账本。
```

## 口径来源

规则常量直接 import `beginner_picks`：`OPEN_GAP_SKIP=0.015`、`TAKE_PROFIT=0.05`、`HOLD_TRADING_DAYS=20`，
不在提醒里另写一套阈值。买入上限 = 信号价 × 1.015（按分取整），止盈价 = 买入开盘 × 1.05。

## 只读边界（硬约束）

- 只读 `data/user_data/tickflow.db` 的 `beginner_sessions`，不写；
- 只调实时行情：`stocksdk` 全市场快照里挑出需要的几只（失败回退 TickFlow 付费实时）；拿不到就打印「无行情」，不猜价；
- **绝不**调用 `flush_live_daily*` / `merge_live_daily*`，不写任何日 K 分区；
- 不 `run --rebuild`，不改 `verdict` / `picks` / `settled`；交易状态只由盘后管道的 `settle_log` 改。
- 单测 `tests/test_e1_watch.py` 把 `flush_live_daily` / `merge_live_daily_asset` 换成会抛异常的桩，并比对账本 payload 哈希前后一致。

## 与盘后管道的分工

```
盘中（人工触发 e1_watch）        盘后 15:30 自动（daily_pipeline）
  读账本 → 拉实时价              日K/enriched/指数 → E1 记账 → 到期结算
  只回答「买不买、还差多少」       只回答「今天选谁、昨天那笔算不算命中」
        └──── 都不写同一份数据：提醒不落库，结算只落 beginner_sessions ────┘
```
