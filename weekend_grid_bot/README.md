# Weekend Grid Bot — SODEX BTC-USD

> **⚠️ 休眠（DORMANT）— 可运行，但没有东西在调度它。**
>
> 这个独立周末机器人是本项目的**起源代码库**，代码仍然完好、入口仍可运行
> （`python -m weekend_grid_bot.bot`），但**当前没有任何调度器、CI 任务或常驻进程会启动它**，
> 它也不属于当前运行的系统（当前系统是 `live_trading/` 的网格+趋势整合引擎）。
>
> **但请不要因为"它没在跑"就删除它。** 这个包里有两类模块，角色完全不同：
>
> | 角色 | 模块 | 处理方式 |
> |---|---|---|
> | **承重共享组件** | `config`、`grid`、`sodex_client`、`process_lock` | **不可删除** —— `live_trading/` 直接导入它们（交易所客户端、网格构建与量化、配置加载、进程锁） |
> | 机器人自身运行时 | `bot`、`run`、`dashboard`、`ledger`、`state`、`risk`、`notify`、`event_store`、`crypto`、`test_dry_run` | 当前未被调度；`bot` 仍被 `scripts/watchdog.py` 与测试引用 |
>
> 分类见 [`docs/document_status.json`](../docs/document_status.json)（`DORMANT`）。
> 项目演化背景见 [`AGENTS.md`](../AGENTS.md) 开头。

周末网格机器人：会话时点、网格参数、方向、杠杆和运行模式均由受控 `settings.env` 决定；正常周末会话可配置为周六开始、周一结束。
仓库根目录 `WEEKEND_GRID_REPORT.md` 记录历史 30 周末回测配置与结果，**不代表当前 `settings.env` 的运行参数**。判断当前 bot 配置时以受控 `settings.env` 为准。

## 特性

- **经典网格**：开盘价下方铺买单，买成交 → 上邻挂卖（reduceOnly），卖成交 → 下邻挂买
- **风险规则**：周涨幅跳过阈值由 `SKIP_WEEKLY_GAIN_PCT` 控制；15m 收盘越过按 `STOP_BUFFER` 配置的网格外侧边界时触发紧急平仓
- **对账**：每 tick 拉交易所挂单与本地状态对比，推断成交、撤错位/叠单、补漏档（重启只补漏不重铺）
- **本地看板**：`http://127.0.0.1:8088`，KPI + 挂单档位阶梯（classic-grid 风格）
- **运维**：状态原子落盘、PID 锁、心跳、维护模式（API 断连自动重试）、企业微信通知
- **会话可配置**：运行星期/开始/结束时间全由非敏感策略设置控制，工作日测试与周末运行共用一套代码

## 快速开始

```powershell
cd weekend_grid_bot
Copy-Item .env.example .env
# 编辑 .env：填写 SODEX_PRIVATE_KEY / SODEX_ACCOUNT_ID / SODEX_USER_ADDRESS 等本机连接值
# 非敏感策略/会话/运行设置请编辑 settings.env（可参考 settings.env.example）

# 阶段 0：只读连通性检查（不产生任何订单）
python test_dry_run.py

# 启动机器人（两种方式任选其一）
python run.py                    # 在 weekend_grid_bot 目录内直接跑
python -m weekend_grid_bot.bot   # 或在仓库根目录下跑

# 单元测试 + 30 周末回放（无需密钥）
python tests\test_crypto.py
python tests\test_grid.py
python tests\test_replay.py
```

正常启动的配置边界是：`.env` / 进程环境提供密钥、账户、地址、代理等本机连接值；受控 `settings.env` 提供非敏感策略、会话与运行设置。若两边出现同名策略键，`settings.env` 会覆盖 `.env` / 已有环境变量。不要把密钥或 webhook 凭据写进 `settings.env`。

## 工作日 100U 真实资金测试（阶段 1）

目的：暴露实盘执行问题（API、成交、对账、滑点），不追求收益。

在 `settings.env`（或本地看板对应配置）中设置：

```env
GRID_NOTIONAL=300         # 示例：100U × 3x
SESSION_DAYS=0,1,2,3,4   # 周一~周五（周末模式通常改回 5,6）
SESSION_SPAN_DAYS=1       # 工作日测试：每天一个独立会话（周末常见为 2）
DRY_RUN=0
LIVE_CONFIRM=YES          # 确认后才允许实盘
```

这只是工作日执行测试示例，不是仓库当前运行参数；启动前仍应检查受控 `settings.env` 的完整当前值。工作日测试重点是验证执行可靠性，而不是收益表现。

### 不用等到 00:00——立即启动

```powershell
# 启动即部署，跑 2 小时后自动平仓
python run.py --start-now --duration-hours 2

# 随时手动收摊（撤单+平仓后退出）
python run.py --flatten-now

# 忽略旧状态、按当前实时价重新锚定（每次测试都想要新价格时用）
python run.py --start-now --duration-hours 2 --fresh

# 优雅退出（Ctrl+C）时先撤单+平仓再退出，避免持仓裸奔
python run.py --flatten-on-exit
```

`--start-now` 等价于 `settings.env` 里的 `START_NOW=1`；`--duration-hours` 等价于 `SESSION_DURATION_HOURS`。
`--fresh` 等价于 `FRESH_START=1`：清除上次状态并以 ticker 实时中间价重新锚定；不带 `--fresh` 时会恢复上次会话（锚点沿用旧值，避免重启冲掉挂单）。
立即模式结束后的会话会回到定时模式（按 `SESSION_DAYS`/`SESSION_END_HOUR` 继续）。
测试时如需临时调整周涨幅跳过阈值，应修改受控 `settings.env` 中的 `SKIP_WEEKLY_GAIN_PCT`，并在测试结束后恢复预期配置。

## 运行模式说明

| 模式 | `settings.env` 配置 | 行为 |
| --- | --- | --- |
| 模拟 | `DRY_RUN=1` | 只读 + 打印下单意图，不产生真实订单 |
| 实盘 | `DRY_RUN=0` + `LIVE_CONFIRM=YES` | 真实下单/平仓 |

## 配置边界（`.env` + `settings.env`）

连接与本机值见 [.env.example](.env.example)；非敏感策略/会话/运行设置见 [settings.env.example](settings.env.example)。正常启动时 `settings.env` 是策略设置的权威来源，并覆盖 `.env` / 进程环境中的同名策略键。`settings.env.example` 只是安全模板，不是当前运行值的副本。

关键项：

- `.env`：`SODEX_PRIVATE_KEY`、`SODEX_ACCOUNT_ID`、`SODEX_USER_ADDRESS`、`SODEX_PROXY_URL`、`WECHAT_WEBHOOK` 等本机连接/敏感值
- `settings.env`：`GRID_NOTIONAL`、`GRID_LEVERAGE`、`GRID_MODE`、`SESSION_*`、`DRY_RUN`、`LIVE_CONFIRM` 等非敏感策略/运行设置
- `GRID_NOTIONAL`：网格总名义；实际当前值以 `settings.env` 为准
- `SESSION_DAYS`：0=周一 … 6=周日；实际运行日以 `settings.env` 为准
- `SESSION_START_HOUR` / `SESSION_END_HOUR`：部署/平仓时点
- `STOP_BUFFER`：网格外侧止损缓冲比例；实际当前值以 `settings.env` 为准
- `SKIP_WEEKLY_GAIN_PCT`：上周涨幅跳过阈值；实际当前值以 `settings.env` 为准
- `DASHBOARD_PORT`：本地看板端口

## 目录

```
config.py        配置加载
crypto.py        EIP-712 签名（移植自 <PRIVATE_PROJECT>，零依赖）
sodex_client.py  SODEX REST 客户端（签名/查询/下单/撤单8变体）
grid.py          网格构建/铺单/补单/对账
risk.py          跳过规则/止损/紧急平仓
state.py         状态原子持久化
notify.py        企业微信通知
dashboard.py     本地 Web 看板
bot.py           主循环（会话状态机）
test_dry_run.py  阶段 0 只读检查
tests/           单元测试 + 30 周末回放
```

## 安全须知

- `.env` 含真实私钥等本机敏感值，**永不提交**；`.env` 与 `data/` 已在 `.gitignore` 保护
- `settings.env` 只允许非敏感策略/运行设置；不要把私钥、token、密码或 webhook 凭据写入其中
- 实盘前请确认受控 `settings.env` 当前值、实际费率档位与维持保证金规则
- 本软件按现状提供，不构成投资建议
