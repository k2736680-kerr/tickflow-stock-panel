# 后台常驻 / 开机自启（Windows）

一句话：**只有后端进程活着，盘后 15:30 才会自动抓数据、自动记账。** 关掉窗口/关机 = 停。

## 三种入口（按使用频率排）

| 入口 | 做什么 |
|---|---|
| 桌面「**TickFlow 面板**」 | 检查后台是否在跑（没跑自动拉起，最多等 90 秒）→ 打开浏览器 http://127.0.0.1:3018 |
| 桌面「**TickFlow 日志**」 | 实时看日志（`-Wait -Tail`），只读，关窗口不停后端 |
| `后台启动.bat` | 只起后端，不打开浏览器 |

对应文件：`打开面板.bat`、`看日志.bat`、`后台启动.bat`。

## 「一直在」靠两层保险

| 层 | 机制 | 覆盖 |
|---|---|---|
| 1. 登录自启 | `HKCU\...\Run` → `backend_headless.ps1` | 重启/登录后自动起 |
| 2. 看门狗 | 计划任务 `TickFlowWatchdog`，**每 5 分钟**查 3018，挂了就拉起 | 进程中途崩、被误杀、内存不足退出 |

看门狗日志：`data\logs\watchdog.log`（只在真重启/失败时写，平时安静）。

```powershell
# 看计划任务
schtasks /query /tn TickFlowWatchdog /fo LIST
# 立刻跑一次（测试）
schtasks /run /tn TickFlowWatchdog
# 停用 / 删除
schtasks /change /tn TickFlowWatchdog /disable
schtasks /delete /tn TickFlowWatchdog /f
```

实测（本机）：手动杀掉后端 → 看门狗 48 秒把 3018 拉回来，日志记 `DOWN -> 拉起后端` / `OK 已恢复 pid=...`。
注意计划任务是 `Interactive only`（只在你登录时跑），这是刻意的：不需要管理员、不存密码。

## 两种启动方式

| 方式 | 命令 | 面板 | 适用 |
|---|---|---|---|
| 前台（开发） | 双击 `启动.bat`（或 `.\dev.ps1`） | http://localhost:3011 （vite 热更新） | 改前端、看日志滚动 |
| 后台（常驻） | 双击 `打开面板.bat` / `后台启动.bat` | http://127.0.0.1:3018 （后端自带 `frontend\dist`） | 每天自动跑、不占窗口 |

两者都起后端 3018，**不要同时开**：`dev.ps1` 会先杀掉占用 3018 的进程再自己起，表现是后台那份“莫名消失”。

## 开机自启（已装）

```powershell
# 安装（写入 HKCU\...\Run，不需要管理员、不动系统服务/计划任务）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1

# 查看状态（是否已装 + 3018 是否在监听）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Status

# 卸载
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Uninstall
```

装好后的效果：登录 Windows → 隐藏启动后端（无窗口）→ 打开 http://127.0.0.1:3018 就是面板。
日志：`data\logs\backend-headless.log`、`data\logs\backend-headless.err.log`。

## 每天自动跑什么（后端进程内的 APScheduler）

| 时间（工作日） | 任务 | 干什么 |
|---|---|---|
| 09:10 | `pre_market_instruments` | 拉最新标的列表 |
| 15:30 | `daily_pipeline` | 日 K → 除权因子 → enriched → 指数 → 视图 → **E1 推荐记账（`e1_daily`）** → 到期结算 |
| 晚间（配置时间） | 复盘 job | 结算 + 复盘汇总 |

确认下一次什么时候跑：`curl http://127.0.0.1:3018/api/data/status` 里看 `next_pipeline_run`。

**15:30 机器关机/没登录怎么办**：下次启动会做 boot 检查，本地日 K 落后就自动补跑盘后管道（日志里是 `boot pipeline skip: local ... >= expected ...` 或真正的补跑记录）。补的是日 K + E1 记账，不会造历史账本行。

## 停 / 起 / 查

```powershell
# 查是否在跑
(Get-NetTCPConnection -State Listen -LocalPort 3018 -ErrorAction SilentlyContinue) -ne $null

# 停
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'uvicorn app.main:app' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# 起（后台）
powershell -NoProfile -WindowStyle Hidden -File scripts\backend_headless.ps1
```

## 盘中提醒仍然手动

后台常驻只保证「盘后自动记账」。开盘那一下的「002888 能不能买」要自己跑：

```powershell
backend\.venv\Scripts\python.exe tools\e1_watch.py
```
