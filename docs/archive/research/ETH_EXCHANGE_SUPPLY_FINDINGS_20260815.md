# ETH 交易所供应数据验证

日期：2026-08-15

## 数据来源

- Coin Metrics Community API
- 指标：`SplyExNtv`
- 含义：ETH 在交易所钱包中的原生单位数量
- 覆盖：2020-01-01 至 2026-08-15
- 存储：`data/market.db` -> `eth_exchange_supply`
- 抓取脚本：`scripts/fetch_eth_exchange_supply.py`

## 特征

- `eth_ex_supply`：交易所 ETH 余额水平
- `eth_ex_flow`：交易所 ETH 余额日变化
- `eth_ex_flow7` / `eth_ex_flow30`：7/30 日累计变化
- `eth_ex_flow7_mean` / `eth_ex_flow30_mean`：日均流变化
- `eth_ex_supply_z30`：30 日 z-score

所有特征在 session 开始时使用前一日数据，严格因果。

## AUC 初筛

| 标签 | base AUC | +ETH supply AUC | top20 变化 |
|---|---:|---:|---|
| calm | 0.448 | 0.494 | 28% -> 46% |
| profit | 0.506 | 0.511 | 60% -> 66% |

单特征中：

- `eth_ex_flow` calm AUC 0.522；
- `eth_ex_flow30` profit AUC 0.520。

这说明 ETH 交易所供应数据有信息增量，尤其对 calm top20 有提升。

## 最终框架

当前 ETH 最终方案：

- cross+stable + pos10<=0.90 + 早停 ER0.70 = +37.09%

加入 supply 过滤后：

| 过滤 | 收益 |
|---|---:|
| eth_ex_flow low25 | +13.48% |
| eth_ex_flow high25 | +10.17% |
| eth_ex_supply low25 | +2.43% |
| eth_ex_supply high25 | +11.10% |
| eth_ex_flow30 low25 | +13.31% |
| eth_ex_flow30 high25 | +5.94% |

ML + supply 入口：

- +6.76%

## 结论

- ETH 交易所供应数据在统计上有信息增量，尤其能提升 calm top20；
- 但把它作为当前 cross+stable 的过滤条件，或者作为 ML 入口，都无法超过当前 +37.09%；
- 该数据源记录为“有信息、但当前框架下无法转化为收益”。

## 下一步

ETH 还需尝试更直接的使用方式，例如：

- 与价格行为做交互特征；
- 作为风险开关，而不是入口过滤；
- 或换到更短/更长的决策周期再测。

## 风险开关补充

脚本：`scripts/backtest_eth_supply_risk_switch.py`

| 方案 | 收益 |
|---|---:|
| baseline | +37.09% |
| flow30 高分位收紧早停 | +32.85% |
| flow30 极高值收紧早停 | +34.26% |
| flow 高分位收紧早停 | +33.06% |
| flow30 低分位收紧早停 | +37.52% |

结论：供应数据作为风险开关也没有稳定收益提升，只有低分位开关 +0.43pp，属于噪音级别。当前 ETH 框架下，供应数据暂不纳入。
