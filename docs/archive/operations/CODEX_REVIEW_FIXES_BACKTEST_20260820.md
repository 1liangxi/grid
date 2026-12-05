# 项目审查、实盘修复与回测复核记录

日期：2026-08-20

工作区：`<LOCAL_PROJECT>`

执行状态：仅完成本地审查、代码修改、测试和历史回放；**未部署服务器、未重启实盘、未操作真实账户、未提交 Git**。

---

## 1. 本次工作的目标

本次工作起因是对项目进行理性、客观的完整评价，随后按用户要求：

1. 检查研究结论、实盘代码和部署文档是否一致；
2. 修复最重要的六类实盘问题；
3. 使用修复后的真实 `LiveEngine` 重新回测；
4. 解释新旧回撤差异；
5. 统计每个策略的收益贡献和止损次数；
6. 严格复刻修改前实盘代码，比较旧实盘与修正版；
7. 排查 Codex Desktop 在运行前台 pytest 命令时进入错误页的问题。

本次没有重新扫描策略参数，也没有为了提高历史收益修改阈值。

---

## 2. 项目初始评价

### 2.1 总体判断

- 作为个人量化研究原型：约 `7/10`；
- 作为长期托管真钱的实盘系统：初始约 `3.5/10`；
- 综合约 `5.5/10`。

主要特点是“研究能力强于工程成熟度”：

- 研究覆盖很广，记录了大量失败实验、过拟合风险和滑点幻觉；
- 已考虑状态恢复、结构化日志、告警、dry-run、isolated margin 等实盘问题；
- 但研究脚本、最终文档和实盘控制器之间存在明显漂移；
- 当前 `live_trading` 在修改前没有专属测试；
- 旧 replay 不能证明当前实盘代码和研究回测等价。

### 2.2 初始工程观察

- Python 文件约 370 个，其中大量为一次性研究脚本；
- `scripts/` 中有 300 余个文件；
- `live_trading/` 修改前没有测试文件；
- 根目录缺少统一 `README.md`、`pyproject.toml` 和 CI；
- 依赖只有最低版本，没有锁文件；
- 多份 `FINAL_*` 文档的策略结论相互有差异；
- 生产信号模块直接从回测脚本导入函数；
- 仓库中包含部署 zip、输出报告和外部参考代码。

---

## 3. 初始发现的六类关键问题

## 3.1 趋势退出语义错误

冻结策略定义为：

```text
D20 突破入场
D5 反向突破退出
200MA 过滤
2×ATR 止损
```

修改前的信号层只输出：

```text
今日 D20 突破：long / short
今日没有新突破：hold
```

旧引擎却把 `hold` 直接解释成平仓。因此趋势仓通常在入场后第一个“没有继续创新高/新低”的日线就退出，并没有真正等待 D5。

## 3.2 ETH/SOL 最早检查时间被写成无条件退出

研究代码的原始语义是：

```text
前 8h/12h 不检查
达到最早检查时间以后，才检查 range 扩大或 ER 趋势化
```

旧实盘写成：

```python
elapsed_h >= min_hours or range_trigger or er_trigger
```

结果是达到 8h/12h 后必然退出。

## 3.3 默认低频循环没有正常结束网格 session

BTC 研究口径是一周 session，ETH/SOL 是三天 session。旧默认 `low_freq_tick` 只做对账和风险检查，没有在 session 边界结束当前网格。

后果包括：

- BTC 网格可能跨周长期运行；
- 锚点和宽度不更新；
- 新一周/新三日信号无法正确接管；
- 旧网格可能长期占用资金池。

## 3.4 决策失败后不重试

旧逻辑在数据过期或接口失败时：

1. 跳过当前决策；
2. 仍推进 `last_eval_utc`；
3. 以后不再处理该决策；
4. 可能继续使用上一 session 的 `deploy=true`。

这会同时造成漏开仓和旧信号误开仓。

## 3.5 止损回退会读取入场前价格

SODEX ticker 失败时，旧代码检查过去 1500 根 1m K线的整体最高/最低，可能包含开仓前价格。

入场前价格不能触发当前仓位止损。该问题与项目记录的误平仓事故属于同一类风险。

## 3.6 缺少关键真实资金保护

- `--flatten` 修改前不要求 `--live`；
- 没有实盘单实例锁；
- dry-run 和 live 共用状态路径；
- 市价开仓成功但原生止损失败时只告警，不回滚仓位；
- 第二个实例可能在看板端口冲突前已经连接交易所并产生副作用。

---

## 4. 实际完成的代码修复

## 4.1 趋势入场和退出分离

文件：`live_trading/signals.py`、`live_trading/engine.py`

新增方向对应字段：

```text
exit_long  = close < prior D5 low
exit_short = close > prior D5 high
```

引擎根据当前持仓方向选择退出条件，不再把 `hold` 当成退出。

## 4.2 修复 ETH/SOL 早停

文件：`live_trading/engine.py`、`live_trading/signals.py`、`live_trading/sol_model.py`

修改为：

```text
elapsed < min_hours：不检查
elapsed >= min_hours：检查 session range 和 ER
```

同时补齐 ETH/SOL 信号顶层的 `rng72` 和 `width`，避免引擎拿到 `rng72=0`。

早停改为读取完整 session 的已收盘 1h 数据，而不是只依赖最近 1500 分钟。

## 4.3 增加明确 session 生命周期

文件：`live_trading/engine.py`、`live_trading/state.py`

`GridLeg` 新增：

```text
scheduled_end_at
```

- BTC：计划决策时间 + 7 天；
- ETH/SOL：计划决策时间 + 3 天；
- session 到期后撤单、平仓，再根据新信号决定是否重新部署；
- 该字段持久化到状态文件，重启后仍能恢复。

## 4.4 决策 pending 与重试

文件：`live_trading/engine.py`、`live_trading/state.py`

新增：

```text
pending_decisions
```

`last_eval_utc` 只作为“发现事件”的游标，失败事件保留在 pending 中，直到成功计算才删除。

等待期间：

- 当前 session 网格信号标记为 `decision_pending`；
- 禁止复用上一 session 的 true 信号开新仓；
- pending 会持久化，重启后继续重试。

## 4.5 修复止损回退

文件：`live_trading/engine.py`

Binance 仅作为 SODEX ticker 失败后的兜底，并且：

- 只保留入场后的数据；
- 只检查最新一根已收盘 1m K线；
- 数据超过 300 秒则记录 `risk_data_stale`，不猜测平仓；
- 不再扫描入场前的历史高低点。

## 4.6 实盘操作安全保护

文件：`live_trading/run_live.py`、`live_trading/instance_lock.py`、`live_trading/state.py`

完成：

- 新增跨平台 PID 单实例锁；
- 锁在任何交易所连接/修改前取得；
- `--flatten` 必须同时指定 `--live`；
- `--live` 仍必须通过 `live_confirm`；
- live 状态：`output/live_state.json`；
- dry-run 状态：`output/dry_run_state.json`；
- 原生止损挂单失败时立即尝试紧急平仓；
- 紧急平仓也失败时发出最高优先级人工处理告警。

## 4.7 BTC 灾难止损冷却

文件：`live_trading/engine.py`、`live_trading/state.py`

完整 replay 首次运行后发现，旧 BTC 网格在灾难止损后会使用同一周缓存信号立即重开。

根据冻结配置补齐：

- 冷却一周；
- 距离止损价恢复 5% 后才允许新 session 重新部署；
- 止损状态持久化；
- 灾难止损后立即把当前缓存改为不可部署。

---

## 5. 历史 replay 的改造

## 5.1 修改前的问题

旧 `simulate_local.py`：

- 直接调用研究脚本生成最终事件收益；
- 没有驱动 `LiveEngine`；
- 不能证明实盘代码与回测一致。

旧 `replay_engine.py`：

- 只统计事件数量；
- Mock 不更新权益；
- 不计算手续费、资金费或盈亏；
- 初始化时会先创建真实执行层，再替换成 Mock；
- 可能加载真实微信 webhook。

## 5.2 修改后的结构

文件：`live_trading/replay_engine.py`、`live_trading/mock_execution.py`、`live_trading/historical_data.py`、`live_trading/engine.py`

`LiveEngine` 支持依赖注入：

```text
guard
execution
state_path
persist_state
restore_state
enable_notifications
```

replay 直接注入：

```text
HistoricalDataProvider
MockExecution
```

因此历史回放不会连接真实交易所、不会恢复实盘状态、不会发真实通知。

## 5.3 MockExecution 新增能力

- 限价单和市价单成交；
- reduce-only 数量约束；
- 原生止损单；
- 多空持仓成本和反向平仓；
- 已实现/未实现盈亏；
- maker/taker 手续费；
- 小时资金费；
- 成交额和成交次数；
- 分钟级权益；
- 分钟级最大回撤；
- 每条策略腿的独立贡献归因。

## 5.4 历史数据修复

修改前 `HistoricalDataProvider` 只从普通 1m candles 重采样 1h，缺少 SOL C7 所需的：

```text
quote_volume
taker_buy_volume
taker_buy_quote_volume
```

数据库实际上存在 `binance_futures_klines` 表。修改后：

- 1m 数据只加载执行窗口；
- 1h 特征从 Binance futures klines 表读取；
- D20/D5/MA200 使用 240 天预热；
- SOL replay 与实盘使用相同 taker 字段；
- 历史切片使用时间索引二分定位，避免 O(N²) 扫描。

## 5.5 策略贡献归因

replay 现在记录每条腿：

```text
strategy
coin
kind
side
start/end
equity_before
exit reason
contribution_usd
return_on_initial_pct
```

账户总变化与分腿贡献强制核对。修正版归因误差仅 `0.000035U`。

---

## 6. 测试环境与验证

## 6.1 本地环境

创建了工作区本地 `.venv`，安装：

- `requirements-live.txt`；
- `pytest`；
- 历史 pickle 所需但此前未声明的 `pytz`。

新增：

- `requirements-dev.txt`；
- `requirements-live.txt` 中补充 `pytz`。

## 6.2 新增测试

目录：`live_trading/tests/`

覆盖：

- `hold` 不是 D5 退出；
- 多空方向对应退出；
- min_hours 是最早检查时间；
- 网格 session 到期；
- 决策失败 pending 和恢复重试；
- 止损回退忽略入场前低点；
- 原生止损失败紧急平仓；
- 第二个实例被拒绝；
- BTC 灾难止损后不能同 session 重开。

## 6.3 最终验证

```text
94 passed
21 个 live 模块语法检查通过
git diff --check 通过
--flatten 未带 --live 时退出码 2
```

由于 Codex Desktop 当前任务的前台工具协议问题，最终 pytest 使用后台进程执行：

```text
94 passed in 12.22s
```

---

## 7. 修复版实盘引擎回放

区间：`2026-01-01` 至 `2026-08-16`，共 227 天。

初始资金：400U。

杠杆：3x isolated。

网格名义：1200U。

费用：使用 `live_config.json` 中 maker、taker 和资金费假设。

## 7.1 总体结果

| 指标 | 修复版 LiveEngine |
|---|---:|
| 初始权益 | 400.00U |
| 期末权益 | **479.8429U** |
| 累计收益 | **+19.9607%** |
| 最大回撤 | **-10.3272%** |
| 简单年化换算 | 约 34% |
| 已实现盈亏 | +90.8167U |
| 期末未实现盈亏 | 0U |
| 手续费 | 4.0401U |
| 资金费 | 6.9337U |
| 成交额 | 24,559.1456U |
| 成交次数 | 193 |
| 引擎错误 | 0 |
| 期末持仓 | 无 |

报告：[`output/live_engine_replay_report.json`](../../../output/live_engine_replay_report.json)

## 7.2 各策略贡献

| 策略 | 腿数 | 盈/亏 | 净贡献 | 初始资金收益 | 占总利润 | 真正止损 | 动态早停 |
|---|---:|---:|---:|---:|---:|---:|---:|
| BTC 网格 | 10 | 6 / 4 | **+31.07U** | **+7.77%** | 38.91% | **2** | 0 |
| SOL 网格 | 16 | 11 / 5 | **+27.98U** | **+7.00%** | 35.05% | 0 | **4** |
| BTC 趋势 | 2 | 2 / 0 | **+22.35U** | **+5.59%** | 28.00% | 0 | 0 |
| ETH 趋势 | 2 | 0 / 2 | **-1.00U** | **-0.25%** | -1.26% | 0 | 0 |
| SOL 趋势 | 1 | 0 / 1 | **-0.56U** | **-0.14%** | -0.71% | 0 | 0 |
| ETH 网格 | 0 | — | 0U | 0% | 0% | 0 | 0 |

核对：

```text
31.07 + 27.98 + 22.35 - 1.00 - 0.56
= 79.84U
= 479.84 - 400.00
```

## 7.3 退出和止损

| 策略 | 退出原因 | 次数 |
|---|---|---:|
| BTC 网格 | 灾难止损 | 2 |
| BTC 网格 | session 正常结束 | 8 |
| SOL 网格 | 动态早停 | 4 |
| SOL 网格 | session 正常结束 | 12 |
| BTC 趋势 | D5 退出 | 1 |
| BTC 趋势 | 网格信号强制让路 | 1 |
| ETH 趋势 | 网格信号强制让路 | 2 |
| SOL 趋势 | 网格信号强制让路 | 1 |

BTC 两次灾难止损腿：

- 第一次：`+18.31U`；
- 第二次：`-10.65U`；
- 合计：`+7.66U`。

第一次虽然最终触发止损，但此前累计的网格往返利润大于最终库存损失，所以整条腿仍为正。

SOL 四次动态早停：

```text
-0.20U
+7.81U
+3.26U
-8.89U
合计 +1.98U
```

---

## 8. 旧研究模拟与回撤口径问题

同区间旧 `simulate_local.py` 结果：

| 指标 | 旧研究事件模拟 |
|---|---:|
| 累计收益 | +22.03% |
| 最大回撤 | -2.12% |
| 网格事件 | 39 |
| 趋势事件 | 4 |
| 接受事件 | 42 / 43 |

报告：[`output/local_simulation_report.json`](../../../artifacts/research/archive/local_simulation_report.json)

旧回撤明显偏低，原因包括：

1. 报告写 3x，但组合模拟没有把网格事件收益乘 3；
2. 只在事件结束/强平时更新权益；
3. 持仓过程中的未实现浮亏完全丢失；
4. 旧“单池”实现会保留已有网格并加入新网格，实际允许多个网格重叠；
5. 每个 session 只向组合层提供最终 `ret`，内部路径最大回撤被丢弃；
6. 趋势强制退出使用日线 close 近似；
7. 没有使用实盘执行层的真实下单顺序。

粗略理解：旧 1x 结算回撤 2.12% 即使机械乘 3 也约为 6.4%，剩余差异主要来自分钟盯市、真实库存路径、固定 1200U 名义和事件互斥。

---

## 9. 修改前实盘代码的严格复刻

为了区分“文档意图”和“旧代码真实行为”，在 `replay_engine.py` 增加：

```powershell
--legacy-live
```

该模式只用于回测，不回退当前生产代码。它严格模拟：

- `hold` 即退出趋势；
- ETH/SOL 到 8h/12h 的旧早停布尔逻辑；
- 默认低频循环不按 session 到期；
- BTC 灾难止损后无冷却；
- 旧 SOL 信号缺少顶层 `rng72/width`，宽度回退到 3%；
- 旧缓存信号可立即重新开仓。

## 9.1 严格旧实盘结果

| 指标 | 修改前实盘代码 | 当前修正版 |
|---|---:|---:|
| 期末权益 | 465.3557U | 479.8429U |
| 累计收益 | **+16.3389%** | **+19.9607%** |
| 最大回撤 | **-11.5958%** | **-10.3272%** |
| 手续费 | 15.6495U | 4.0401U |
| 资金费 | 8.9429U | 6.9337U |
| 成交次数 | 616 | 193 |
| 灾难/价格止损 | 7 | 2 |

修正版相对旧实盘：

- 收益增加 `3.6218` 个百分点；
- 期末权益增加 `14.4872U`；
- 最大回撤改善约 `1.27` 个百分点；
- 手续费减少约 `11.61U`；
- 成交次数减少 423 次；
- 真正止损减少 5 次。

紧凑报告：[`output/legacy_live_engine_replay_summary.json`](../../../artifacts/research/archive/legacy_live_engine_replay_summary.json)

包含 38,961 条事件的完整报告保留在本地 `output/legacy_live_engine_replay_report.json`，因体积约 45.2MB 不提交 Git。

## 9.2 旧实盘各策略贡献

| 策略 | 腿数 | 净贡献 | 初始资金收益 | 止损 | 动态早停 |
|---|---:|---:|---:|---:|---:|
| BTC 网格 | 8 | **+72.17U** | +18.04% | **7** | 0 |
| BTC 趋势 | 4 | +8.05U | +2.01% | 0 | 0 |
| SOL 趋势 | 1 | +1.36U | +0.34% | 0 | 0 |
| ETH 趋势 | 1 | -0.92U | -0.23% | 0 | 0 |
| SOL 网格 | **19,467** | **-15.31U** | -3.83% | 0 | **19,467** |
| ETH 网格 | 0 | 0U | 0% | 0 | 0 |

## 9.3 SOL 无限早停/重开根因

修改前 `sol_signal` 没有返回顶层：

```text
rng72
width
```

引擎创建 `GridLeg` 时：

```python
rng72 = signal.get("rng72") or 0.0
```

旧早停条件：

```python
elapsed >= 12h
or realized_range >= rng72 * 1.25
or ER > 0.80
```

代入 `rng72=0`：

```text
realized_range >= 0
```

几乎永远成立。旧缓存同时保持 `deploy=true`，因此形成：

```text
部署
→ 两分钟后 early_stop
→ 同一分钟重开
→ 两分钟后再次 early_stop
→ 循环
```

严格旧代码 replay 因此产生：

- SOL 网格腿：19,467；
- SOL 动态早停：19,467；
- 总事件：38,961；
- 输出日志约 6.7MB。

真实交易所下还可能产生限流、订单拒绝和状态错乱。当前 replay 没有为“撤单/下单请求本身”收费，因此旧实盘 `+16.34%` 仍可能偏乐观。

---

## 10. Codex Desktop 崩溃排查

### 10.1 表现

前台执行 pytest 时，Codex Desktop 显示“ChatGPT 意外停止”。重启后在当前任务继续执行仍复现。

### 10.2 排查结果

不是 Python、pytest、项目代码或系统资源崩溃：

- Windows Application Error / WER 无 `ChatGPT.exe` 崩溃记录；
- `CrashDumps` 无 dump；
- 无资源耗尽事件；
- pytest 临时目录被创建，说明测试确实开始运行；
- Sentry 会话为 `status=ok, errors=1`，属于应用捕获内部错误。

Codex 日志反复出现：

```text
Custom tool call output is missing for call id
stream disconnected
request timed out
falling back to HTTP
```

rollout JSONL 中存在三条 `custom_tool_call`，但没有对应的 `custom_tool_call_output`。重启会重新加载同一损坏任务，因此问题持续。

### 10.3 已验证的绕过方案

将长命令通过 `Start-Process -WindowStyle Hidden` 放到后台：

- 前台工具调用立即返回 PID；
- stdout/stderr 重定向到工作区；
- 使用短命令读取进度；
- pytest 正常完成 `94 passed in 12.22s`；
- 两次完整 replay 均正常完成；
- Codex Desktop 不再崩溃。

结论：问题位于当前任务的前台统一工具等待/输出协议链路，不是计算任务。

彻底恢复建议：

1. 更新 Codex Desktop；
2. 完全退出所有 ChatGPT/Codex 进程后重启；
3. 新建任务，避免加载当前缺失工具输出的 rollout；
4. 不手工修改 `.codex/sessions/*.jsonl`；
5. 若新任务仍出现，排查 VPN、代理和 WebSocket 网络稳定性。

---

## 11. 本次修改/新增文件

### 11.1 生产与回放代码

- `live_trading/engine.py`
- `live_trading/signals.py`
- `live_trading/sol_model.py`
- `live_trading/state.py`
- `live_trading/run_live.py`
- `live_trading/instance_lock.py`（新增）
- `live_trading/historical_data.py`
- `live_trading/mock_execution.py`
- `live_trading/replay_engine.py`

### 11.2 测试与依赖

- `live_trading/tests/__init__.py`（新增）
- `live_trading/tests/test_live_engine.py`（新增）
- `requirements-live.txt`
- `requirements-dev.txt`（新增）
- `.gitignore`

### 11.3 文档

- `live_trading/README.md`
- `docs/PROJECT_HANDOFF_20260819.md`
- `docs/CODEX_REVIEW_FIXES_BACKTEST_20260820.md`（本文）

### 11.4 输出报告

- `output/live_engine_replay_report.json`
- `output/local_simulation_report.json`
- `output/legacy_live_engine_replay_summary.json`（新增，提交 Git）
- `output/legacy_live_engine_replay_report.json`（本地完整报告，约 45.2MB，不提交）

后台执行产生的 `*-bg-stdout.log` / `*-bg-stderr.log` 仅为临时诊断日志，不建议提交。

---

## 12. 复现命令

## 12.1 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## 12.2 运行测试

```powershell
.\.venv\Scripts\python.exe -m pytest live_trading\tests weekend_grid_bot\tests -q -p no:cacheprovider --basetemp .pytest-tmp-final
```

## 12.3 修复版 LiveEngine replay

```powershell
.\.venv\Scripts\python.exe -m live_trading.replay_engine --start 2026-01-01 --end 2026-08-16
```

## 12.4 修改前实盘代码 replay

```powershell
.\.venv\Scripts\python.exe -m live_trading.replay_engine --legacy-live --start 2026-01-01 --end 2026-08-16
```

## 12.5 旧研究事件模拟

```powershell
.\.venv\Scripts\python.exe live_trading\simulate_local.py --start 2026-01-01 --end 2026-08-16
```

## 12.6 清仓命令的新保护

```powershell
python -m live_trading.run_live --flatten --live
```

缺少 `--live` 时会拒绝执行；配置中的 `live_confirm` 仍必须开启。

---

## 13. 结果应如何理解

### 13.1 当前最可信数字

在现有数据和模拟假设下，当前最可信的是修复版 `LiveEngine`：

```text
收益 +19.96%
最大回撤 -10.33%
```

它比旧研究事件模拟更接近真实执行，因为：

- 真正使用 3x 名义；
- 真正运行实盘引擎；
- 严格单腿互斥；
- 分钟盯市；
- 包含手续费和资金费；
- 使用实盘相同的 taker 特征；
- 使用真实 session 和退出顺序。

### 13.2 仍未模拟的风险

- 真实 bid/ask 点差；
- 市价滑点；
- 限价单排队和部分成交；
- 同一分钟 OHLC 路径歧义；
- API 延迟、超时、503/525；
- 限流和订单拒绝；
- SODEX mark price 与 Binance 偏离；
- 强平和维护保证金动态档位；
- 极端跳空；
- 真实资金费变化。

因此 `+19.96%` 不是未来收益保证。实盘风险预算不应只使用历史 `-10.33%`，建议至少准备 `15%–20%` 压力回撤，并继续小资金验证。

---

## 14. 尚未完成和建议下一步

1. 当前改动尚未提交 Git；
2. 当前改动尚未部署服务器；
3. 部署前应人工 review 本文列出的所有差异；
4. 部署前应先运行 dry-run 和短窗口 replay；
5. 服务器重启前必须确认实际持仓和挂单，并征得用户同意；
6. 建议增加配置 schema 和信号 schema，禁止 `rng72<=0` 进入早停逻辑；
7. 建议生产代码不再从 `scripts/backtest_*.py` 直接导入；
8. 建议统一唯一“当前策略规范”，其余 final 文档标为历史；
9. 建议增加真实滑点、订单拒绝、限流和 mark price 压力测试；
10. 建议将后台日志从提交范围排除或清理；
11. 建议先观察 BTC 网格、SOL 网格和 BTC 趋势，ETH/SOL 趋势继续作为低权重或 shadow 信号；
12. 在扩大资金前，至少积累 4–8 周实盘事件并做逐腿归因核对。

---

## 15. 最终结论

本次工作的核心不是重新优化参数，而是完成三件事：

1. 把冻结研究策略正确翻译成实盘行为；
2. 把真钱系统的故障路径改为保守、可恢复；
3. 用同一个 `LiveEngine` 建立实盘与历史回放的等价验证链。

严格旧实盘代码虽然回放仍有 `+16.34%`，但包含 19,467 次 SOL 早停/重开，真实环境不可稳定执行。修复版减少了无效成交和止损，收益提高到 `+19.96%`，回撤改善到 `-10.33%`，并且各策略贡献与账户权益可以逐分核对。
