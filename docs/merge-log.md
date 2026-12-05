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
| 2026-12-05 | P1 | L3 | `app/indicators/pipeline.py::_factor_shape` / `_apply_adj_factor`、`backend/tests/test_adj_factor.py` | 复权前先判因子形态（`ratio` / `level` / `invalid`）：`ratio` 保留 `cumprod`；`level` 改 `raw × level(t)/level(最新)` 不累乘；`invalid` 原样返回不复权并 warning。7 条单测 | `adj_factor` 是每天漂移的水平值，被当事件比值 `cum_prod`，复权价跨日塌缩（11-19 enriched 收盘仅为实价 1.7%） | `git revert <此 commit>`；E1/复盘不读 enriched，回滚只影响图表价 |
| 2026-12-05 | P1 | L3 | `app/jobs/daily_pipeline.py::run_now`（新增 `_e1_step`）、`app/services/beginner_pick_review.py::refresh_after_pipeline` | 盘后管道在日 K/enriched/指数/视图全部完成之后追一步 E1（`run_now` 结果新增 `e1_daily`）；原 `refresh_after_pipeline` 的 build+attach 逻辑收拢到新模块并改为委托，删除管道尾部静默 try/except 调用 | E1 之前只是被 `refresh_after_pipeline` 顺手跑一次：无定稿校验（as_of 可能取错日）、异常被 `logger.exception` 吞掉、管道结果里看不到成功/跳过/失败 | `git revert <此 commit>`；E1 只是账本写入，回滚不影响行情数据 |
| 2026-12-05 | P1 | L2 | 新增 `app/services/e1_daily_loop.py`；`tools/e1_daily.py` 改为薄壳 | 四道门（最新定稿日 / 未来日 / 今日 15:05 / enriched 不落后）+ 推荐 + 记账 + 复盘集中一处，CLI 与管道共用 `run_once / review_log / run_and_review`；返回 `status=written|skipped|failed + reason`，不抛异常 | 同一套校验被 CLI 和管道各写一遍迟早漂移；任务结果需要机器可读的 E1 状态 | 纯新增 + CLI 调用方式变化，revert 即回旧 CLI |
| 2026-12-05 | P1 | L2 | 新增 `app/services/e1_watch.py` + `tools/e1_watch.py`；`backend/tests/test_e1_watch.py` 6 条 | 盘中只读提醒：账本待买入/未到期持仓 × 实时价，按 `OPEN_GAP_SKIP/TAKE_PROFIT/HOLD_TRADING_DAYS` 判「待开盘/可买/不追/还差多少」；只在买入日（信号日次一交易日）才用开盘价判 1.5%；不连 repo 写接口、不加 job、不发通知 | 盘后账本有了，但开盘那一下没人拦「高开追不追」；执行层需要一个不改数据、随手能跑的检查 | 纯新增文件，删除即回 |
| 2026-12-05 | P1 | L2 | `app/services/beginner_pick_review.py::summarize` | `empty_days` 由只认 `pick_mode == "e1_skip_regime"` 改为「`e1_empty` / `verdict == no_candidates` / 无名单」三者任一；结算规则不改 | 实际空仓日账本记的是 `e1_empty`，复盘汇总一直显示「空仓日 0」（真实 8 天），会把分母讲错 | 单行表达式，revert 即回 |
| 2026-12-05 | P1 | 数据（enriched 重算） | 新增 `tools/parity/recompute_enriched_days.py`；重写 `kline_daily_enriched` 11-02~12-01 共 21 个分区 | 只重写 enriched 分区（旧分区备份到 `stockdesk-backup/enriched-dirty/<date>/`），保留混排分区里的港美行、只替换 A 股行；21 天 A 股 `max\|enr-raw\|=0` | 复原被因子口径带歪的 enriched 价格（11-04~12-01 收盘中位由实价 0.0~0.72 倍回到 1.0） | 分区备份可回灌，代码 revert 即回旧行为 |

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

## 已实施 L3 说明（2026-12-05，`adj_factor` 形态判据）

`adj_factor/all.parquet` 的取证结论：73,191 行、5,577 只、2026-11-10~12-02，每只票**每个交易日一行**且值天天变（`000001.SZ` 164.28→164.78→…；`603900.SH` 1.9156→1.8998→…），`ex_factor` 日变动与该股当日原始收益负相关（斜率约 −0.18~−0.29）。既不是「除权日才跳的累计水平」，也不是「非事件日恒为 1 的事件比值」。另：`tf.klines.ex_factors` 当前返回 `PermissionError: 无除权因子查询权限`（免费档），`adj_factor_provider=same_as_daily`，所以无法靠重拉修数据。

| 位置 | 实际改动 | 语义 |
|---|---|---|
| `backend/app/indicators/pipeline.py::_factor_shape` | 新增形态判据：相邻交易日变化 ≤1e-6 的占比 ≥0.8 时，值中位数在 [0.5,1.5] 判 `ratio` 否则 `level`；扁平占比 ≥0.5 且中位数在 [0.5,1.5] 也判 `ratio`；每票仅一行判 `ratio`；其余 `invalid` | 先认数据是什么，再决定怎么算 |
| `backend/app/indicators/pipeline.py::_apply_adj_factor` | `ratio`：保留原 `cumprod` 路径（语义 pre/post，10 送 10 记 2.0）；`level`：改为 `raw × level(t)/level(最新)`，不做累乘，`ex_rights` 按「水平值相对前一交易日是否变化」判；`invalid`：原样返回 raw + `logger.warning` | 不再对累计水平做 `cum_prod`；不可用因子直接不参与复权 |
| `backend/tests/test_adj_factor.py` | 7 条：ratio 稀疏事件 / level 密集恒定 / invalid 漂移 / level 连续且仅事件日 `ex_rights` / ratio 连续 / invalid 原样返回 / 空因子透传 | 覆盖三种形态与回归 |

回滚方式：`git revert <此 commit>`。E1 与复盘不读 enriched，回滚只影响 enriched / 图表价格。

| 2026-12-05 | enriched 重算后收盘价 vs 原始日 K（11-02~12-04，逐日全样本 join） | `kline_daily.close` | 24 个交易日 `max\|enr-raw\|` 全为 0；唯一非零 11-02 = 2.6，落在 3 只未重算的 `.HK` 旧行（A 股行 0） | enriched 已与不复权实价一致 |
| 2026-12-05 | 抽样连续性（000001.SZ / 600519.SH / 002888.SZ，11-19 / 11-30 / 12-01 / 12-04） | 手工日收益 | enriched 与 raw 逐个相等（000001：+1.50% / −0.49% / +0.25%），无事件倍跳 | 修复后无残留跳变 |
| 2026-12-05 | 重算后 12-04 E1 只读复跑（`run --dry-run`，不写账本） | 定版账本 12-04 行 | dd60 702、amt_q 159、量比 9、名单 1 只 002888.SZ 信号价 14.95，与账本完全一致 | 重算未触碰 E1 阈值/闸门/取价 |
| 2026-12-05 | 复盘可复现（001366.SZ 11-25、603813.SH 11-17） | 原始日 K 手算 | 001366：信号 9.79 / 次开 9.82 / 阈值 10.311 / 12-01 高 10.55 → 命中；603813：信号价账本 22.02（现行分区 21.96）/ 次开 21.66 / 阈值 22.743 / 11-19 高 22.9 → 命中 | 复盘结论可用；账本与事后修订分区的 0.27% 差已记档 |

| 2026-12-05 | 盘后 E1 挂接：「未定稿」路径 | 单测 `test_pre_close_skips_without_calling_picks` | `is_close_final=False` 时 `status=skipped`、reason 含 15:05、`build_beginner_picks` 零调用、`user_data/tickflow.db` 未创建 | 盘中/未过 15:05 不可能写账本 |
| 2026-12-05 | 盘后 E1 挂接：定稿 + 幂等 | 单测 `test_final_day_writes_and_is_idempotent` + 真实账本冒烟 | 单测：两次 `run_and_review` 后 `beginner_sessions` 只有 1 行、picks 仍 `002888.SZ@14.95`；真账本跑一次 `status=written`、19 行→19 行、12-04 payload 逐字段一致 | 12-04 定版不会被新 job 改写 |
| 2026-12-05 | 盘后 E1 挂接：管道可见性 | 单测 `test_run_now_exposes_e1_status` | `run_now` 结果含 `e1_daily` 字段（status/reason/review），失败不打成管道失败但结果与 ERROR 日志可见 | 不用翻日志也能知道今天有没有记账 |
| 2026-12-05 | P2 | L2 | 新增 `scripts/backend_headless.ps1`、`scripts/install-autostart.ps1`、`docs/daemon.md` | 后台常驻入口（无窗口 uvicorn，日志落 `data\logs`）+ 登录自启（HKCU Run，`-Status`/`-Uninstall`）+ 启停/自动链路说明；不动后端代码、不加定时任务 | 只有后端进程活着 APScheduler 才会在 15:30 跑管道；之前只能靠双击 `启动.bat` 且窗口不能关，实际经常没跑 | 删除 Run 项+两个脚本即回，不碰数据 |

## 待实施 L3

（空）


## 已实施 L3 说明（2026-12-04）

| 位置 | 实际改动 | 语义 |
|---|---|---|
| `backend/app/market_time.py` | `CLOSE_FINAL_TIME = 15:05` + `is_close_final(now=None)` | 北京时间 ≥15:05 视为当日定稿；naive datetime 按北京时间解释 |
| `backend/app/services/kline_sync.py::sync_daily_by_quotes` | 入口判定，未定稿 `return 0`，不调行情接口 | 盘中不再产生当日快照分区 |
| `backend/app/tickflow/repository.py::flush_live_daily_asset` | `ds == cn_today()` 且未定稿 → 直接 return | 兜住 `quote_service` 等其它调用方；历史分区补数不受影响 |
| `backend/tests/test_close_final_guard.py` | 6 条用例 | 10:43 不落盘 / 15:05 后可写 / 历史分区不受限 / 边界 15:04:59 |

回滚方式：`git revert f6ca05e`（护栏 commit）。护栏只影响「当日分区何时可写」，不改变任何价格计算与数据源选择。

