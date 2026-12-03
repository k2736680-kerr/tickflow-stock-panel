# P0 基线报告（2026-12-03）

> 方案依据：`docs/merge-plan-v2.md`。本阶段只复制、冻结、备份、冒烟，**未修改任何业务代码**。

## 一、完成清单

| # | 动作 | 结果 |
|---|---|---|
| 1 | 由 tickflow 复制出主工程 | `D:\AutoTestTools\Projects\stockdesk`（1,168 个行情数据文件 + 后端 + 前端 + .git 历史） |
| 2 | 挂 upstream | `upstream = https://github.com/shy3130/tickflow-stock-panel.git`；`origin = git@github.com:k2736680-kerr/tickflow-stock-panel.git` |
| 3 | 四仓冻结 tag | 全部打上 `pre-merge-20261203`（34 / tickflow / dsa / gupiao） |
| 4 | gitignored 资产备份 | `D:\AutoTestTools\Projects\stockdesk-backup\p0-20261203\`，14 个文件 + SHA256 清单 |
| 5 | 冒烟 | 后端编译/导入、前端产物、三个数据库、数据目录，全部通过（详见第三节） |

## 二、冻结时的仓库状态

| 仓库 | HEAD | 分支 | 未提交 | tag |
|---|---|---|---|---|
| 34 | `e46aa68` | main | 0 | `pre-merge-20261203` |
| tickflow | `1e4c26a` | main | 0 | `pre-merge-20261203` |
| dsa | `a780a5b` | main | 3（diff 为空，见 `status-dsa.txt`） | `pre-merge-20261203` |
| gupiao | `24635be` | main | 8（已导出 `uncommitted-gupiao.patch`，56 行） | `pre-merge-20261203` |

## 三、冒烟结果

| 检查 | 结果 |
|---|---|
| 后端全量语法编译（`compileall backend/app`） | **COMPILE_OK** |
| 导入 `app.main` | **IMPORT_OK**，FastAPI |
| 后端 venv | Python 3.12.10，`sys.prefix` 已指向新工程（venv 可重定位，无需重建） |
| 前端构建产物 | `frontend/dist/index.html` 存在，assets 71 个文件 |
| Node / npm | v22.23.2 / 10.9.8 |
| 行情数据 | `kline_daily` 282 个文件，`kline_daily_enriched` 282 个 |
| 自定义策略 | `data/strategies/custom/` 2 个 `.py`（E1、TSYS rise_screen） |
| `user_data/tickflow.db` | 2 张表：`beginner_sessions`、`beginner_snapshots` |
| gupiao 研究库 | `research.sqlite3` 3 张表（audit / records / sqlite_sequence），`evidence.json` 316MB |
| 34 行情库（只读核对） | 667.2MB，10 张表，`daily` **4,937,322 行**；另有 analyst 41,555、buyback 14,364、events_holder 35,568、events_predict 50,762 |

## 四、与方案 v2 的偏差（3 条，均已知）

1. **自定义策略确实未进版本库**：`.gitignore:46` 的 `data/**` 覆盖了 `data/strategies/custom/*.py`。P0 已做仓库外备份；"改为可跟踪"留到 P2，避免现在改 ignore 规则。
2. **`tickflow.db` 目前只有 E1 两张表**，还没有纪律/持仓/交易日志表。P3b 再扩表，P0 不动 schema。
3. **备份没有放进仓库**：`data/user_data/secrets.json` 含本机凭据，若放 `docs/baseline` 会被 git 收进去。已改放 `stockdesk-backup`（仓库外），并生成 SHA256。

## 五、P1 的下一步（等你一句话即可开工）

1. 启用并加固 `plugins/stocksdk`，明确 TickFlow free-api 的能力边界（单股历史日 K，不是全市场）。
2. 选 **2026-12-02** 作为对拍日：用新工程与 34 的 `tsys_data.db` 比同一批股票的**同复权口径**收盘价，误差必须为 0；跨口径单独列报告，禁止混算。
3. 覆盖度检查：全市场标的数、日线覆盖 ≥95%、字段契约（symbol/date/OHLCV/amount）。
4. 产出 `docs/p1-data-parity.md`：对拍明细 + 缺口清单 + 是否切默认源。

## 六、回滚

- 新工程：直接删除 `D:\AutoTestTools\Projects\stockdesk`。
- 旧仓库：`git checkout pre-merge-20261203` 即可回到冻结态；未提交改动在 `stockdesk-backup\p0-20261203`。
