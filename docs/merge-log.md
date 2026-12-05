# merge-log

记录 L3 改动（直接修改上游核心源码）与口径对照结果。L1/L2 扩展不记在此，除非影响口径。

| 日期 | 阶段 | 类型 | 文件 | 改动 | 原因 | 回滚点 |
|---|---|---|---|---|---|---|
| 2026-12-03 | P0 | 基线 | — | 由 tickflow 复制出 stockdesk，挂 upstream，四仓 tag `pre-merge-20261203` | 建立可回滚基线 | 删除 stockdesk |
| 2026-12-04 | P1 | L3 | `app/market_time.py`、`app/services/kline_sync.py`、`app/tickflow/repository.py` | 新增 `is_close_final()`（15:05 定稿）；`sync_daily_by_quotes` 未定稿直接 return 0；`flush_live_daily_asset` 拒绝盘中写当日分区。净增约 20 行，无重构 | 2026-12-02 分区被 10:43 快照整分区覆写（close=last_price），污染收盘价与均线，进而污染推荐与复盘 | `git revert f6ca05e`；或回 `pre-merge-20261203` / 基线 `b7a80a9` |
| 2026-12-04 | P1 | L3 | `app/tickflow/repository.py::merge_live_daily_asset` | 与 flush 同一条 15:05 护栏：当日分区未定稿拒绝 merge 写入（+2 条单测） | 自选实时刷新（`quote_service` L907/916/923）会把 last_price 以 merge 方式写进当日 kline_daily，是 flush 之外的旁路 | `git revert <此 commit>` |
| 2026-12-04 | P1 | 配置（非代码） | `data/user_data/preferences.json`（gitignored，不入库） | `daily_data_provider`：`stocksdk` → **`tickflow`**；`realtime_data_provider` 保持 `stocksdk` | 为避免跨日混源破坏已验证推荐口径：写入 `kline_daily` 的定稿历史日 K 必须是单一主源，与 34 不复权对拍才成立 | 改回 `stocksdk`（不建议，会重新引入混源风险） |
| 2026-12-05 | P1 | 数据（指针补齐） | `kline_index_daily` / `kline_index_enriched` 的 `date=2026-12-02/03/04` | 各 599 行，TickFlow `kline.daily.batch`（adjust=none）写入；修前序列停在 12-01 | 指数 MA20 / CSI300 闸门读不到最近三天，「大盘在 20 日线上方」判断停在 12-01（修前 True，按 12-04 收盘应为 False） | 删这三个分区（数据可重拉，无代码回滚） |
| 2026-12-05 | P1 | 数据（量能统一） | `kline_daily` 的 `date=2026-11-23 ~ 2026-12-01` 与 `2026-12-04` 整分区 | 逐日备份→删分区→TickFlow 全量重拉：5,569 / 5,575 / 5,572 / 5,577 / 5,575 / 5,577 / 5,572 / 5,575 行；全部 8 列无 `quote_ts`；enriched 重算 10 日 55,738 行 | 11-23~12-01 的 `volume/amount` 混了 stocksdk 与旧 TickFlow 两条写入路径，同一序列里存在 10²/10⁴ 量纲错位，会污染量比与成交额分位 | 分区备份在 `stockdesk-backup\p1-dirty\<日期>\`，可回灌 |
| 2026-12-05 | P1 | 数据（量纲修复） | `kline_daily` 的 `date=2026-11-19`、`date=2026-11-20` 整分区 | 同路径重写：5,572 / 5,571 行；8 列无 `quote_ts`；`volume` 手、`amount` 元，`amount=万元` 与 `volume=股` 错位行归零；enriched 重算 12 日 66,881 行（11-19~12-04，vol5/amt20 窗口跨界） | 这两天的旧 TickFlow 行 4,627 / 4,889 行 amount 为万元（差 10⁴）、582 / 583 行 volume 为股（差 10²），使 11-20~11-27 这 583 只票的 `vol5` 放大 100 倍、「放量」判定失效（复盘漏票） | 分区备份在 `stockdesk-backup\p1-dirty\2026-11-19\`、`...\2026-11-20\` |
| 2026-12-05 | P1 | L3 | `app/services/beginner_picks.py::_load_e1_history` | E1 历史改读 `kline_daily` 原始日 K（配合新增 `repository.peek_recent_daily`），enriched 仅兜底；阈值 / 闸门 / 排序一行未改 | `enriched.close/high` 是前复权价，而 `adj_factor` 每天存的是累计因子水平、被 `_apply_adj_factor` 当事件比值 cum_prod，跨日尺度漂移（`enriched/daily` 收盘比中位：11-19 0.017 → 11-30 0.514 → 12-01 0.717 → 12-02 起 1.000），60 日窗口跨这些分区时 dd60 被系统性抹平 | `git revert <此 commit>`；策略逻辑无改动，回滚只影响取价 |
| 2026-12-05 | P1 | L3 | `app/services/beginner_pick_review.py::settle_log` | 结算取价改用 `repository.get_raw_daily_batch`（原始日 K），不再用 enriched 前复权价；结算规则（T+1 开盘、1.5% 不追、+5%/20 日）未改 | 信号价是不复权收盘，成交却用复权价，gap 与 +5% 判定算歪：11-25 001366.SZ 修前 buy_open 8.58（假 -12% gap）→ 修后 9.82（真实 +0.3%）；11-04 603900.SH 修前「假成交」→ 修后高开 +1.87% 超限、`未成交` | 同上 |
| 2026-12-05 | P1 | L2 | `app/tickflow/repository.py` | 新增 `peek_recent_daily()` / `get_raw_daily_batch()`（读 `kline_daily`，`scan_daily_parquet` 容忍混签名分区）与 `_daily_glob`；不改任何现有方法行为 | 给 E1 / 复盘提供不复权实价读取入口，避免它们为了取价去读 enriched | 纯新增方法，revert 即恢复 |

## 口径对照

| 日期 | 对照项 | 金标准 | 结果 | 结论 |
|---|---|---|---|---|
| 2026-12-04 | 不复权收盘价（2025-11-03 / 11-04 / 2026-06-30 / 2026-12-01） | 34 `tsys_data.db#daily` | 交集 4,935 / 4,934 / 4,985 / 5,024 全部零误差，max 0.0 | 口径一致，通过 |
| 2026-12-04 | 不复权收盘价（2026-12-02） | 同上 | 修复前零误差 251/4,099（6.1%）；自愈后 **5,025/5,025 零误差** | 修复前为 10:43 盘中快照；已按定稿历史日 K 重写并复核通过 |
| 2026-12-04 | 2026-12-02 自愈 | 34 `tsys_data.db#daily` | 脏分区仓外备份 → TickFlow 批量重拉（adjust=none）5,573 行 → enriched 重算 5,573 行 | 数据操作，非代码改动；未换源（显式绕过 preferences=stocksdk） |
| 2026-12-04 | 不复权收盘价（2026-12-03 / 12-02 / 12-01） | 34 `tsys_data.db#daily` | 交集 5,024 / 5,025 / 5,024，**全部零误差**，max\|diff\|=0.0，仅 34 侧 0 只 | 12-03 为新补定稿日（5,573 行 + enriched 5,573 行），主源 TickFlow；通过 |
| 2026-12-04 | 混源盘点（未重刷） | `kline_daily` 分区签名 | 32 个分区含 stocksdk 签名（2026-10-19 ~ 12-01），其中 11-18/11-19/11-20/11-23/11-24 全为 stocksdk，11-25~12-01 为同日混源；12-02/12-03 纯 TickFlow | 收盘价已对拍一致，但 `volume/amount` 量端口径不同，对拍检不出；按约束只列清单未重刷，详见 `docs/p1-data-parity.md` §12.3 |
| 2026-12-05 | 不复权收盘价（10 天：12-04 ~ 11-23） | 34 `tsys_data.db#daily` | 交集 5,025 / 5,024 / 5,025 / 5,024 / 5,027 / 5,027 / 5,027 / 5,023 / 5,025 / 5,020，**全部零误差**，max\|diff\|=0.0，仅 34 侧 0 只 | 量能统一后价格口径未变，通过 |
| 2026-12-05 | 指数点验（上证/沪深300/深成/创业板，12-01~12-04） | 新浪 `CN_MarketData.getKLineData` 历史日线 | 16 个点最大偏差 0.001（新浪 3 位小数四舍五入） | 指数补齐值可信 |
| 2026-12-05 | 不复权收盘价（2026-11-20 / 11-19） | 34 `tsys_data.db#daily` | 交集 5,023 / 5,023，**零误差**，max\|diff\|=0.0，仅 34 侧 0 | 量纲重刷后价格口径未变 |
| 2026-12-05 | 量纲抽检（11-19 / 11-20 / 11-23 / 12-04） | 34 `daily.volume`（股） | `volume/34volume` 中位均 0.010；`amount/close/34volume` 中位 1.008 / 1.017 / 0.975 / 1.024；万元行与股行均 0 | 量纲已与近端口径一致 |
| 2026-12-05 | E1 12-04 取价口径（同一份定稿数据） | 34 `daily` 002888.SZ 12-04 close 14.95、60 日高 22.37 | 修前（enriched 前复权）：dd60 通过 13、amt_q 4、量比 0、名单 0（假空仓）；修后（原始不复权）：dd60 702、amt_q 159、量比 9、名单 1（002888.SZ，信号价 14.95，dd60 -33.2%，amt_q 15.9，量比 2.08） | 空仓结论是 enriched 跨日尺度漂移造成的，已改取价并重定版 12-04 |
| 2026-12-05 | E1 复盘取价（2026-11-25 / 11-04） | 34 `daily` 次开/T+1 | 11-25 001366.SZ：修前 buy_open 8.5829、判「命中」→ 修后 9.82（+0.3%）、12-01 摸 +5% 命中；11-04 603900.SH：修前 buy_open 0.0002、假成交 → 修后 5.44（+1.87% 高开超限）`未成交` | 结算已用原始价；因因子口径歪导致的假成交/假命中已消失 |

## 待实施 L3

`adj_factor` 口径归一 + enriched 全量重算（未做，等决策）：

- 现象：`data/adj_factor/all.parquet`（73,191 行，5,577 只，2026-11-10~12-02）每行 `ex_factor` 是**当日累计复权水平**（`000001.SZ` 164.28、`603900.SH` 1.96），不是当日事件比值；`_apply_adj_factor` 按「事件比值」做 `cum_prod` 后，复权价跨日以因子速度漂移。
- 影响：`kline_daily_enriched` 的 `open/high/low/close` 在 11-10 之后不可信（11-19 中位只有实价的 1.7%）；凡读 enriched 价格的多日指标（K 线图复权价、dd60、动量）都会歪。E1/复盘已改为读原始日 K，绕开该问题；但 enriched 本身仍错。
- 建议修法：先按 `ex_factor` 归一化为事件比值（同日 level / 前日 level），再复权；然后全量重算 enriched（300 日 × ~5,575 只）。属全量重算，本轮不做。

## 已实施 L3 说明（2026-12-04）

| 位置 | 实际改动 | 语义 |
|---|---|---|
| `backend/app/market_time.py` | `CLOSE_FINAL_TIME = 15:05` + `is_close_final(now=None)` | 北京时间 ≥15:05 视为当日定稿；naive datetime 按北京时间解释 |
| `backend/app/services/kline_sync.py::sync_daily_by_quotes` | 入口判定，未定稿 `return 0`，不调行情接口 | 盘中不再产生当日快照分区 |
| `backend/app/tickflow/repository.py::flush_live_daily_asset` | `ds == cn_today()` 且未定稿 → 直接 return | 兜住 `quote_service` 等其它调用方；历史分区补数不受影响 |
| `backend/tests/test_close_final_guard.py` | 6 条用例 | 10:43 不落盘 / 15:05 后可写 / 历史分区不受限 / 边界 15:04:59 |

回滚方式：`git revert f6ca05e`（护栏 commit）。护栏只影响「当日分区何时可写」，不改变任何价格计算与数据源选择。

