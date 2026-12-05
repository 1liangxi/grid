# BNB 扩展研究

日期：2026-08-15

## 目标

BNB 有 1m 永续价格数据，周级 oracle calm 强，尝试 3 天 calm ML 和 taker 特征，判断是否值得加入组合。

## 数据

- 1m 价格：已有
- Binance 1h taker klines：已补抓 BNBUSDT，覆盖 2020-02 至 2026-08
- 无 funding、OI/多空比、DVOL

## 结果

### 3 天 session

| 方案 | 收益 | 部署数 | P(calm\|deploy) |
|---|---:|---:|---:|
| 全开网格 | -33.94% | — | — |
| oracle calm | +111.07% | — | — |
| 价格 calm ML | -4.26% | 74 | 34.5% |
| 价格 + taker calm ML | -4.13% | 63 | 45.9% |

## 结论

- BNB 的 oracle calm 很强，说明区间行情存在；
- 但价格 + taker 特征仍无法把样本外收益转正；
- taker 只把精度从 34.5% 提到 45.9%，收益仍接近 -4%。

因此，基于当前可得数据，BNB 暂不加入组合。

## 下一步

若以后能拿到 BNB 的 funding、OI/多空比、链上数据，可以再测。当前优先维持 BTC/ETH/SOL 三币组合。
