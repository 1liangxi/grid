# 落地改造清单：把 bot 从旧配置改造成"定稿区间策略"

> 目标配置见 `docs/BTC_RANGE_GRID_STRATEGY.md` §4。
> 原则：**只做清单内改动；改完先 dry-run 回放对齐回测，再小资金实盘**。

## 1. 新增/修改的配置项（settings.env）

> ⚠️ **切换 GRID_MODE=range_weekly 时必须同时改**：GRID_LEVELS=10、
> GRID_LEVERAGE=5、GRID_NOTIONAL=余额×5×利用率（settings.env 内已有注释提醒）。
> ⚠️ **切换时必须 FRESH_START=1**：否则旧 state.json 里的会话窗口（仍有效）会让
> bot 恢复成旧配置的 18 层网格，而不是新的周级网格。

| 配置 | 现值 | 改为 | 说明 |
|---|---|---|---|
| GRID_MODE | percent | `range_weekly`（新增） | 周级区间策略模式 |
| GRID_LEVELS | 18 | **10** | 定稿层数 |
| GRID_RANGE_PCT | 0.01 | 不再直接使用 | 宽度改由 rng72 计算 |
| RANGE_WIDTH_MIN / MAX | - | 0.02 / 0.06 | 宽度夹取范围 |
| DETECTOR_RNG72_LO / HI | - | 0.03 / 0.06 | D4 检测器波动率带 |
| DETECTOR_ER24_THR | - | 0.30 | D4 检测器 ER 门槛 |
| STOP_COOLDOWN_WEEKS | - | 1 | 止损后冷却周数 |
| STOP_DIST_RECOVER | - | 0.05 | 距止损位恢复距离 |
| WEEKLY_EVAL_DAY / HOUR | - | 0 / 0 | 每周一 00:00 CN 评估 |
| GRID_LEVERAGE | 3 | **5** | 定稿杠杆 |
| GRID_NOTIONAL | 300 | 由看板生成 | = 余额 × 5 × 利用率(0.5~0.6) |
| SESSION_DAYS | 5,6 | 0（周一）或由新模式接管 | 周级边界 |
| GRID_SKIP_BAND | 0.25 | 保持 | 铺单跳过带 |

## 2. 文件级改动

> 状态：✅ 已完成（2026-08-13，78 个测试全绿）；⬜ 待部署时验证。

### config.py
- `Config` 增加字段：`range_width_min/max`、`detector_rng72_lo/hi`、`detector_er24_thr`、
  `stop_cooldown_weeks`、`stop_dist_recover`、`weekly_eval_day/hour`。
- `validate()` 增加新模式校验（10 层、宽度/检测器参数范围）。
- 加载逻辑支持新模式分支。
> ✅ 已实现（`range_weekly` 字段 + 校验；检测器阈值改为
> `DETECTOR_PW_ER_THR=0.45`；GRID_MODE=percent 不受影响）

### grid.py
- 新增 `build_range_weekly_grid(anchor, width_pct, grid_levels=10, tick)`：
  以 anchor 为中心、总宽度 = clip(rng72,2%,6%) 的等距 10 层网格
  （等价于回测的 linspace(center±width/2, 10)）。
- `seed_orders` 保持现有 buy/sell 铺单逻辑（与回测一致：买下方、卖上方）。
- `lockdown_filter` 不动（装死 6 层已实现，锁定层数走 GRID_LOCK_LEVELS=6）。
> ✅ 已实现 `build_range_weekly_grid`

### risk.py
- 新增 `compute_d4_signal(klines_1h) -> dict{rng72, er24, deploy}`：
  - rng72 = (max(high,72) - min(low,72)) / close
  - er24 = |close[-1]-close[-25]| / sum(|diff|,24)
  - deploy = rng72∈[0.03,0.06] 且 er24<0.30
  - **因果**：用周一 00:00 之前最后一根完整 1h bar。
- 新增 `in_stop_cooldown(state, now) -> bool`：止损后跳 1 周。
- 新增 `distance_recovered(price, stop_week_close, 0.05) -> bool`。
- `check_stop` 保持（= 灾难止损带外 6%）。
> ✅ 已实现 `compute_d4_signal`（rng72 带 + **上周 7 日 ER<0.45**，采样无关）/
> `in_stop_cooldown` / `distance_recovered`
> ⚠️ 集成模拟发现并修复：`_prior_week_er` 原把"上周"算成"上上周"（差一周），
> 已改为"上一个完整周（周一~周日）"。新增 6 个端到端模拟测试覆盖
> 正常周/空仓/止损/冷却/距离恢复/重启/数据异常（85 测试全绿）。

### bot.py（核心流程）
- **会话边界**：新模式按"周一 00:00 → 下周一 00:00"切周；`next_session_boundaries`
  支持周一模式（或新增 `weekly_boundaries`）。
- **周一评估**：在边界触发时调用 `compute_d4_signal`，结合冷却/距离规则，
  输出本周状态：`deploy` / `skip_detector` / `skip_cooldown` / `skip_distance`。
- **deploy()**：按新模式建 10 层网格（宽度=clip(rng72,2%,6%)），锚点=周一价；
  原有 margin 计算、重试、丢单确认逻辑复用。
- **tick_active()**：保持装死冻结 + 灾难止损；**移除/禁用周内重锚**。
- **flatten_session()**：对齐到周一 00:00 结算；止损时记录
  `stop_week_close` 供距离恢复判断。
- **状态持久化**：state.json 增加 `weekly{week_start, rng72, er24, deploy_decision,
  cooldown_until, stop_week_close}`。
> ✅ 已实现：周边界、`_weekly_decision`（冷却→距离→D4）、deploy 分支
> （10 层/宽度=clip(rng72,2%,6%)）、止损记录冷却与止损收盘、flatten 保留周状态、
> skipped 周自动推进到下一周

### sodex_client.py
- 确认 `get_klines` 支持 `1h`（及 `limit>=100`）；不支持则改用币安 fapi 拉 1h
  （需在部署机验证连通性），检测器数据源在配置里指定。
> ⬜ 代码层已支持 1h（`fetch_closed_klines("1h")`）；实盘验证 Sodex 是否真的
> 返回 1h K线（不返回则 bot 自动保守空仓 skip_detector）

### dashboard.py
- 新增"本周决策"卡片：rng72 / ER24 / 部署/空仓/冷却状态、下周评估倒计时、
  止损周收盘价与距离、名义与保证金建议（5x、利用率 50–60%）。
> ✅ 决策/rng72/ER24/冷却/止损收盘已展示；"名义与保证金建议"待配置生成器落地

## 3. 看板配置生成器（analysis/config_preview.py 等）
- 输入：余额、杠杆（默认 5x）、利用率（默认 50–60%）。
- 输出：名义 = 余额×5×利用率、每层名义 = 名义/10、单层保证金 = 每层名义/5、
  D4 信号预览、一键写入 settings.env。
> ⬜ 待做（下一步）

## 4. 测试与验证（按顺序）
1. `pytest` 现有测试全绿（不破坏旧逻辑）。
2. dry-run 模式跑一个完整周：验证周一评估、10 层挂单、周内装死/止损、
   周一结算，事件与回测语义一致。
3. 离线回放对齐：把历史某周数据喂给 bot 的部署逻辑，与
   `output/backtest_weekly_returns.csv` 中该周行为对比（层数、锚点、止损线）。
4. 看板/告警验证：冷却周、距离未恢复周、空仓周的事件与文案。
5. 小资金实盘 2–4 周：对照回测预期（部署周 +0.3~0.6% 名义量级），确认无
   幽灵挂单、无重复部署。
> 状态：单元测试 ✅（78 通过）；离线回放对齐 ⬜；实盘 1h K线验证 ⬜；
> 小资金实盘 ⬜（需切换 GRID_MODE=range_weekly 且用户确认）

## 附：本次实现同时修正的回测问题

发现并修正了"距离恢复"规则的前视偏差（原用当周收盘价判断，改为严格因果地用
上周收盘价）。修正后最终配置数字：**样本内 +45.49%（DD 16.6%），冻结盲测
2023–2026 +42.65%，0 费率盲测 +46.55%**。所有回测脚本已同步为因果版。

## 5. 明确不动的部分
- 签名/加密（crypto.py）、交易所适配（sodex_client 其余部分）。
- 看门狗（watchdog.py）、告警（notify.py）、事件（events.jsonl）。
- 回测/研究脚本（scripts/）与 market.db。
- 装死/灾难/重试/丢单确认这些已验证的风控机制本身。

## 6. 风险与回滚
- 改造期间旧配置 bot 继续跑，新逻辑在 dry-run 分支里并行验证。
- settings.env 新增 `GRID_MODE=range_weekly` 才启用新逻辑；回滚 = 切回旧值。
- 迁移前备份 state.json / settings.env；部署到服务器前先本地 dry-run 一周。
