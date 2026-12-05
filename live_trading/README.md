# Live Trading Controller

当前已写好的实盘代码：

## 已实现

- `config.py`：读取根目录 `live_config.json`，并复用 `weekend_grid_bot` 的 SODEX 配置。
- `data_guard.py`：拉取 Binance 1m/1h/1d K线、funding、Deribit DVOL，并检查数据新鲜度。
- `signals.py`：
  - BTC 周级 B0 信号
  - ETH 3 天 cross/pos10 信号
  - 趋势腿 D20/D5 + 200MA 信号
- `sol_model.py`：训练/缓存 SOL C7 + DVOL_NO_SC 模型，并预测当前 session。
- `execution.py`：SODEX 连接、symbol 解析、查询仓位/挂单、撤单、平仓、基础铺网格。
- `controller.py` / `run_live.py`：运行一次信号快照、持续循环、清理账户。
- `watchdog.py` / `run_watchdog.py`：进程外保护。交易进程消失时撤单平仓（只减仓）并锁死新开仓；
  交易进程仍存活但心跳超时只告警。必须作为独立进程运行，详见 `docs/EXECUTION_SAFETY.md`。
- `deployment.py`：记录本次运行实际使用的 git commit 与配置摘要（只记录 sha256，不记录配置内容）。
- `config_validation.py`：启动前校验配置；任何一项不合格就以 exit code 2 拒绝启动（在连接交易所之前）。
- `venue_rules.py`：把交易所返回的最小下单规则换算成"这套配置在**当前杠杆**下需要多少本金"。

## 运行方式

```powershell
python -m live_trading.run_live --dry-run --run-once
python -m live_trading.run_live --dry-run --loop
python -m live_trading.run_live --flatten --live
python -m live_trading.run_live --symbols   # 只读：最小下单规则 + 所需本金，不设杠杆不下单

python -m live_trading.run_watchdog --status               # 只读判定，不连接交易所
python -m live_trading.run_watchdog --live --loop          # 进程外保护，需 live_confirm
python -m live_trading.run_watchdog --live --clear-latch   # 人工核对交易所后解除锁
```

`--dry-run` 只读，不设置杠杆、不真实下单。`--symbols` 退出码：0 = 本金足够，3 = 本金不足（不要用提高
杠杆解决），2 = 读取失败（读取失败绝不当作通过）。watchdog 必须与 `run_live` **分开**运行：它要处理的
场景正是 `run_live` 已经消失。两者使用不同的单实例锁（`live_trading` / `dry_run` 与 `watchdog`），
所以两个进程可以同时存在。停止、恢复与 systemd/Task Scheduler 托管的完整说明写在
`docs/EXECUTION_SAFETY.md`；unit 模板在 `deploy/systemd/`。

## 当前实盘控制

- 完整 FCFS 单资金池：网格优先，趋势腿遇到网格信号让路；
- 网格 session 到期平仓，ETH/SOL 只在最早检查时间后检查动态早停；
- 趋势腿 D20 入场、方向对应的 D5 退出、200MA 过滤和原生止损；
- 网格持仓有交易所侧只减仓灾难止损（`wkg-gs-*`）：每 tick 按净仓重新推导触发价与覆盖数量，
  替换前先确认新单站立（make-before-break），确认失败则锁死新开仓并持续告警；该止损只在
  实盘 + 真实执行层启用，回放行为不变；
- 决策失败持久化为 pending 并重试，不复用上一 session 的部署信号；
- live/dry-run 状态隔离，真实进程单实例锁；
- `--flatten` 必须同时显式指定 `--live` 并通过 `live_confirm`；
- 历史 replay 使用相同 `LiveEngine`，逐分钟计算成交、费用、资金费和权益。

## 上线前必须完成

- 清理旧 BTC 仓位和旧挂单。
- 确认 `live_config.json` 中的资金、杠杆、单腿名义。
- 先跑 `--dry-run --loop`，确认数据状态和信号稳定。
- 再关闭 `--dry-run`，以真实小资金接入。
