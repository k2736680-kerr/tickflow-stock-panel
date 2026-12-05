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

## 待实施 L3

（无。2026-12-04 的两条护栏已实施，见上表。）

## 已实施 L3 说明（2026-12-04）

| 位置 | 实际改动 | 语义 |
|---|---|---|
| `backend/app/market_time.py` | `CLOSE_FINAL_TIME = 15:05` + `is_close_final(now=None)` | 北京时间 ≥15:05 视为当日定稿；naive datetime 按北京时间解释 |
| `backend/app/services/kline_sync.py::sync_daily_by_quotes` | 入口判定，未定稿 `return 0`，不调行情接口 | 盘中不再产生当日快照分区 |
| `backend/app/tickflow/repository.py::flush_live_daily_asset` | `ds == cn_today()` 且未定稿 → 直接 return | 兜住 `quote_service` 等其它调用方；历史分区补数不受影响 |
| `backend/tests/test_close_final_guard.py` | 6 条用例 | 10:43 不落盘 / 15:05 后可写 / 历史分区不受限 / 边界 15:04:59 |

回滚方式：`git revert f6ca05e`（护栏 commit）。护栏只影响「当日分区何时可写」，不改变任何价格计算与数据源选择。

