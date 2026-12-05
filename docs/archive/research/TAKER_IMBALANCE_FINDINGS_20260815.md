# Taker 主动成交失衡数据：落地与验证结果

日期：2026-08-15

## 目标

当前 SOL/ETH 的 3 天网格入口主要使用价格 + funding + OI/多空，识别能力接近瓶颈。
本实验接入 Binance USDT 永续 1h 的 taker buy volume，构造严格因果的主动成交失衡特征，
验证它是否能提升最终框架的样本外收益。

## 数据

- 来源：Binance Vision monthly + current-month daily klines
- 表：`data/market.db` -> `binance_futures_klines`
- 符号：BTCUSDT、ETHUSDT、SOLUSDT
- 范围：
  - BTC/ETH：2020-01 至 2026-08-13（UTC 完整日）
  - SOL：2020-09 至 2026-08-13
- 字段：OHLCV、`count`、`taker_buy_volume`、`taker_buy_quote_volume`
- 抓取脚本：`scripts/fetch_binance_taker_klines.py`

数据质量：

- 1h taker_buy_volume / volume 比值正常，均值约 0.49–0.50；
- 没有 taker_buy_volume > volume 的异常行；
- 仅有极少量 volume=0 的 bar，特征计算时按 0.5/0 处理。

## 特征

所有特征在 3 天 session 开始时，只使用最后一个完整 1h bar 及更早数据。

核心构造：

- `imbalance = 2 * taker_buy_volume / volume - 1`
- 6h / 24h / 72h 的 imbalance 均值与标准差
- 24h / 72h 主动买方占比
- 24h / 72h 净主动成交占比
- 24h 成交量相对 168h 基线的 z-score
- 24h imbalance/ratio 趋势与加速度

## AUC / top20 初筛

脚本：`scripts/backtest_taker_features_auc.py`

结论：

- BTC：加入全部 taker 特征后 calm AUC 从 0.528 降到 0.519，profit AUC 从 0.486 降到 0.457；不纳入。
- ETH：calm AUC 从 0.448 升到 0.478，但 profit AUC 从 0.506 降到 0.496；单特征方向分散。
- SOL：calm AUC 从 0.569 升到 0.604，profit AUC 从 0.514 升到 0.534；是三者中信息增量最明确的币种。

## 最终框架实测

### SOL

当前 final 框架：ML calm 入口 + 固定早停 `12h / rng72*1.25 / ER>0.80`。

脚本：

- `scripts/backtest_taker_final_framework.py`
- `scripts/backtest_taker_sol_nested.py`
- `scripts/backtest_taker_sol_fixed_candidates.py`

| 方案 | 2023–2026 收益 | 假区间收益 | 部署数 | 分年 |
|---|---:|---:|---:|---|
| base | +27.44% | -8.44% | 78 | 11.63 / -2.09 / 10.69 / 5.34 |
| base + C7 taker | +31.38% | -0.09% | 53 | 6.58 / 4.47 / 6.91 / 10.38 |
| base + 全部 taker | +44.34% | +0.58% | 57 | 24.82 / -0.22 / 6.46 / 8.87 |
| nested top-10 | +48.61% | -4.53% | 93 | 15.89 / 6.11 / 12.68 / 7.24 |

其中 C7 为较可解释的成交量/失衡离散度集合：

- `buy_share72`, `net_delta72_share`
- `vol72_sum`, `vol24_sum`
- `imb72_std`, `ratio72_std`, `imb24_std`

### 置换/随机对照

脚本：`scripts/backtest_taker_sol_control.py`

| 方案 | 收益 |
|---|---:|
| base | +27.44% |
| base + 全部 taker | +44.34% |
| base + 打乱后的 taker | -3.71% |
| base + 随机高斯噪声 | -15.37% |

说明：不是“加更多特征就自然变好”。打乱或随机噪声都会变差，因此 SOL taker 特征中存在真实信息增量。

### Oracle capture

脚本：`scripts/backtest_taker_sol_oracle_capture.py`

oracle 使用相同固定早停后的收益为 +426.22%。

| 方案 | 收益 | 捕获比例 |
|---|---:|---:|
| base | +27.44% | 6.4% |
| C7 | +31.38% | 7.4% |
| 全部 taker | +44.34% | 10.4% |
| nested top-10 | +48.61% | 11.4% |

结论：相对 base 有提升，但离“拿到 oracle 的 1/3”仍有很大差距。

### 滑点压力

脚本：`scripts/backtest_taker_sol_slippage.py`

| 方案 | base | +2bp | +5bp | +10bp |
|---|---:|---:|---:|---:|
| base | +27.44% | +26.37% | +24.78% | +22.17% |
| C7 | +31.38% | +30.61% | +29.47% | +27.58% |
| 全部 taker | +44.34% | +42.97% | +40.94% | +37.62% |

加入 taker 后，10bp 额外滑点下仍显著优于 base。

### ETH

当前 final 框架：cross+stable 入口 + `pos10<=0.90` + 固定早停 `8h / rng72*1.25 / ER>0.75`。

在 current 入口上叠加 taker 分位过滤，均未超过 current：

- current：+33.52%
- 最优 taker 单特征过滤 `imb72_mean low25`：+19.26%
- `vol24_z168 high25`：+16.47%
- `buy_share72 low25`：+21.09%

结论：在当前 ETH 框架下，taker 特征没有带来改善，记录为 null。

## 判断

- SOL：taker 主动成交失衡是当前已验证的新信息源中最明确的一个方向。
  - 保守选择：C7，+31.38%，所有年度为正，假区间接近归零，滑点更稳。
  - 激进选择：全部 taker 或 nested top-10，收益更高，但模型复杂度/选择风险更高。
- ETH：仍需换别的信息源或框架，不继续在 cross 入口上堆 taker。
- BTC：本次未纳入最终框架验证；初筛显示不应简单加入 ML calm。

### SOL 稳健性补充

脚本：

- `scripts/backtest_taker_sol_robustness.py`
- `scripts/backtest_taker_sol_model_sensitivity.py`
- `scripts/backtest_taker_sol_kill_sensitivity.py`

模型复杂度敏感度：

| 方案 | conservative | baseline | flexible |
|---|---:|---:|---:|
| base | +24.34% | +27.44% | +4.43% |
| C7 | +25.07% | +31.38% | +22.16% |
| 全部 taker | +6.83% | +44.34% | +24.06% |

早停参数敏感度：

| 早停参数 | base | C7 |
|---|---:|---:|
| current 12h/1.25/0.80 | +27.44% | +31.38% |
| min10 | +27.44% | +31.38% |
| min14 | +27.39% | +31.38% |
| rng1.5 | +21.82% | +22.36% |
| er0.75 | +27.44% | +31.38% |
| er0.85 | +27.44% | +31.38% |

结论：

- C7 在 conservative/baseline/flexible 三种模型复杂度下都保持正收益，且多数年度为正。
- 全部 taker 在 baseline 下最好，但 conservative 下掉到 +6.83%，说明该方案更依赖当前模型复杂度。
- 因此若要把 taker 纳入 SOL 正式候选，C7 是更稳健的版本；全部 taker / nested top-10 只能作为激进候选，继续观察。

## 下一步建议

1. 先把 SOL taker 候选做成可复现的最终脚本，并再做一次多随机种子/参数敏感性。
2. 继续第 2 条：宏观事件日历黑名单，验证能否砍掉 BTC/ETH/SOL 的假平静。
3. 对 ETH 继续找独立于 Binance taker 的信息源，优先期权 IV / 稳定币净流入，或换成波动率目标框架。
