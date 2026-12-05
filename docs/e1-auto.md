# E1 盘后自动跑（推荐记账 + 到期复盘）

盘后管道跑完日 K / enriched / 指数之后，自动执行一次 E1：**当日推荐落账本、到期名单结算**。
不需要记命令，也不需要守着电脑。

## 盘后自动跑什么

调度链（`backend/app/jobs/daily_pipeline.py`）：

```
15:30  cron daily_pipeline
  └─ _scheduled_pipeline_task(_pipeline_then_refresh)
       └─ run_now()            # 维表 → 日K → 除权 → enriched → 指数 → regime/主线 → 视图
            └─ _e1_step()      # 本轮新增：E1 推荐记账 + 到期复盘（进度 96→97）
```

`_e1_step` 只是壳，真正逻辑在 `backend/app/services/e1_daily_loop.py`（与 `tools/e1_daily.py` 共用一份）。

E1 步骤自身的四道门（任一不满足 → `status=skipped`，只记原因，**不写账本**）：

1. `as_of` = `kline_daily` 最大分区（最新定稿日）；
2. `as_of` 不等于未来日；若是今天，必须已过 15:05；
3. `kline_daily_enriched` 最大日必须等于日 K 最大日（指标没算完不选股）；
4. 推荐 payload 的 `as_of` 必须等于目标日（防混用旧分区）。

满足后：`build_beginner_picks` → `attach_review`（`pin_or_restore` + `save_snapshot_if_absent` 幂等）。
有票记名单，无票也记 `verdict=no_candidates` + 闸门 + 漏斗 —— 空仓同样是有效产出。

另外，本次管道若有阶段软失败（`stage_errors`：日K/指数/regime 等步骤出错，数据可能陈旧），
E1 直接 `skipped`，理由写明是哪一步失败 —— 宁可不记账，也不拿可疑数据定版当天名单。

复盘（`settle_log`）每次都跑，不依赖今天有没有票：口径是「买入次日起挂 +5%，否则最多 20 个交易日」。

## 结果怎么看

管道任务结果里多了一个 `e1_daily` 字段：

```json
{
  "status": "written | skipped | failed",
  "as_of": "2026-12-04",
  "verdict": "open | no_candidates",
  "pick_count": 1,
  "picks": [{"symbol": "002888.SZ", "name": "惠威科技", "signal_close": 14.95}],
  "reason": null,
  "review": {"sessions": 19, "settled_picks": 20, "stats": {...}},
  "elapsed_ms": 1266
}
```

- `skipped` 的 `reason` 直接写人话（如「enriched 最新 2026-12-03 落后于日 K 2026-12-04」）。
- `failed` 会同时打 ERROR 日志，但**不把整条管道判失败**：日 K/enriched 已落盘，数据没问题，只是 E1 这步没成。
- 进度条上是一张 `e1_daily` 卡片，96→97。

## 人怎么手动补跑

盘后电脑没开、或想立刻看结果：

```powershell
cd D:\AutoTestTools\Projects\stockdesk

# 只算不写账本，先看今天有没有票
backend\.venv\Scripts\python.exe tools\e1_daily.py run --dry-run

# 正式记账（同一天重复跑不会改已定版名单，只补结算字段）
backend\.venv\Scripts\python.exe tools\e1_daily.py run

# 结算到期名单并打印命中/未命中/仍持有
backend\.venv\Scripts\python.exe tools\e1_daily.py review --limit 10

# 当日定稿数据事后被纠正（如价格口径修复）才用，正常日更不要带
backend\.venv\Scripts\python.exe tools\e1_daily.py run --rebuild
```

手动跑与自动跑走同一份函数，结果一致；`--rebuild` 是唯一会覆盖当日定版的开关。

## 边界

- 不补造历史：没有跑过的日期（如 2026-12-02 / 12-03）不会因为某次补跑而生成账本行；`as_of` 不是最新定稿日一律拒绝。
- 不改策略：阈值、闸门、排序都在 `beginner_picks`，本轮挂接一行未动。
- 不宣传个股：文档里的 002888.SZ 只是 12-04 的样本数据（信号价 14.95、dd60 −33.2%），不是推荐承诺，也不写进任何文案/推送；胜率口径仍以账本「可卖日 +5%」结算为准，不用次日红盘冒充胜率。
