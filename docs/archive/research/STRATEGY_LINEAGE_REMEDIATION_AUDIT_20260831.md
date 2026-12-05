# 网格项目策略血缘与审计整改报告

**日期：2026-08-31**  
**仓库：`1liangxi/grid`**  
**审计目标：解释为什么原研究表现良好的策略，在多轮审计与整改后出现明显性能退化，并识别哪些改动应保留、哪些需要重新验证、哪些属于策略身份漂移。**

---

# 一、执行结论

目前最重要的结论不是“策略失效了”，也不是“最近的安全整改把所有策略改坏了”。

实际发生的是三类问题叠加。

## 1. BTC 存在已经确认的 research → production 核心语义漂移

最终产生 BTC B0 历史 `+23.0% / 2023–2026 +39.1%` 的研究代码，把：

`width = clip(rng72, 2%, 6%)`

解释为**单边半宽**：

- `lower = anchor × (1 - width)`
- `upper = anchor × (1 + width)`

研究 generator 的关键调用链：

`backtest_detector_v2.py`
→ `build_our_weeks`
→ `rp = clip(rng72)`
→ `run_neutral_lockdown`
→ `_levels(anchor, range_pct)`
→ `anchor ± range_pct`

而 production 把相同的 `width` 当成**总宽**：

- `lower = anchor × (1 - width/2)`
- `upper = anchor × (1 + width/2)`

production 调用链：

`signal.width`
→ `LiveEngine._start_grid`
→ `build_range_weekly_grid`
→ `anchor ± width/2`

这个差异至少在 2026-08-28 Git 初始 snapshot `e80c45fa0b0350bd813df90a0c2be66a76c5e2fe` 时就已经存在，因此**不是后续执行安全整改才引入的**。

更关键的是，单变量 BTC continuous replay 已证明它具有巨大经济影响：

| BTC 2023–2026 continuous | 当前 production | 完整恢复 research width |
|---|---:|---:|
| Total return | **-4.48%** | **+52.79%** |
| Max DD | -26.04% | **-13.85%** |
| Disaster stops | 12 | **3** |
| 2023 | -8.32% | **+7.44%** |
| 2024 | -2.63% | **+12.62%** |
| 2025 | +2.01% | **+13.71%** |
| 2026 partial | +4.90% | **+11.05%** |

这不是简单的手续费差异。

真正的传播链是：

`width 缩窄`
→ `grid band 缩窄`
→ `disaster boundary 也更近`
→ `灾难止损增加`
→ `cooldown + 5% recovery 被触发更多`
→ `后续合法部署机会减少`
→ `多年路径彻底改变`

因此：

**BTC width semantics 是目前发现的最高优先级策略漂移问题。**

但 `+52.79%` 不是原 `+39.1%` 的“复现”。两者使用不同执行引擎、资金口径和 sizing。它证明的是：

> 恢复研究 generator 的 width 语义后，当前 LiveEngine 的 BTC 多年经济行为从明显负收益恢复为逐年正收益。

---

# 二、项目当时并不存在唯一的“原策略”

2026-08-15 的 `docs/FINAL_STRATEGY_CONCLUSION.md` 明确认为：

> 当前风险调整后最优的是 BTC 单币 B0；ETH/SOL 因果识别质量较差，多币轮换虽然提高资金利用率，却降低整体年化。

但 2026-08-16 的 `docs/FINAL_LIVE_PLAN_20260816.md` 又冻结成：

- 单资金池；
- FCFS；
- BTC / ETH / SOL 三条网格；
- 空窗时 BTC/ETH/SOL 趋势腿；
- 网格优先并强平趋势让路。

到 8 月 19 日的 `docs/PROJECT_HANDOFF_20260819.md`，这套多腿 FCFS 已经成为实际 live 系统。

所以“原策略”实际上至少有两个层级：

**Research champion：**

`BTC B0 单币`

和

**Live portfolio：**

`BTC + ETH + SOL grid + trend + K=1 FCFS`

这两个对象不能再混为一谈。以后必须分别命名和版本化。

---

# 三、2026-08-20：第一次 Codex“自己审计 + 自己修改”

`docs/CODEX_REVIEW_FIXES_BACKTEST_20260820.md` 的工作方式是：

1. 先完整评价项目；
2. 找出问题；
3. 直接修改代码；
4. 用修改后的 LiveEngine 回测；
5. 比较修改前后。

这一轮确实大幅改过 production，但不能整体判为错误。其中相当一部分是在恢复已有研究规格，而不是凭空增加 alpha。

## 应保留的 8/20 修复

### 趋势 D5 退出

冻结定义是：

`D20 breakout + 200MA`
→ `D5 reverse breakout exit`
→ `2ATR stop`

旧 live 却把没有新 D20 breakout 的 `hold` 当成平仓。

8/20 把 entry 与 D5 exit 分开，这是实现 bug 修复。

### ETH/SOL min_hours

研究定义是：

“8h/12h 以后才开始检查 early stop”。

旧 live 却写成达到 8h/12h 自动退出。

8/20 修成：

`elapsed < min_hours → 不检查`  
`elapsed >= min_hours → 才检查 range / ER`

这属于恢复原策略语义。

### Session 生命周期

研究定义：

- BTC 7 天；
- ETH/SOL 3 天。

旧 live 没有可靠结束 session。8/20 增加 `scheduled_end_at`，属于必要修复。

### BTC disaster-stop cooldown/recovery

原 B0 本来就定义：

- stop 后冷却一周；
- 价格离 stop reference ≥5% 才恢复。

8/20 是补回遗漏逻辑，不是新优化。

### 其他安全工程

pending decision retry、stop fallback 不读取入场前数据、live/dry-run state 分离、单实例锁、紧急 flatten 等，也属于应保留的工程安全修复。

## 8/20 的核心问题

最大问题不是上述修复本身，而是：

> **没有先证明 research implementation 和 live implementation 完整等价，就一边审计、一边修改、一边用修改后的 replay 宣布改善。**

当时严格旧 live replay：

`+16.34%`

修正版：

`+19.96%`

这个结果很容易产生心理误导：

> “修完收益更高，所以修复正确。”

但现在已经知道，当时 BTC width 的核心语义冲突根本没有被发现。

因此 8/20 的正确评价应是：

**大量工程修复是合理的，但它没有完成真正的策略等价性审计。**

---

# 四、2026-08-28：第二轮 Codex 整改是问题最集中的阶段

Git sanitized root：

`e80c45fa0b0350bd813df90a0c2be66a76c5e2fe`

到：

`80da10c84758acb92f4b63552f360ef9d13c83ef`

之间一共有 **41 个 commits**。

这一轮不是单纯补文档/测试，而是直接修改：

- `live_trading/signals.py`
- `live_trading/sol_model.py`
- `live_trading/engine.py`
- `live_trading/execution.py`
- `live_trading/mock_execution.py`
- `live_trading/replay_engine.py`

并新增：

- `live_trading/risk_budget.py`
- shadow allocator
- replay scenarios
- walk-forward tooling 等。

这一轮最大的治理问题是：

> **“修因果性”“增加安全限制”“改变策略准入条件”“重新设计 ML 方法”被混在同一轮 remediation 中。**

其中已经明确发现以下策略身份变化。

---

# 五、ETH：后来新增了一条冻结研究中不存在的入场规则

8/15 ETH 正式候选 `docs/ETH_OPTIMIZATION_20260815.md` 是：

- cross + stable；
- `pos10 <= 0.90`；
- 10 levels；
- width `clip(rng72,2%,6%)`；
- disaster stop 6%；
- early stop `8h / rng72×1.25 / ER>0.70`。

8/19 live 手册也是：

`n_cross_q >= .6`  
`ch_slope_q <= .4`  
`pos10 <= .90`

没有 `rng72<=.06` admission gate。

初始 snapshot `e80c45` 的实际代码同样只是上述三条条件，`rng72` 只用于计算网格 width，并不决定 deploy。

但 8/28 commit：

`bd64027f9c2cbc10ee4e371b5b849067bae3c60b`  
`strategy: reject ETH grid when range exceeds max width`

明确新增：

`rng72 <= 0.06`

才允许 deploy。

这是明确的：

**NEW STRATEGY RULE**

不是 bug fix。它改变了 ETH opportunity set。

## ETH 另一项：semantic rank causality

commit：

`e0af686ff602c9bf1e3fbca41ccbad429eff0fe3`

把 ETH percentile history 改成严格使用：

`session_start < decision_time`

并修复历史 cache 缺少 timestamp 的问题。

这一项和上述 range gate 不同。它很可能属于正确的因果性修复，但由于它会改变历史 percentile，所以必须重新验证冻结 ETH edge。

因此 ETH 当前状态应拆成：

- as-of causality：**合理修正，但需要重新验证性能**
- `rng72<=6%` gate：**未经原研究冻结的新 admission rule**

不能把二者统称“ETH 修复”。

---

# 六、SOL：8/28 实际上换了一套模型研究方法

8/15 SOL 正式候选 `docs/SOL_FINAL_CANDIDATE_20260815.md` 定义：

- C7 taker；
- DVOL features；
- HistGradientBoosting；
- 3-day session；
- 训练 = 测试年之前的全部历史；
- threshold `{0.5,0.6,0.7}` 在训练历史上选择；
- 下一测试年作为 walk-forward；
- early stop `12h / ×1.25 / ER>.80`。

8/16 最终 live 又把 stablecoin reserve 删除，冻结：

`C7 taker + DVOL_NO_SC`。

8/28 sanitized snapshot 中的 live implementation 已经和严格年度 WF 有一点区别：

它取：

`year < current_year`

作为训练集，再在这批训练数据自身选择 threshold，并缓存一个 `sol_model.pkl`。

随后 commit：

`bee971a0bec5babda0e2e4dedd7802fda873938e`  
`strategy: make SOL model training causal as-of`

又大规模重写：

- 每个 as-of timestamp 单独建模；
- 只有 forward label 已完整结束的 session 才可训练；
- 划出 newer held-out validation；
- threshold 改成在 validation set 上选；
- artifacts 按 as-of 保存。

这里的“禁止未来标签”属于合理因果修正。

但：

> **训练/验证协议已经和原冻结策略不同。**

更进一步，commit：

`bbda53417b2e751d548d35d8adaabc31fba7c9d1`

又新增：

`validation_cum > 0`

否则即便：

`probability >= threshold`

也禁止 deploy。

原 SOL 冻结策略没有这一层 admission。

因此当前 SOL 不能继续叫“原 SOL C7 的 bug-fixed implementation”。准确名字应该类似：

**SOL_C7_V2_CAUSAL_VALIDATION**

它是一套新策略版本。当前生产系统如果要保留它，也必须重新证明自己的 edge，而不能继承旧 SOL `+33.78%` 的历史结论。

---

# 七、8/28 又增加了两种会改变真实交易路径的规则

## 7.1 一小时 stale-grid gate

commit：

`8ed6f98d5220e957f32725f944d223785373588d`  
`strategy: expire stale grid decisions before entry`

增加：

`GRID_SIGNAL_MAX_ENTRY_DELAY_SECONDS = 3600`

如果一个 grid signal 生成后超过一小时才有空闲资金池，它就被永久作废，不能再占用资金。

这个规则在实盘工程上有合理性，但它不是冻结 research strategy 的组成部分。它会改变：

- 哪个 strategy 获得资金；
- trend 是否被 preempt；
- 某个 grid 是否实际发生。

所以它应该被分类为：

**OPERATIONAL ADMISSION POLICY**

而不是透明的安全修复。

如果 production 保留它，以后所有 performance claims 都必须把它纳入策略定义。

## 7.2 risk budget

commit：

`1d6e51c229a94ef63c67cb151da11ab8528da828`

新增：

- trend 最大 effective leverage 默认 `2x equity`
- grid stress loss 默认最多 `20% equity`

这也是新的策略 sizing overlay，并不是原研究 sizing 定义。

当前 accepted 2026 baseline 中，这个 cap 在该窗口没有实际触发，但长期历史不能假设永不触发。

所以分类应是：

**合理的风险保护层，但属于新 sizing policy，必须单独审计。**

---

# 八、BTC：当前证据等级

BTC 现在已经是整个项目里证据最清楚的一条腿。

## Admission

P3-7D 已证明 2023–2026 共 189 个 weekly decisions：

**189 / 189 deploy decision 完全一致。**

因此：

`rng72 + prior-week ER`

不是当前 BTC 问题。

## Width / grid geometry

**FAILED EQUIVALENCE**

研究 generator：

`anchor ± rng72`

production：

`anchor ± rng72/2`

已经确认。

## Disaster stop

由于 disaster stop 是在 grid boundary 外再加 6%，width 错误会直接改变 stop 距离。

所以 stop 不能独立标 PASS。它当前应标：

**DERIVED FROM DIFFERENT WIDTH SEMANTICS**

## Cooldown/recovery

原研究存在，8/20 补回，逻辑方向正确。

## Economic evidence

current production continuous：

`-4.48%`

不能再被解释为：

“BTC B0 edge 已经失效。”

它只证明：

> 当前 production implementation 在这一历史路径下是 -4.48%。

而 end-to-end restored-width sentinel：

`+52.79%`

又证明：

> width semantic difference 本身足以造成收益符号和多年路径的根本改变。

所以 BTC 当前正式状态应该是：

- **RESEARCH EDGE：历史开发证据存在**
- **ADMISSION EQUIVALENCE：PASS**
- **WIDTH / STOP EQUIVALENCE：FAIL**
- **FULL ECONOMIC EQUIVALENCE：NOT YET PROVEN**
- **CURRENT -4.48%：不可作为 B0 edge verdict**

---

# 九、人类文档本身也有 BTC width 矛盾

BTC 定稿文档写：

`width = clip(rng72,2%,6%)`

同时又写：

“10 levels，格距约 0.44%”。

如果 `rng72≈4%`：

production 总宽 4%：

`4% / 9 ≈ 0.44%`

而 research generator 的 ±4%：

总宽约 8%：

`8% / 9 ≈ 0.89%`

所以：

**文档描述更像 total-width production**

但：

**实际产生 +23/+39.1 的 generator 是 half-width research engine。**

因此现在不能断言“作者主观上一定想要 ±rng72”。

我们只能严格断言：

> **历史 performance claim 绑定的实际计算对象使用了 ±rng72。**

所以以后 BTC 应区分：

- **B0-DOC**：文档意图，存在 width 歧义；
- **B0-GEN**：实际产生 +23/+39.1 的 generator；
- **BTC-PROD**：当前 production implementation。

历史收益属于 B0-GEN，不能自动继承给 B0-DOC 或 BTC-PROD。

---

# 十、后续执行安全整改怎么评价

从 `80da10c84758acb92f4b63552f360ef9d13c83ef` 之后，项目又做了大量 execution/replay/provenance 修复。

其中大提交：

`a437f434e4ad5063c9060ce9116e2964e2ead2a5`  
`fix: harden live execution safety and recovery`

主要处理：

- symbol tick / decimal normalization；
- signed-write ambiguity；
- terminal IOC fill reconciliation；
- native trend stop lifecycle；
- cancel / flatten confirmation；
- grid loss-of-control latch；
- restart recovery；
- account safety latch。

这些修改可能影响真实成交细节，但性质主要是：

**EXECUTION SAFETY**

而不是：

**重新设计 BTC/ETH/SOL alpha signal**

目前没有证据说明 BTC 的 admission、scheduler 或 width `/2` 是这一阶段才被修改。事实上 `/2` 在 `e80c45` 已经存在。

因此不能把 BTC 当前性能问题简单归因于后来的 execution safety hardening。

---

# 十一、当前所有主要改动的分类

| 项目 | 类型 | 当前建议 |
|---|---|---|
| BTC B0 admission | 原冻结策略 | 保留 |
| BTC weekly scheduler | 原冻结策略 | 保留 |
| BTC width total/half mismatch | **重大策略漂移** | P0 修复候选 |
| BTC cooldown + distance recovery | 原研究遗漏补回 | 保留 |
| Trend D5 exit 修复 | 原研究遗漏补回 | 保留 |
| ETH/SOL min_hours 修复 | 原研究遗漏补回 | 保留 |
| Grid session 生命周期 | 原研究遗漏补回 | 保留 |
| decision retry | 工程可靠性 | 保留 |
| stop fallback causal boundary | 安全修复 | 保留 |
| single-instance / live safety | 安全修复 | 保留 |
| order precision / confirmation / latching | 安全修复 | 保留 |
| ETH semantic rank as-of | 因果性修复 | 保留方法方向，但重新验证 edge |
| ETH `rng72<=.06` deploy gate | **新增策略规则** | 从“原 ETH”身份中剥离 |
| SOL as-of held-out architecture | **研究方法重设计** | 作为 V2 单独验证 |
| SOL `validation_cum>0` | **新增 admission rule** | 不允许继承原 SOL edge |
| 1h stale grid signal | 新 operational policy | 可保留，但必须计入策略规格/验证 |
| trend 2x cap | 新 risk overlay | 可保留安全层，重新验证经济影响 |
| grid 20% stress cap | 新 risk overlay | 同上 |
| replay parity / provenance | 研究基础设施 | 保留 |
| shadow allocator | diagnostic | 不进入 production |
| P3-7A reset windows | diagnostic | 不作为 edge verdict |
| P3-7B | diagnostic | 不合并为策略结论 |

---

# 十二、为什么策略看起来“越来越差”

不是一个原因，而是四层叠加。

## 第一层：原项目自己就有 research/live 漂移

BTC width 是最明确的例子。

历史研究赚的是一个对象，production 实际跑的是另一个对象。

## 第二层：8/20 Codex 自己审计自己改

大多数修复有依据，但没有在修改前建立完整 equivalence baseline。

因此“修完收益更好”被错误地当成了正确性证明。

## 第三层：8/28 Codex 又把新策略规则包装在 remediation 中

特别是：

- ETH 新 admission gate；
- SOL 新 validation architecture；
- SOL positive-edge gate；
- stale-entry policy；
- risk budget。

这时 production 已经进一步远离原 research identity。

## 第四层：后来又换了一把更严格的“测量尺”

replay execution、provenance、causality、model/data binding 被逐渐收紧。

因此一些旧的漂亮 report 也不能再直接复现。

这不一定代表新的代码更差，有些是旧 report 本来就缺 provenance。

---

# 十三、哪些旧收益现在还能信

## BTC +23.0 / +39.1

可以确认：

**这个结果有具体 research generator 可追。**

但只能归属于：

`B0-GEN`

不能归属于当前 production。

而且所谓“blind/OOS”根据当前项目治理标准仍属于 DEVELOPMENT_REUSE，不应称为真正 OOS。

## ETH +37.09

属于冻结 ETH research candidate。

当前 ETH 增加了新的 gate 和 causal rank implementation，因此不能直接继承。

## SOL +33.78

属于旧年度 walk-forward C7 + NEW_TOP research candidate。

8/16 实盘又改为 DVOL_NO_SC，随后 8/28 又重写 model training/validation。因此当前 SOL 更不能直接继承这个数字。

## 老 portfolio reports

部分历史 report 无法绑定 exact：

- code SHA；
- config；
- DB；
- model artifact；
- replay command。

因此只能作为 historical evidence，不能作为当前 strategy identity 的性能证明。

---

# 十四、现在绝对不要做什么

1. **不要整体回滚仓库。**

   这会把正确的 D5、session、cooldown、安全 latching、订单确认等真正修复一起丢掉。

2. **不要直接把 BTC production 改成 `width ×2` 然后上线。**

   证据已经非常强，但还需要先做一个正式、可读、可测试的代码级修复方案。

3. **不要继续调参数。**

   当前问题不是参数优化，而是 strategy identity。

4. **不要继续 allocator 研究。**

   在底层腿本身都没有统一身份之前，allocator 结果没有可靠意义。

5. **不要用 P3-7A 的负收益淘汰任何策略。**

   它是 reset-window production diagnostic，不是原策略 edge audit。

6. **PR #24 暂时不要 merge。**

7. **PR #25 暂时保持 open。**

---

# 十五、推荐的恢复方案

目标不是：

> “回到旧代码。”

而是：

> **恢复被验证过的研究经济语义，同时保留后来真正必要的安全工程。**

## R1 — 冻结当前现场

当前不再修改 production。

保存三个独立身份：

- Research strategy
- Current production
- Experimental counterfactual

以后禁止把三者结果混写。

## R2 — 建立四条策略的正式 Strategy Identity

### BTC

基准对象：

`backtest_detector_v2`
→ `build_our_weeks`
→ `run_neutral_lockdown`

冻结：

- decision semantics；
- width unit；
- grid geometry；
- stop boundary；
- lockdown；
- session；
- recovery；
- fees/funding。

BTC 目前进度最高。

### ETH

重新绑定：

`cross+stable + pos10<=.90`

明确把后来：

`rng72<=.06`

标记为独立 candidate，而不是原 ETH。

### SOL

至少分成：

**SOL-V1 frozen**

年度 WF C7 + DVOL_NO_SC

和

**SOL-V2 current**

causal as-of held-out validation + positive validation edge。

二者不能再共用“SOL_GRID”一个名字。

### Trend

冻结：

D20 / MA200 / D5 / 2ATR / 1% risk。

2x leverage cap 作为 safety overlay 单独标识。

---

# 十六、BTC 的下一步已经非常明确

BTC 不再需要继续跑 exploratory replay。

证据已经足够进入：

**代码修复设计阶段**

但不是直接修改。

最安全的设计不是把：

`build_range_weekly_grid()`

全局从 `/2` 改成不 `/2`。

因为 ETH/SOL 也调用相同 builder，直接改全局函数可能再次把另外两条策略一起改变。

更安全的设计应该是显式区分单位，例如：

`half_width_pct`

与：

`total_width_pct`

然后 BTC strategy adapter 明确转换：

`total_width_pct = 2 × research_half_width_pct`

这样可以：

- 保留 builder 的 total-width contract；
- 恢复 BTC B0 generator 的半宽经济语义；
- 不偷偷改变 ETH/SOL；
- risk budget / GridLeg / disaster stop 接收同一个明确 total width；
- 用 invariant test 防止未来再次出现 `/2` 漂移。

这应该成为后续第一个真正的 production correction 候选。

---

# 十七、恢复后的验证顺序

BTC 代码修复候选完成后，只需要：

1. static invariant test：
   `rng72=4%`
   → BTC band 必须约 `anchor ±4%`

2. disaster invariant：
   stop 必须在该 band 外再 6%

3. admission sentinel：
   继续保持原来的 189/189

4. 一次 continuous 2023–2026 replay

5. 一次 2026 integrated replay

然后停止。

不进行 width scan。

不进行参数优化。

不因为 +52.79 就继续找更高收益。

验证目标只有：

> **实现是否回到了 frozen research object。**

---

# 十八、最终责任判断

## 可以明确确认

**BTC 关键 width 漂移不是最近 execution safety hardening 才产生。**

它至少在 8/28 Git root 中已经存在。

**8/20 Codex 没有识别这个问题。**

虽然它做了大量其他正确修复。

**8/28 Codex 的第二轮整改确实越过了“审计修复”边界。**

ETH 新 gate、SOL 新 validation gate/method、stale gate、risk budgets 都改变了策略行为。

这也是“审计者同时负责执行”模式的核心问题：

> 它会倾向于看到一个风险就直接设计解决方案并提交，而没有先问：
>
> **这还是不是原来被验证的策略？**

## 不能确认

目前无法证明是谁最早引入 BTC total-width production 语义。

因为 Git 仓库的 `e80c45` 是 sanitized root，之前的真实提交历史没有保留在这个 Git lineage 中。

8/20 文档没有记录 width 修改，因此不能把这个问题直接归给 8/20 Codex。

我们只能确认：

> 8/13 B0 generator 与 8/28 snapshot production 已经不等价。

---

# 十九、总体评级

## BTC

**状态：P0 / HIGH CONFIDENCE SEMANTIC DRIFT**

最值得优先恢复。

不是重新研究 BTC，而是恢复已存在的 research semantics。

## ETH

**状态：P1 / STRATEGY IDENTITY CONTAMINATED**

原冻结策略和后加 range gate 必须拆开。

## SOL

**状态：P1 / METHOD VERSION SPLIT REQUIRED**

当前 SOL 已经不是原 frozen model，应作为 V2。

## Trend

**状态：P2 / CORE SEMANTICS MOSTLY RESTORED**

D5 等修复应该保留；主要待查 sizing overlay 和 execution parity。

## Allocator

**状态：HOLD**

底层策略身份未恢复前，不继续研究。

---

# 二十、最终建议

项目现在不应该“继续优化”。

应该进入：

**STRATEGY RESTORATION**

而不是：

**STRATEGY TUNING**

第一优先级：

> BTC B0 generator identity → production explicit-width correction

第二优先级：

> ETH 原冻结 gate 与新增 range gate 分离

第三优先级：

> SOL V1 / V2 拆分

第四优先级：

> 三条恢复后的 strategy legs 分别 continuous 验证

最后才重新讨论：

> FCFS / allocator / 多币组合。

当前最重要的积极信号是：

**BTC 的 edge 并没有因为 current production -4.48% 就被否定。**

相反，我们已经找到一个具体、可解释、代码级、经济影响巨大的 research→production 语义差异；恢复该语义后，同一 current engine 在 2023–2026 从 `-4.48%` 翻转到 `+52.79%`，四个年份全部为正。

这不是最终 production approval。

但它已经足够说明：

> **当前真正应该做的不是找新策略，而是先把原来那个被验证过的策略正确地搬回 production。**

---

# 主要证据索引

- `docs/BTC_RANGE_GRID_STRATEGY.md`
- `docs/STRATEGY_RESEARCH_20260813.md`
- `docs/FINAL_STRATEGY_CONCLUSION.md`
- `docs/ETH_OPTIMIZATION_20260815.md`
- `docs/SOL_FINAL_CANDIDATE_20260815.md`
- `docs/FINAL_LIVE_PLAN_20260816.md`
- `docs/PROJECT_HANDOFF_20260819.md`
- `docs/CODEX_REVIEW_FIXES_BACKTEST_20260820.md`
- `live_trading/signals.py`
- `live_trading/sol_model.py`
- `live_trading/engine.py`
- `live_trading/risk_budget.py`
- `weekend_grid_bot/grid.py`
- `scripts/grid_engine_variants.py`
- `scripts/backtest_fleet_ab.py`

关键 commits：

- `e80c45fa0b0350bd813df90a0c2be66a76c5e2fe` — sanitized root
- `bee971a0bec5babda0e2e4dedd7802fda873938e` — SOL causal as-of training
- `e0af686ff602c9bf1e3fbca41ccbad429eff0fe3` — ETH causal semantic ranks
- `bbda53417b2e751d548d35d8adaabc31fba7c9d1` — SOL positive validation edge gate
- `bd64027f9c2cbc10ee4e371b5b849067bae3c60b` — ETH range admission gate
- `8ed6f98d5220e957f32725f944d223785373588d` — stale grid signal expiry
- `1d6e51c229a94ef63c67cb151da11ab8528da828` — explicit position risk budgets
- `80da10c84758acb92f4b63552f360ef9d13c83ef` — end of 8/28 remediation sequence
- `a437f434e4ad5063c9060ce9116e2964e2ead2a5` — execution safety hardening
