# 期望盈亏入口实验

日期：2026-08-15

## 假设

不再只预测 calm，而是用：

`expected_return = P(calm) * avg_calm_ret + P(trend) * avg_trend_ret`

期望为正才进入。

## 方法

脚本：`scripts/backtest_expected_payoff_entry.py`

- walk-forward HGB 估计 P(calm)
- 训练期分别计算 calm/trend 平均网格收益
- 测试期只进入 expected_return > 0 的 session
- 再叠加当前最优固定早停

## 结果

| 币种 | 当前入口 + 固定早停 | 期望盈亏入口 + 固定早停 |
|---|---:|---:|
| SOL | +27.44% | +18.39% |
| ETH | +30.25% | -11.45% |

## 结论

- 这个简单 barrier/期望盈亏版本没有超过当前入口。
- 原因可能是：训练期 calm/trend 平均收益过于粗糙，且 P(calm) 的
  样本外排序仍然不足以支撑按期望值选择。
- 当前入口 + 固定早停仍是最优。

## 备注

- 可以继续尝试“训练期选择期望收益阈值”，但收益概率不高。
- 下一个更偏执行的候选是：等价格回到区间中轴/VWAP 再进入。
