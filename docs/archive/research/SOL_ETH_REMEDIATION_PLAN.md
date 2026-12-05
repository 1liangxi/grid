# SOL / ETH 识别缺口修复计划

## 目标

不再通过继续堆特征来追 oracle，而是按固定顺序验证能改善 SOL/ETH
precision、覆盖和假区间成本的方案。每个实验必须有明确 go/no-go 标准。

## 现状

统一 oracle-gap 审计结果：

| 币种 | 实际收益 | Oracle | 精度 | 覆盖 | 假区间收益 |
|---|---:|---:|---:|---:|---:|
| SOL | +12.14% | +539.77% | 45% | 22% | -23.15% |
| ETH | +3.19% | +177.91% | 39% | 15% | -11.39% |

关键判断：

1. 漏掉收益分散，不是少数暴利样本。
2. SOL/ETH 实际精度低于盈亏平衡，且假区间成本为负。
3. 应优先提升 precision 和降低假区间损失，而不是先追求覆盖率。

## 固定方案与测试顺序

### 实验 1：profit / 预期收益排序替代 calm 标签

假设：

- 预测 `calm` 与网格实际盈利目标不完全一致。
- 直接预测 `ret > 0` 或做收益排序，能选出更高 precision 的 session。

测试内容：

- 在已有 3 天 session 数据上，对 SOL/ETH 比较：
  - calm 标签模型
  - profit 标签模型
  - top-N 收益排序部署
- 指标：blind 收益、precision、部署数、假区间收益。

通过标准：

- SOL precision 明显向 55%+ 靠近；
- ETH precision 明显向 45%+ 靠近；
- 或假区间收益显著改善。

### 实验 2：SOL/ETH 早停与杀死开关

假设：

- 很多假区间亏损发生在 session 后半段，早停可以降低错误成本。

测试内容：

- 在现有 3 天 session 框架上，进入后每 1h/4h 检查趋势和波动破坏。
- 触发条件后提前结束 session，不再持有满 3 天。
- 比较原 session 收益和早停后收益。

通过标准：

- SOL 假区间收益从约 -23% 显著收窄；
- ETH 假区间收益从约 -11% 显著收窄；
- 不把大量真区间也误杀。

### 实验 3：ETH 动态 1h/4h 进入 + 重锚

假设：

- 固定 3 天进入过粗；ETH 1h 决策精度约 47%，超过 ETH 盈亏平衡。
- 动态进入 + 早退 + 重锚执行可以同时改善 precision 和错误成本。

测试内容：

- 构建 ETH 1h/4h 决策点特征；
- 只在多个条件同时确认时进入；
- 进入后使用重锚 2% 或等价动态执行；
- 和固定 3 天 cross+stable、状态跟随 + 重锚做对照。

通过标准：

- ETH blind 收益和 precision 优于当前候选；
- 假区间收益显著改善；
- 重锚成本可控。

### 实验 4：三币相对排序 / top-N 部署

假设：

- 三个币独立做/不做会保留低质量 SOL/ETH 信号；
- 相对排序能只部署当前最优标的。

测试内容：

- 每个 session 给 BTC/ETH/SOL 打预期收益分；
- 只部署最高分 1~2 个币，或分差足够大时部署；
- 比较组合收益和单币独立部署。

通过标准：

- 组合盲测收益不低于 BTC 单币；
- SOL/ETH 的垃圾部署显著减少。

### 实验 5：OI / 多空 / funding 极端否决过滤

假设：

- 外部数据更适合做否决条件，而不是继续当 ML 特征。

测试内容：

- 多空比极端、OI 与价格背离、funding 极端时阻止进入；
- 只看对 precision 和假区间损失的影响。

通过标准：

- 在不过度减少部署的前提下，precision 提升或假区间损失下降。

### 实验 6：按 precision/coverage 阈值做最终 go/no-go

最终规则：

- SOL 新方案盲测 precision 必须 >= 55%，覆盖不能过低；
- ETH 新方案盲测 precision 必须 >= 45%，覆盖不能过低；
- 达不到则降权或暂停，不再继续加特征。

## 执行记录

### 实验 1 结果（profit / 预期收益排序）

脚本：`scripts/backtest_profit_ranking_sol_eth.py`

SOL：

- calm label：+12.14%，win 67%，calm_prec 47%，false_ret -24.90%
- profit label：-33.25%，win 55%，calm_prec 36%，false_ret -61.75%
- top 20%/30%/40% by profit：-25.31% / -24.23% / -30.27%

ETH：

- calm label：-23.80%，win 56%，calm_prec 31%，false_ret -30.69%
- profit label：-49.97%，win 57%，calm_prec 32%，false_ret -65.52%
- top 20%/30%/40% by profit：-20.26% / -7.81% / -21.56%

结论：

- 直接改 profit 标签在 SOL 上明显更差，不能替换 calm。
- ETH top 30% by profit 比 calm label 少亏，但仍为负收益，不能作为正式方案。
- 实验 1 未通过；下一个测试早停 / 杀死开关。

### 实验 2 结果（早停 / 杀死开关）

脚本：`scripts/backtest_early_stop_sol_eth.py`

在保持当前进入模型不变的前提下，对已部署 session 每 1h 检查：

- 累计振幅超过 `rng72 * 1.5` 或 `2.0`
- 实现 ER 超过 `0.80`
- 最早检查时间为进入后 12h 或 24h

SOL：

- baseline：+12.14%，false_ret -24.90%
- 12h / rng1.5 / ER0.80：+21.82%，false_ret -14.74%

ETH：

- baseline：+3.19%，false_ret -11.39%
- 12h / rng1.5 / ER0.80：+10.30%，false_ret -3.71%

结论：

- 早停有效，SOL/ETH 收益均提升，假区间损失明显收窄。
- 最强且最简单的配置是 `12h + rng72*1.5 + ER>0.80`。
- 通过实验 2 的初步标准；下一步测试 ETH 动态进入 + 重锚。

### 实验 3 结果（ETH 动态 1h/4h 进入 + 重锚）

脚本：`scripts/backtest_lstm_dynamic.py`

参数：4h 决策点、最短持仓 24h、pct=0.60、重锚 2%。

- ETH LSTM dynamic：+13.39%，811 段
- 对照：固定 3 天状态跟随 + 重锚 2%：+15.99%

结论：

- 动态 LSTM 没有超过固定 3 天状态跟随 + 重锚。
- 实验 3 未通过。

### 实验 4 结果（三币相对排序 / top-N 部署）

脚本：`scripts/backtest_relative_ranking_topn.py`

- all3 equal：-48.54%
- top1：-12.40%
- top2：-31.95%

结论：

- 基于 profit 概率的三币相对排序没有解决问题。
- 实验 4 未通过。

### 实验 5 结果（OI / 多空 / funding 极端否决）

脚本：`scripts/backtest_external_veto.py`

SOL：

- baseline：+12.14%，false_ret -24.90%
- combined veto：+15.75%，false_ret -3.08%

ETH：

- baseline：+3.19%，false_ret -11.39%
- combined veto：-5.03%，false_ret -14.02%

结论：

- SOL 的外部否决有效，但部署数大幅减少。
- ETH 的外部否决整体变差。
- 实验 5 对 SOL 部分通过，对 ETH 未通过。

### 实验 6 结果（最终 precision/coverage go/no-go）

脚本：`scripts/backtest_final_gonogo.py`

| 候选 | 收益 | 部署数 | precision | coverage |
|---|---:|---:|---:|---:|
| SOL ML baseline | +12.14% | 78 | 47% | 22% |
| SOL ML + external veto | +15.75% | 37 | 49% | 11% |
| ETH cross+stable overlay | +3.19% | 57 | 39% | 15% |
| ETH state-follow | -8.74% | 41 | 27% | 7% |

最终结论：

- SOL 没有达到 precision >= 55% 的门槛，建议降权或暂停独立部署。
- ETH 没有达到 precision >= 45% 的门槛；状态跟随 + 重锚 2% 的 +15.99%
  属于执行层候选，但识别精度仍低，不适合作为核心区间策略。
- 已通过的改进是早停：SOL/ETH 都能明显降低假区间损失，可作为风险控制保留。

## 补充：当前特征的可识别性上限

脚本：`scripts/backtest_identifiability_auc.py`

样本外 AUC（2023–2026，price+funding 特征）：

| 币种 | calm AUC | profit AUC |
|---|---:|---:|
| BTC | 0.528 | 0.486 |
| ETH | 0.448 | 0.506 |
| SOL | 0.569 | 0.514 |

含义：

- 当前 3 天 session 起始特征对“未来是否 calm”几乎没有稳定样本外信号；
- ETH calm AUC 甚至低于 0.5；
- profit AUC 全部接近 0.5。
- 因此“拿到的太少”主要不是阈值太保守，而是当前特征集本身信息量很低。

## 组合与持续执行验证

### 组合候选

脚本：`scripts/backtest_sol_eth_combined.py`

- SOL：ML + veto + 早停 = +16.18%，precision 49%，coverage 11%
- ETH：状态跟随 + 重锚 2% = +15.99%；加上早停后 = +4.15%

结论：

- SOL 组合比基线好，但 precision 仍低于 55%；
- ETH 早停会破坏状态跟随 + 重锚，不应组合。

### 持续 reactive 网格

脚本：`scripts/backtest_sol_reactive.py`、`scripts/backtest_eth_reactive.py`

- SOL reactive 最优约 -1.36%，未转正；
- ETH reactive 最优约 -7.55%，未转正。

结论：

- 不做进入预测、持续 reactive 网格，仍无法让 SOL/ETH 盈利。

## 重要补充：SOL 状态跟随 + 重锚

脚本：`scripts/backtest_sol_statefollow_exec.py`

状态跟随固定网格：-28.01%，n=96。

状态跟随 + 重锚：

| er_in | 重锚 | 盲测收益 | 部署数 |
|---:|---:|---:|---:|
| 0.30 | 2% | +13.00% | 96 |
| 0.50 | 2% | **+47.88%** | 146 |
| 0.50 | 4% | +37.69% | 146 |
| 0.70 | 2% | +46.42% | 188 |

结论：

- SOL 的状态跟随 + 重锚和 ETH 同方向，但潜力更大；
- `er_in=0.50, reanchor=2%` 是一个强候选；
- 之前“SOL 不适合网格”的结论过于依赖 3 天 ML 框架，需要修正；
- 下一步应固定该协议，做稳健性和风险验证。

## 状态跟随 + 重锚稳健性

脚本：`scripts/backtest_state_reanchor_robust.py`

主配置：

- SOL：er_enter=0.50，reanchor=2.0%
- ETH：er_enter=0.30，reanchor=2.0%

结果：

### SOL

| 重锚 | 盲测收益 | 假区间收益 |
|---:|---:|---:|
| 1.5% | +31.18% | +28.64% |
| 2.0% | **+47.88%** | +40.35% |
| 2.5% | +41.07% | +30.25% |
| 3.0% | +27.63% | +20.37% |
| 3.5% | +14.30% | +17.86% |
| 4.0% | +37.69% | +29.68% |

早停交互：

- reanchor only：+47.88%
- reanchor + early stop：+15.26%，kills=34

### ETH

| 重锚 | 盲测收益 | 假区间收益 |
|---:|---:|---:|
| 1.5% | +7.13% | +7.73% |
| 2.0% | **+15.99%** | +14.71% |
| 2.5% | +8.29% | +8.36% |
| 3.0% | +10.59% | +9.17% |
| 3.5% | +13.06% | +11.64% |
| 4.0% | +7.41% | +7.34% |

早停交互：

- reanchor only：+15.99%
- reanchor + early stop：+4.15%，kills=18

结论：

- 状态跟随 + 重锚对 SOL/ETH 都有正收益；
- 更关键的是，假区间收益也是正的，说明重锚把“错误进入”变成可管理的执行问题；
- 早停会破坏重锚策略，不应组合；
- 这更接近实盘网格，而不是 3 天区间分类器。

## 重锚频率与成本审计

脚本：`scripts/backtest_reanchor_cost_audit.py`

主配置重锚 2%：

| 币种 | 部署 session | 平均重锚/次 | 中位 | 最大 | 平均费用占比 |
|---|---:|---:|---:|---:|---:|
| SOL | 99 | 10.7 | 9 | 57 | 0.11% |
| ETH | 41 | 5.1 | 4 | 24 | 0.06% |

结论：

- 状态跟随 + 重锚 2% 不是之前全时段重锚 1% 的疯狂版本；
- 平均重锚频率可控，费用占比不高；
- 但 SOL 最大 57 次、ETH 最大 24 次的 session 仍是风险点；
- 下一步可测试 max_reanchors 上限，超出后冻结/停止，避免个别趋势段过度交易。

## max_reanchors 上限测试

脚本：`scripts/backtest_reanchor_cap.py`

| 上限 | SOL 收益 | ETH 收益 |
|---:|---:|---:|
| 无上限 | +47.88% | +15.99% |
| 5 | +11.18% | +2.74% |
| 10 | +10.69% | +6.34% |
| 15 | +30.87% | +9.08% |
| 20 | +39.76% | +15.11% |

结论：

- 严格限制重锚次数会显著降低收益，说明重锚本身贡献了大部分利润；
- 但 `max_reanchors=20` 可以保留大部分收益，同时避免极端 57 次重锚的 session；
- 建议候选配置使用 `max_reanchors=20` 作为实盘风控折中。

## 重锚盈亏拆解

脚本：`scripts/backtest_reanchor_pnl_audit.py`

| 币种 | 总净盈亏 | 重锚盈亏 | 费用 | 重锚盈亏占净盈亏 |
|---|---:|---:|---:|---:|
| SOL | +4044 USD | -13795 USD | 1090 USD | -341% |
| ETH | +1528 USD | -3455 USD | 237 USD | -226% |

结论：

- 中性网格重锚时确实在实现亏损；
- SOL/ETH 的净收益来自普通网格成交利润，而非重锚本身；
- 重锚是风险转移，不是收益来源；
- 若实盘滑点比回测更高，重锚亏损会被放大，需要重新测试；
- 不能仅凭净收益就认为状态跟随 + 重锚安全。

## 重锚亏损集中度与滑点压力

脚本：`scripts/backtest_reanchor_stress.py`

重锚亏损集中度：

- SOL：99 个 session 中 96 个重锚为负；top10 亏损占 30%。
- ETH：41 个 session 全部重锚为负；top10 亏损占 53%。

滑点压力：

| 滑点增加 | SOL 净盈亏 | ETH 净盈亏 |
|---:|---:|---:|
| 0bp | +4044 USD | +1528 USD |
| 5bp | +987 USD | +858 USD |
| 10bp | -2070 USD | +187 USD |
| 20bp | -8184 USD | -1155 USD |

结论：

- 重锚不是少数异常，而是系统性亏损；
- 净收益对滑点极敏感，+10bp 时 SOL 转负，+20bp 时 ETH 也转负；
- 状态跟随 + 重锚 2% 不能作为稳健实盘策略，至少当前费用假设下不成立。

## “拿到 oracle 1/3”目标测试

脚本：`scripts/backtest_oracle_capture_fraction.py`

用事前 calm 概率排序，部署每年概率最高的 1/3 session：

| 币种 | Oracle | Top 1/3 部署 | 捕获比例 | Random 同规模均值 |
|---|---:|---:|---:|---:|
| BTC | +108.37% | -3.02% | -3% | -4.52% |
| ETH | +177.91% | -50.01% | -28% | -17.80% |
| SOL | +539.77% | -26.28% | -5% | -26.00% |

结论：

- 当前特征下的 top 1/3 概率排序无法捕获 oracle 的正收益；
- ETH/SOL 甚至明显为负，说明当前预测器没有足够的信息优势；
- 若目标是拿到 oracle 的 1/3，必须先找到新的信息源或更换策略框架。
