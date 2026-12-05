# 方向后收敛特征实验

日期：2026-08-15

## 目标

根据特征解剖，missed_calm 更像“先走一段方向、然后收敛成区间”。这里构造收益衰减、ER 衰减、range 收缩等特征，尝试提高识别。

## 特征

- `ret10_abs`, `ret5_abs`
- `ret_decay = ret10_abs - ret5_abs`
- `er_decay = er5 - er10`
- `rng_shrink = rng5 / rng10`
- `dir_then_calm = ret10_abs / (1 + er5)`
- `ret_decay_pos`

## 结果

### SOL

| 方案 | 收益 |
|---|---:|
| base | +27.44% |
| base + transition | +21.83% |
| C7 + NEW_TOP | +33.78% |
| C7 + NEW_TOP + transition | +28.65% |

### ETH

| 方案 | 收益 |
|---|---:|
| base | -2.57% |
| base + transition | -2.61% |
| C7 + NEW_TOP | -7.93% |
| C7 + NEW_TOP + transition | -14.36% |

## 结论

- 这些简单“方向后收敛”特征没有改善；
- 对 SOL 还降低了最佳组合收益；
- 对 ETH 则明显变差。

说明 missed_calm 的结构不是靠这几个线性衰减特征能抓住的，可能需要更复杂的路径特征或新的数据。

## 下一步

- 暂时关闭这条特征工程路线；
- 回到空窗期策略，或接受当前三币组合作为阶段终点。
