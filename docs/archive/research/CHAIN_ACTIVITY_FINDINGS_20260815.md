# ETH / SOL 链上活动数据测试记录

日期：2026-08-15

## 新接入数据

相比 DexPaprika 只有近 12 个月池级数据，DefiLlama 直接提供链级日度
DEX volume 和 fees，历史长度足以覆盖现有 3 天 session 回测。

数据库新增表：

- `chain_dex_volume(chain, ts_utc, volume_usd)`
  - Ethereum：2018-11-02 至今，2844 行
  - Solana：2021-10-02 至今，1776 行
- `chain_fees(chain, ts_utc, fees_usd)`
  - Ethereum：3059 行
  - Solana：1644 行
- 另保存了 DexPaprika 池级数据表 `dex_ohlcv`、`dex_volume`
  - 主要用于交叉校验，不建议作为主特征。

抓取脚本：

- `scripts/fetch_defillama_dex_volume.py`
- `scripts/fetch_defillama_fees.py`
- `scripts/fetch_dexpaprika_dex_volume.py`

## 评估方法

沿用现有 walk-forward：

- 训练：测试年份之前所有 session
- 测试：2023 / 2024 / 2025 / 2026
- 特征只在 session start 前 1 小时 asof 取值，保证因果性
- 同一 `HistGradientBoostingClassifier` 固定超参数

## 结果 1：样本外 AUC

脚本：

- `scripts/backtest_chain_dex_features_auc.py`
- `scripts/backtest_chain_fees_features_auc.py`
- `scripts/backtest_chain_all_features_auc.py`

| 币种 | 标签 | base | +DEX volume | +fees | +all activity |
|---|---|---:|---:|---:|---:|
| ETH | calm | 0.448 | 0.457 | 0.474 | 0.452 |
| ETH | profit | 0.506 | 0.516 | 0.514 | 0.509 |
| SOL | calm | 0.569 | 0.571 | 0.570 | 0.598 |
| SOL | profit | 0.514 | 0.500 | 0.536 | 0.517 |

初步判断：

- ETH：fees 对 calm 有相对明显提升，但绝对值仍偏低。
- SOL：all activity 对 calm 提升到 0.598，但这是 30+ 个特征同时进入，
  存在一定过拟合风险，不能直接当作稳健提升。
- DEX volume 单独带来的增量很小，低于 fees。

## 结果 2：oracle 捕获比例

脚本：`scripts/backtest_oracle_capture_chain_activity.py`

每年按 calm 概率排序，部署 top 1/3。

| 币种 | 特征 | Oracle | 部署收益 | 捕获比例 |
|---|---|---:|---:|---:|
| ETH | base | +177.91% | -50.01% | -28% |
| ETH | +turnover | +177.91% | -33.19% | -19% |
| ETH | +fees | +177.91% | -36.86% | -21% |
| ETH | +all | +177.91% | -40.03% | -23% |
| SOL | base | +539.77% | -26.28% | -5% |
| SOL | +turnover | +539.77% | -21.66% | -4% |
| SOL | +fees | +539.77% | -8.01% | -1% |
| SOL | +all | +539.77% | -13.83% | -3% |

结论：

- 链上 fees 能把 SOL 的 top-1/3 部署损失从 -26.28% 收窄到 -8.01%；
  但仍未转正，离 oracle 1/3 还很远。
- ETH 无论加 turnover / fees / all，都只能减亏，不能转正。
- 这说明链上活动是“边际信息”，不足以单独解决识别问题。

## 结果 3：实际进入模型 + 早停

脚本：

- `scripts/backtest_activity_earlystop_sol_eth.py`
- `scripts/backtest_sol_fees_earlystop_detail.py`

早停固定为：`12h + rng72*1.5 + ER>0.80`。

### SOL

| 进入模型 | 完整 session | +早停 |
|---|---:|---:|
| 当前 ML baseline | +12.14% | +21.82% |
| ML + chain fees | +17.87% | +28.29% |
| ML + all activity | -0.92% | +7.54% |

分年：

| 年份 | current full | current early | fees full | fees early |
|---:|---:|---:|---:|---:|
| 2023 | +11.63% | +11.63% | +9.65% | +9.65% |
| 2024 | -12.40% | -5.48% | -8.61% | -3.67% |
| 2025 | +5.94% | +9.60% | +12.17% | +17.39% |
| 2026 | +8.25% | +5.34% | +4.86% | +3.47% |

判断：

- SOL `ML + fees + 早停` 总收益最高，但改善主要集中在 2025，
  2026 反而比 baseline 略低。
- 这更像“候选改进”，还不是可以写死的正式结论。
- 若要在实盘启用，需要再做一年滚动/更保守的阈值验证。

### ETH

| 进入模型 | 完整 session | +早停 |
|---|---:|---:|
| 当前 cross+stable | +12.48% | +20.23% |
| ML + chain fees | -20.68% | -10.67% |
| ML + all activity | -15.07% | -4.36% |

判断：

- ETH 链上 activity 进入模型明显变差，不应替换当前 cross+stable。
- ETH 仍以“当前进入 + 早停”为更稳的候选，不叠加 chain activity。

## ETH DVOL 补充

脚本：`scripts/backtest_eth_dvol_features_auc.py`

| 标签 | base AUC | +ETH DVOL AUC |
|---|---:|---:|
| calm | 0.448 | 0.462 |
| profit | 0.506 | 0.504 |

判断：

- ETH DVOL 对 calm 只有轻微提升，未超过 chain fees 的 0.474；
  单独不足以成为 ETH 的核心新特征。

## 下一步候选

按“新信息源”而非“继续堆旧特征”继续测：

1. 链上 fees 对 SOL 有实际帮助，先固定 `ML + fees + 早停` 候选，
   再做更严格的滚动窗口或半年后样本外验证。
2. ETH 需要另找信息源，候选：
   - L2 / blob 费用与活动数据
   - 稳定币净流入 / 交易所稳定币余额变化
   - 期权隐含波动率期限结构 / skew
   - 大额转账、交易所 netflow
3. 对 SOL/ETH 都不再继续扩大 3 天 calm 分类器特征集合，
   除非新数据先通过单变量 + walk-forward AUC 的 gate。

## 补充：入口模型是否必要的直接对照

脚本：`scripts/backtest_all_sessions_earlystop_sol_eth.py`

为了回答“到底还需不需要入口识别”，我们不再继续抓新数据，而是直接比较：

- 所有 2023–2026 session 都开网格 + 早停
- 当前入口模型 + 早停

| 币种 | 所有 session 完整 | 所有 session + 早停 | 当前入口 + 早停 |
|---|---:|---:|---:|
| SOL | -67.58% | -31.44% | +21.82% |
| ETH | -50.84% | -8.57% | +20.23% |

结论：

- 早停能把“全开网格”的损失大幅收窄，但仍不能单独转正。
- 当前入口模型仍然是必要的；它不是零价值。
- 所以问题不能简化成“放弃选 session，只靠早停”。
- 下一步的重点应放在：找到对 3 天路径有领先性的入口信息，
  而不是继续加同步/慢变量。
