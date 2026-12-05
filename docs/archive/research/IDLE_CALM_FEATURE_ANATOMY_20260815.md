# 空窗期与识别区间特征解剖

日期：2026-08-15

## 方法

使用 BTC/ETH/SOL 的 3 天 session 数据集，加入 funding 特征。按：

- global_idle：当前三币策略都没有覆盖的 session；
- global_active：至少一个策略覆盖；
- calm / trend：事后真实区间/趋势；
- recognized_range：当前策略实际识别部署；
- missed_calm：真实 calm 但策略没识别；
- false_range：策略识别但实际不是 calm。

## 主要发现

### 空窗期更偏“方向 + 近期已有波动”

三币一致地，global_idle 相比 global_active：

- ER5、ER10 更高；
- ret5、ret10 更高；
- pos10 更高；
- SOL 的 rng72 也更高。

说明三币都没信号的时候，往往不是“完全没波动”，而是近期已经走过一段方向性行情，或者价格位置偏高/低。

### 空窗期不是低波动

BTC/ETH 的 vol20 在空窗期反而更低，SOL 基本持平。也就是说，空窗期更多是“方向性、近期移动大”，不一定是高波动。

### 当前识别区间更偏向低动量和价格中部

recognized_range 相比 calm：

- er10 更低；
- ret5、ret10 更低；
- BTC 的 pos10 更低；
- ETH/SOL 的 pos10 更低。

当前策略主要抓“近期没怎么动、ER 低、价格不在极值”的 session。

### missed_calm 的特征

missed_calm 相比 recognized_range：

- ER10 更高；
- ret10 更高；
- pos10 更高。

也就是说，被漏掉的 calm，很多是“近期有一段方向但最终仍形成区间”的 session。它们看起来更像趋势，但事后仍满足 calm。

## 结论

- 空窗期不适合继续用“低波动网格”处理，因为它们更像方向启动后的整理/延续；
- 当前识别器偏向保守，漏掉了一些“先走一段方向再变区间”的 calm；
- 这也是为什么单纯降低 calm 阈值会增加 false_range，而不是有效提高覆盖。

## 下一步方向

1. 空窗期更适合做方向类或趋势类策略，而不是网格；
2. 若要提高区间覆盖，应研究“方向刚结束、开始收敛”的过渡特征，而不是继续放宽 calm 阈值；
3. 可以尝试构造 `ret10 + ER10` 的交互特征，识别“强方向后转弱”的区间启动。
