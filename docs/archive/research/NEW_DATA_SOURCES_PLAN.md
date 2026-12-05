# ETH / SOL 新数据源落地清单

## 目标

当前 3 天 session 的价格 + funding + OI/多空特征 AUC 接近 0.5，
说明现有信息源基本耗尽。本文只盘点“有信息增量、且能相对容易落地”的新数据。

## 可达性与优先级

| 数据源 | 是否免费可用 | 历史长度 | 当前状态 |
|---|---|---|---|
| DefiLlama chain TVL | 免费公开 | 2017/2021 至今 | 已实测可访问 |
| DexPaprika Solana DEX 数据 | 免费 12 个月，Pro 更长 | 12 个月 / Pro 更长 | 已实测基础端点可访问 |
| ETH 链上 gas | 已入库 | 2020 至今 | `eth_chain` 表，来自 Blockchair |
| Binance funding rate | 免费 | 2020 至今 | 已入库 |
| Bybit OI / account ratio | 免费 | 至少 3 年 | 已入库 |
| Binance liquidation | 不直接提供长历史 | 近期或需聚合 | 实测 404，不作为近期路径 |
| CoinGlass liquidation / OI | 需要 key/付费 | 长历史 | 未接入，可作为付费候选 |
| Tardis / orderbook imbalance | 付费为主 | 长历史 tick | 未接入 |
| Glassnode / CoinMetrics / Allium | 付费或机构 | 长历史 | 未接入 |
| 现有 1m/1h 价格 | 已有 | 2020 至今 | 可计算 lead-lag / microstructure |

## 落地顺序

1. **先做无需新外部 API 的特征**

   用现有 BTC/ETH/SOL 1m/1h 数据构造：

   - BTC -> ETH/SOL 的 lead-lag 收益、波动率溢出
   - 日内实现波动率、振幅加速度
   - 趋势突破距离、range 内价格位置
   - 跨币相对强弱 / 相关性变化

   这一项成本最低，先跑一遍 identifiability AUC。

2. **接入 DefiLlama TVL**

   端点为公开免费：

   - `https://api.llama.fi/v2/historicalChainTvl/Ethereum`
   - `https://api.llama.fi/v2/historicalChainTvl/Solana`

   存入 `market.db`，按日粒度做成因果特征：

   - TVL 7d/30d 变化
   - TVL 增速 rank
   - 链上资金净流入 proxy

3. **接入 DexPaprika Solana DEX 数据**

   基础 API 可访问。优先拿：

   - Solana DEX 日成交量
   - 活跃池数量
   - 流动性变化

   免费层约 12 个月，适合先验证信息增益，再决定是否上 Pro。

4. **ETH gas 特征已纳入本次测试**

   数据库 `eth_chain` 中已有 Blockchair 抓取的 gas_used / gas_limit。
   本次已构造 gas_now / gas_7d / gas_trend / gas_std7，并纳入 ETH AUC 测试。

5. **付费数据只做候选，不现在采购**

   CoinGlass、Tardis、Glassnode、CoinMetrics、Allium 等，
   先等免费特征测试完，确认 ETH/SOL 还有可识别空间，再考虑预算。

## 判断标准

任何新数据源，先做同一套样本外 AUC / top 分位 precision 测试：

- ETH calm AUC 需要明显高于当前 0.448；
- SOL calm AUC 需要明显高于当前 0.569；
- 或 profit AUC 明显高于 0.5；
- 否则不纳入策略。

## 记录

- 2026-08-15：完成端点可达性初测；DefiLlama、DexPaprika 可访问。
- 2026-08-15：完成 lead-lag / 日内波动 / 跨币强弱 / gas 的样本外 AUC 初测。
- 2026-08-15：DefiLlama TVL 已入库，ETH/SOL TVL 特征 AUC 已测。

## AUC 初测结果

脚本：`scripts/backtest_new_features_auc.py`

| 币种 | 标签 | base AUC | new AUC |
|---|---|---:|---:|
| BTC | calm | 0.528 | 0.543 |
| BTC | profit | 0.486 | 0.519 |
| ETH | calm | 0.448 | 0.496 |
| ETH | profit | 0.506 | 0.487 |
| SOL | calm | 0.569 | 0.566 |
| SOL | profit | 0.514 | 0.543 |

结论：

- 新特征对 BTC profit、ETH calm、SOL profit 有增量；
- ETH calm 从 0.448 升到 0.496，接近但仍略低于 0.5；
- 不是颠覆性提升，但说明 gas 和 lead-lag 方向值得继续，不宜直接否定。

## Walk-forward 验证结果

脚本：`scripts/backtest_new_features_walkforward.py`

| 币种 | base 收益 | new 收益 | base precision | new precision |
|---|---:|---:|---:|---:|
| BTC | -12.54% | -9.92% | 40% | 37% |
| ETH | -23.80% | -23.87% | 31% | 36% |
| SOL | +12.14% | -10.66% | 47% | 42% |

结论：

- new features 没有带来稳定收益改善；
- ETH 覆盖从 8% 升到 16%，但假区间损失也从 -30.69% 扩大到 -34.90%；
- SOL 在 walk-forward 中明显变差；
- 因此当前 lead-lag / 日内波动 / gas 特征暂不纳入正式策略。

下一步：

- 不再继续往现有 3 天 session ML 里加这些特征；
- 若要继续，应改测试频率/目标，而不是继续叠加特征；
- DefiLlama TVL、Solana DEX 数据仍可作为后续候选，但需要先明确新目标框架。

## TVL 特征 AUC

脚本：`scripts/backtest_tvl_features_auc.py`

| 币种 | 标签 | base AUC | TVL AUC |
|---|---|---:|---:|
| ETH | calm | 0.448 | 0.437 |
| ETH | profit | 0.506 | 0.511 |
| SOL | calm | 0.569 | 0.576 |
| SOL | profit | 0.514 | 0.524 |

结论：

- TVL 只带来很小增量，SOL profit 略升，ETH calm 反而略降；
- 当前仍不足以改变 SOL/ETH 的 go/no-go 结论。
