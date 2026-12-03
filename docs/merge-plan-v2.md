# 四个股票项目合并方案（修订稿 v2）

> 在评审稿 v1 基础上，按磁盘核对结论修订。当前仍只谈方案，未改业务代码。

## 0. 一句话结论

**不要硬并四个代码库。** 以 `tickflow-stock-panel` 为唯一可运行主工程；34 → 决策/纪律层；gupiao → 证据只读 + 可写研究工具链；DSA → 报告字段契约 + 推送增强（不搬代码）。旧仓打 tag 保留，只留一份日常入口。

合并理由是**能力互补**，不是某版历史评分：

| 事实 | 证据 |
|---|---|
| 已在往 tickflow 搬 | 磁盘上有 `custom_tsys_rise_screen.py`、`custom_e1_shadow.py`；`beginner_picks.py` 已接入 E1（**L3 核心**，且 `data/**` 被 gitignore，策略 `.py` 未进版本库） |
| tickflow 是唯一平台 | 数据管道 + 策略 + 回测 + Web + APScheduler + 飞书/企微；533 commits；已有 origin/upstream |
| 34 纪律完整、平台缺失 | `card/risk/monitor/journal` 等在 `trading_system/src/tsys/engine/`；无调度/推送；`:8686` 是主 UI |
| DSA 不宜并仓 | 浅克隆 1 commit；analyzer/agent/通知强耦合；只对标字段，不抽代码 |
| gupiao 价值在证据与门禁 | research.sqlite3 ~957MB、evidence.json ~316MB、raw_cache.sqlite3 ~390MB；`gate_registry` + `audit()` |

## 1. 覆盖边界（核对口径）

已核对：四仓文件树/活跃度/关键链路；34 engine 与 webapp；tickflow 二开文档与 stocksdk；DSA 浅克隆与 UI；gupiao 数据体积与日更写路径。

路径注意：34 源码根是 `trading_system/src/tsys/`，不是仓库根下的 `engine/`。

## 2. 现状对照（摘要）

| 维度 | 34 | tickflow | DSA | gupiao |
|---|---|---|---|---|
| 定位 | 选股栈 + 纪律层 | 量化工作台 | AI 报告产品 | 证据 + 方法论 |
| 数据 | 新浪主 / 东财备；`trading_system/data/tsys_data.db` ~667MB | TickFlow free-api + **stocksdk**；parquet + `tickflow.db` | `data_provider/` 24 文件 | 自写 urllib；大库本地 |
| UI | `:8686` 六视图（主入口） | ~22–27 路由 React | Web + agent | 无 |
| 调度/推送 | 无 | 有 | 有（多渠道） | 无 |
| Git | 41 / 2026-12-02 | 533 / 有 upstream | shallow 1 commit | 5 / 09-23 |

## 3. 能力矩阵结论

真正独有四块：**34 纪律执行**、**gupiao 证据/门禁**、**DSA 报告与多渠道推送经验**、**tickflow 平台**。行情/指标/名单/涨跌停等重复实现，最终只保留 tickflow 一条数据与策略容器。

「买入卡/仓位/monitor 必须移植」= **迁进 tickflow**，不是 34 缺这些模块。

## 4. 硬约束发现（决定形态）

1. **免费源已有 stocksdk**，不要再造 `freemarket` 第五套；TickFlow free-api ≠ 无 Key 全市场。
2. **自定义策略在磁盘、不在 git**；E1 今日名单是核心服务（L3），不是纯插件。
3. **34 = 选股 + 纪律**；丢 `:8686` 可以，但必须有流程对等，否则会双开。
4. **gupiao：证据可 RO，工具链必须可写**（runs/gate_cache/raw/tmp/factor）；不能整库只读。
5. **DSA schema/prompt 不是薄层**；按字段重定义，接到 tickflow 现有 `ai_reports`/`stock_reports`，不搬 analyzer。

## 5. 合并原则

1. **单一行情写入口**：只走 tickflow 数据管道（stocksdk / TickFlow）。
2. **单一日常入口**：一个启动 → 一个后端 + 一个前端 + 一个调度。
3. **扩展优先**：L1/L2 能做的不做 L3；L3（含改 `beginner_picks`）必须记入 `docs/merge-log.md`。
4. **证据不重算**：gupiao 大库挂载；34 证伪结论保留，不因合并抬高宣称。
5. **口径先对齐再替换**：同日名单/净值对拍通过后才停旧实现。
6. **账本唯一**：交易/持仓/推荐台账进 `data/user_data/tickflow.db`，不另建 `decision.db`。

## 6. 目标架构

```bash
D:\AutoTestTools\Projects\stockdesk\     ← 由 tickflow 复制，保留 .git，并挂 upstream
├─ backend/app/
│  ├─ ...                                ← 上游核心（含 beginner_picks / ai_reports，L3 改动登记）
│  ├─ plugins/
│  │  ├─ stocksdk/                       ← 已有：优先启用/加固（非新建 freemarket）
│  │  └─ announcements/                  ← 按需：公告/研报/回购等
│  └─ custom/
│     ├─ decision/                       ← 情绪/闸门/仓位/买入卡/监控/日志 API
│     └─ research/                       ← 证据查询 / 门禁展示（工具可写沙箱另置）
├─ frontend/src/custom/
│  ├─ decision/                          ← 今日决策 / 持仓 / 交易日志
│  └─ research/                          ← 研究库 / 门禁状态
├─ data/
│  ├─ kline_daily*/ …                    ← 行情唯一写入口
│  ├─ user_data/tickflow.db              ← 唯一账本（含原 E1 台账 + 纪律表）
│  ├─ strategies/custom/                 ← 改为可跟踪或 P0 强制备份
│  └─ research/ → 挂载 gupiao/data       ← 证据 RO
├─ tools/research/                       ← stocklab + 日更依赖（含 tmp/factor 必要部分）；可写工作区
├─ docs/merge-log.md                     ← L3 与口径对照记录
└─ 启动.bat
```

**三条主链路：**

1. **盘后 18:00**：增量数据 → 指标 → 策略/名单 → 环境与仓位 → 决策报告 → 写 `tickflow.db` → 单渠道推送
2. **盘中 14:40**：快照 → 名单刷新 → 买入卡/手数 → 提醒（不改账本）
3. **复盘**：收盘结算 → 纪律统计 → 纸面推荐到期复盘 → 经验库（按需）

## 7. 资产处置

### 7.1 34 → 决策层

| 源（均在 `trading_system/src/tsys/`） | 处置 |
|---|---|
| `engine/sentiment,risk,card,monitor,replay` | 移植到 `custom/decision/`；真正卡住名单流前先做 **P3a 扩展点或登记 L3** |
| `engine/journal` | 移植；存储改为 **`tickflow.db`** |
| `engine/pattern` | 拆入 `data/strategies/custom/`；spring 等证伪默认 disabled |
| `engine/score` | 仅展示分，不参与入选 |
| `engine/live_pick` / rise_screen | 继续 L1 策略 + 补 14:40；与现有 custom 对齐 |
| `engine/backtest` + portfolio 工具 | 不迁；作回归基线 |
| `datasource/*` | **不新建 freemarket**；对拍/缺口再薄适配补 stocksdk |
| `webapp/` | UI 丢弃；**P3 验收必须能停用 :8686 仍完成看盘→决策→复盘** |
| `tools/` 验证脚本、`docs/manual/` | 归档 / 迁方法论 |

### 7.2 tickflow → 主工程

原样保留管道、策略容器、回测、监控、页面。港美股代码留、默认只开 A 股。自定义策略纳入版本策略。E1 继续在核心服务演进并记 L3。P5 扩展现有报告/推送，不平行双轨 `custom/ai_report`。

### 7.3 gupiao → 研究层

| 资产 | 处置 |
|---|---|
| research.sqlite3 / evidence.json / raw_cache.sqlite3 | **原地 RO 挂载**（不复制双份） |
| `data/raw/`、reports、gate_cache | 工具链写路径 → **可写沙箱** |
| stocklab + scripts | `tools/research/` 子进程调用 |
| `gate_registry` | 保留；迁路径后 **重写锚点 + 重跑 audit** |
| scan_v1–v6 | 逻辑已影子化则归档源码 |
| `tmp/` | **实验脚本归档；`tmp/factor` 日更依赖保留或迁入 tools/research** |

### 7.4 DSA → 契约 only

| 资产 | 处置 |
|---|---|
| analyzer / pipeline / agent | **不搬**；按报告字段重定义 schema + 自有 prompt |
| 通知 | 只增强 tickflow 已有渠道（首期 **1 个主渠道**） |
| strategies yaml / data_provider / apps | 不并入；需要时按插件规范重写 |
| 浅克隆 | 若要对齐上游演进，另 unshallow/全量 clone，不把 1 commit 当完整历史 |

## 8. 分期实施

| 阶段 | 动作 | 验收 | 回滚 |
|---|---|---|---|
| **P0** | 复制/分支出 stockdesk；四仓 tag；冒烟存档；**备份 gitignored 的 `data/strategies/custom` 等**；挂 upstream | 基线目录齐全 | 删新目录 |
| **P1** | 启用/加固 stocksdk；标明 free-api 边界；与 34 **同复权口径**对拍；按需 announcements | 覆盖与字段契约达标；同口径收盘价误差 0；跨口径单独报告 | 切回原 provider |
| **P2** | 战法入 custom；证伪 disabled；策略可跟踪；补测试集一次消耗 | 与 34 同日名单重合 ≥90%，差异可解释 | 旧脚本只读 |
| **P3a** | 落地过滤/仓位/风控钩子，或登记 L3 接入点 | 扩展点有测试/merge-log | 回退钩子 |
| **P3b** | 移植纪律层 + 决策页；账本进 tickflow.db | **可停用 :8686** 完成日常闭环；纪律统计可对拍 | 旧 CLI |
| **P4** | 证据 RO + 工具可写；门禁锚点修复；决定是否保留 daily_update | 可查公告/案例；audit 与金标准一致 | 断挂载 |
| **P5** | 对标 DSA 字段的盘后报告 + **单渠道**推送 + 18:00/14:40（含交易日历与失败重试） | 字段完整可追溯；推送失败有日志 | 关调度 |
| **P6** | 单入口、文档、停双写 | 只用 stockdesk 完成全流程 | 回 tag |

## 9. 口径回归金标准

| 对照 | 金标准 | 容忍 |
|---|---|---|
| 行情 | 34 `trading_system/data/tsys_data.db` 同日收盘 | **同口径 0**；禁止混复权 |
| E1 名单 | beginner_picks 重放证据 | 重合 ≥95% |
| 34 名单 | 选定 3 个交易日 daily | ≥90%；实时 vs 收盘须注明 |
| 回测 | 34 portfolio 同区间同成本同 T+1 | 总收益差 ≤0.5pp |
| 门禁 | 迁路径后 audit | 与修订锚点表一致 |

## 10. 风险与对策

| 风险 | 对策 |
|---|---|
| 上游冲突 | 业务落 plugins/custom/可跟踪策略；L3 记 merge-log |
| 免费源限流 | stocksdk 健康检查 + 失败清单；不用假数据补齐 |
| 策略文件丢失 | P0 备份 gitignore 资产 |
| 以为 custom 目录自动生效 | P3a 先做真钩子 |
| gupiao 只读导致日更失败 | 证据 RO / 工具 RW 分离 |
| 合并被当成能力升级 | 禁止抬高宣称；E1 仍是可卖 +5%/20 日口径 |

## 11. 明确不做

1. 不重写第二套 React，不保留 34 为日常 UI（仅过渡期可双开）。
2. 不并入 DSA 代码与 346K 行。
3. 不新建 `freemarket` 平行源；不新建 `decision.db`。
4. 不合并异构库 schema。
5. 不做自动交易/券商下单。
6. 不因合并抬高策略宣称。
7. 不删旧仓文件；只 tag、不清理。

## 12. D1–D6（方案默认拍板）

| # | 决定 |
|---|---|
| D1 | 主干 = **tickflow** |
| D2 | 港美股 **代码保留、默认只开 A 股** |
| D3 | AI **保留，首期只做盘后一份**；逐股延后 |
| D4 | 推送 **只做 1 个主渠道**（企微或飞书二选一） |
| D5 | gupiao **原地挂载**（证据 RO；工具另开可写区） |
| D6 | 落地路径 **`D:\AutoTestTools\Projects\stockdesk`**，复制后 **必须挂 upstream** |
