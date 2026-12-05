# E1 日更闭环：定稿日推荐 → 唯一账本 → 次日复盘

一条命令跑完「当天定稿日推荐 + 记账 + 复盘已到期名单」。策略逻辑、闸门、口径一律不改，只做定稿校验和串流程。

```
# 每个交易日 15:05 之后（盘后管道把当日 kline_daily / enriched 落完之后）跑一次
backend\.venv\Scripts\python.exe tools\e1_daily.py run

# 只算不写账本，先看一眼今天有没有票
backend\.venv\Scripts\python.exe tools\e1_daily.py run --dry-run

# 次日/随时复盘：结算已到期名单，输出命中 / 未命中 / 未成交 / 仍持有
backend\.venv\Scripts\python.exe tools\e1_daily.py review
backend\.venv\Scripts\python.exe tools\e1_daily.py review --as-of 2026-11-25 --limit 5
```

`run` 的硬校验（不满足直接退出，不会写半成品）：

1. `as_of` = 最新定稿日（`kline_daily` 最大分区），且必须等于 `kline_daily_enriched` 最大分区 —— enriched 落后说明指标还没算，先去跑盘后管道。
2. `as_of` 不能是未来日；若是今天，必须已过 15:05（`market_time.is_close_final`），盘中拒绝出推荐。
3. 推荐 payload 的 `as_of` 必须等于目标日，否则判为混用旧分区，中止。

正常日更不要加 `--rebuild`：同日已有的定版快照会被锁定（`pin_or_restore`），防止盘中结论被后续快照顶掉。只有「当天的定稿数据事后被纠正」时才用 `run --rebuild` 重定版当日。

## 账本

唯一账本 `data/user_data/tickflow.db`（gitignored，不入库）：

| 表 | 主键 | 内容 |
|---|---|---|
| `beginner_sessions` | `as_of` | 每个定稿日一行：`verdict` / `pick_mode` / `csi_band` / `g1` / `gates` / `funnel` / `picks`（含 signal_close、dd60、amt_q、vol_ratio_5d、reasons）+ 结算字段 |
| `beginner_snapshots` | `as_of` | 当日定版快照（防盘中顶替），`archived_at` 记录定版时刻 |

空仓日也落库（`verdict=no_candidates` / `pick_mode=e1_empty`，带完整闸门与漏斗数字），不允许为了「有输出」放宽闸门。结算字段（`buy_date / buy_open / next_high / next_close / gap / skipped_gap / tp_hit / tp_date / tp_checked_days / tplus1_*`）全部由已定稿的次日 K 线回填，不是预测值。

## 复盘口径

- 信号价 = 定稿日收盘；**次日开盘买**；开盘相对信号收盘涨幅 >1.5% 记 `未成交(高开超限)`，不追。
- 买入当天不可卖；从买入后的下一个交易日起，最多 20 个交易日，日内最高价 ≥ 买入开盘价 ×1.05 即 `命中(+5%止盈)`。
- 20 个交易日到期仍未摸到 +5%：`未命中(20日到期)`；不足 20 日且未命中：`仍持有(n/20)`。
- `次日收盘红` 只是记录字段（`next_close_vs_signal`），**不是止盈命中率**，别当胜率引用。

## 价格来源（重要）

E1 选股与复盘一律读 **`kline_daily` 原始日 K（不复权实价）**，不读 `kline_daily_enriched`：

- E1 的 dd60 / 20 日动量 / 次日开盘买都是「同一只票跨多日比价」，必须用同一价格尺度。
- `enriched` 存的是前复权价，而 `data/adj_factor/all.parquet` 每天给的是**累计因子水平**（如 `000001.SZ` 164.28），`indicators/pipeline._apply_adj_factor` 把它当「事件比值」做 `cum_prod`，于是同一只票相邻两天的复权价会按天漂移。
- 实测（`enriched.close / kline_daily.close` 中位比值）：11-19 = 0.017、11-23 = 0.041、11-30 = 0.514、12-01 = 0.717、12-02 起 = 1.000。也就是说 11-19~12-01 的 enriched 分区彼此尺度不一致，60 日窗口跨这些分区时 dd60 被系统性抹平。

修前修后同一份 12-04 数据（同一套闸门和阈值，只换价格来源）：

| 漏斗 | 修前（enriched 前复权） | 修后（原始不复权） |
|---|---|---|
| dd60 通过 | 13 | 702 |
| amt_q 通过 | 4 | 159 |
| 量比通过 | 0 | 9 |
| 最终名单 | 0（空仓） | 1（002888.SZ 惠威科技，信号价 14.95，dd60 -33.2%，amt_q 15.9，量比 2.08） |

所以 12-04 首次落库的 `no_candidates` 是数据口径造成的假空仓，已用 `run --rebuild` 重定版为「1 只」。

**未修的部分**：`enriched` 本身的前复权仍然错（K 线图、其他读 enriched 指标的页面会跟着歪）。修法是先把 `adj_factor` 归一成「事件比值」再复权，然后全量重算 enriched —— 属于全量重算，本轮不做，等大脑决策。

## 本轮已知边界

- `beginner_sessions` 里 2026-12-02 / 12-03 没有行：这两天当时没跑定版流程，历史缺口不补造（不伪造当时的推荐）。
- 11-19 之前的旧 session 会跟着新取价重算结算字段；这些日期的 `kline_daily` 分区价格已与 34 对拍过，但更早的混源分区（10-19 起 25 个 `quote_ts` 分区）本轮不动。
- 账本里的 `summarize()["next_close_win_rate"]` 是次日收盘红比例，属记录口径；规则变更门槛（40 个已结算日）未满，只记不改规则。
