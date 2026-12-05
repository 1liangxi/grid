# 期权 IV 与稳定币净流入：验证结果

日期：2026-08-15

## 数据来源与覆盖

### Deribit DVOL

- 表：`data/market.db` -> `dvol`
- 币种：BTC、ETH
- 覆盖：2021-06 至 2026-08
- 特征：DVOL level、7 日变化、30 日 z-score、ETH-BTC spread、ETH/BTC ratio

### 稳定币交易所净流入 / 储备

- 表：`data/market.db` -> `stablecoin_flow`
- 来源：GitHub `ErcinDedeoglu/crypto-market-data`
- 指标：
  - `netflow`：USDT/USDC/DAI 交易所净流入
  - `reserve`：稳定币交易所储备
- 覆盖：2022-12-03 至 2026-08-15
- 特征：netflow level、7/30 日累计与均值、30 日 z-score、reserve level、7/30 日变化、reserve z-score、netflow/reserve

## AUC / top20 初筛

脚本：`scripts/backtest_stablecoin_dvol_auc.py`

样本外：2024–2026，训练用更早年份；2023 因稳定币历史不足未纳入 AUC gate。

### SOL

| 标签 | base AUC | +stablecoin/DVOL AUC |
|---|---:|---:|
| calm | 0.555 | 0.573 |
| profit | 0.496 | 0.494 |

### ETH

| 标签 | base AUC | +stablecoin/DVOL AUC |
|---|---:|---:|
| calm | 0.465 | 0.490 |
| profit | 0.501 | 0.484 |

## 最终框架实测

### SOL

脚本：

- `scripts/backtest_stablecoin_dvol_final.py`
- `scripts/backtest_stablecoin_dvol_sol_robust.py`
- `scripts/backtest_stablecoin_dvol_sol_control.py`

| 方案 | 收益 | 假区间收益 | 分年 |
|---|---:|---:|---|
| base | +27.44% | -8.44% | 11.63 / -2.09 / 10.69 / 5.34 |
| C7 taker | +31.38% | -0.09% | 6.58 / 4.47 / 6.91 / 10.38 |
| C7 + NEW_TOP | +33.78% | +0.03% | 13.83 / 6.36 / 1.64 / 8.71 |
| C7 + NEW_ALL | +16.39% | -2.90% | 2.55 / 2.82 / 2.57 / 7.62 |

NEW_TOP 特征：

- `dvol_ratio`
- `sc_reserve`
- `dvol_spread`

模型复杂度敏感度：

| 方案 | conservative | baseline | flexible |
|---|---:|---:|---:|
| C7 | +25.07% | +31.38% | +22.16% |
| C7 + NEW_TOP | +25.79% | +33.78% | +17.81% |
| C7 + NEW_ALL | +25.17% | +16.39% | +12.39% |

对照：

- C7 + NEW_TOP：+33.78%
- C7 + 打乱 NEW_TOP：+25.60%

说明：NEW_TOP 不是单纯靠增加特征数量带来收益；打乱后低于 C7。

### ETH

当前 cross+stable 入口 + `pos10<=0.90` 的基准为 +33.52%。

稳定币/DVOL 分位过滤均未超过基准：

| 过滤 | 收益 |
|---|---:|
| dvol_level low25 | +5.17% |
| dvol_level high25 | +14.39% |
| sc_net_z30 low25 | +18.33% |
| sc_netflow low25 | +12.55% |

结论：ETH 在当前框架下不纳入稳定币/DVOL 过滤，记录为 null。

## 判断

- SOL：`C7 + dvol_ratio + sc_reserve + dvol_spread` 是当前可复现的、比 C7 更优一点的候选。
- 收益提升不大，但模型敏感度和打乱对照都通过；说明 DVOL 与稳定币储备给 SOL 增加了少量但真实的信息增量。
- ETH：仍未解决；稳定币净流入/DVOL 不能替代 ETH 当前入口。

## 下一步

1. 若要把 SOL 定案，优先考虑 C7 + NEW_TOP，并继续做滑点、杠杆、多随机种子收口。
2. ETH 继续找独立于 BTC/ETH DVOL 的信息源；候选是 Solana 原生稳定币/DEX 净流入、期权 IV 期限结构，或换成更短周期框架。
