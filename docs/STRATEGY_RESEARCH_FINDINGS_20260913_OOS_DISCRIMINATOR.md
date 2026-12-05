# Strategy Research Findings 2026-09-13 — Out-of-Sample Test of the Range Discriminator (E5)

**Verdict: INCONCLUSIVE by the pre-registered stop condition.** The volatility
relationship **does transfer** to an unused period with a near-identical effect
size (AUC 0.760 out-of-sample against 0.778 in development, permutation
p = 0.005), but the out-of-sample period holds only **9 range weeks** against a
frozen minimum of 15, and the frozen rule itself is too loose to be usable.

This is the first test in this session run on data that had not been inspected
when the rule was written.

---

## 1. Why the test had to be a discriminator test

Three sessions of work have run on `2020-01..2026-08`, which is `DEVELOPMENT_REUSE`
throughout. Longer history is the only route to a holdout, and for the *strategy*
it does not exist:

| input a replay needs | earliest in `data/market.db` |
| --- | --- |
| `candles` perp 1m (execution / risk bars) | 2020-01-01 |
| `funding` | 2020-01-01 |
| `dvol` | 2021-06-01 |
| `candles` **spot** 1d | **2017-08-17** |

Binance perpetuals launched 2019-09 and Deribit DVOL starts 2021-06, so no amount
of fetching produces perp execution, funding or DVOL before those dates. **A
strategy-level replay on 2017-2019 is impossible.** What can be tested back to 2017
is the discriminator, on spot daily price. That is what E5 tests — not the strategy,
not the grid, not P&L.

## 2. The frozen rule

Written in `E5-oos/FREEZE.md` before the period was inspected:

> **R:** predict range week when the volatility composite (mean rank-percentile of
> `vol5/10/20/60`, `atr_pct`, `rng3/5/7/10/14/20` at the decision instant) is below
> the **expanding median** of that composite over all prior weeks.

No fitted parameter — the threshold is the expanding median, so the rule cannot be
tuned to either period. The direction (low volatility ⇒ range) was established on
2020-2026 beforehand.

## 3. Result

| | **out-of-sample 2017-2019** | development 2020-2026 |
| --- | ---: | ---: |
| weeks | 85 | 344 |
| range weeks | **9 (10.6 %)** | 47 (13.7 %) |
| AUC of volatility composite vs label | **0.2398 → 0.760 inverted** | 0.2216 → **0.778 inverted** |
| permutation p | **0.0050** | < 0.0001 |
| AUC standard error / 95 % CI (raw) | 0.102 / [0.039, 0.440] | 0.045 / [0.133, 0.311] |
| rule R: predicted range | 65 of 85 | 247 of 344 |
| rule R: precision / base rate | **0.138 / 0.106** | 0.186 / 0.137 |
| rule R: recall | 1.000 | 0.979 |

**The relationship transfers.** The effect size is near-identical across a period
with a different volatility regime, and it is significant even at n = 9.

## 4. Why the verdict is nonetheless INCONCLUSIVE, not SUPPORTED

Two frozen conditions fire at once and they disagree:

- "AUC ≥ 0.70 and R's precision clearly above base rate → **SUPPORTED**" — satisfied
  on AUC, marginal on precision (1.30x base rate);
- "fewer than 15 range weeks out-of-sample → **INCONCLUSIVE**" — triggered, 9 < 15.

**The stricter condition governs**, because it exists precisely to stop a small
sample from being over-read, and the 95 % interval on the out-of-sample AUC is wide
([0.56, 0.96]). Reading this as SUPPORTED would be picking the convenient clause.
The ambiguity is my own drafting fault and is recorded rather than resolved in my
favour.

**Independently of the sample-size question, rule R is not usable as a trading
filter**: it labels 65 of 85 weeks as range against a 10.6 % base rate. A rule with
24 % precision and 100 % recall is a restatement of "always deploy".

## 5. What this establishes and what it does not

- It **does** establish that the only causal relationship found for BTC — low
  volatility ⇒ range week — is not an artefact of the 2020-2026 window. That is the
  first evidence in this session from outside the development period.
- It **does not** establish any usable filter, any strategy improvement, or any P&L
  claim. No replay is possible on this period (§1).
- It **does not** establish `VERIFIED_HISTORICAL_OOS` in the protocol's strict
  sense: proving no earlier research ever inspected 2017-2019 would need a lineage
  audit that was not performed. The conservative label is `CROSS_WINDOW_ROBUSTNESS`
  on a period unused *by this session*.
- It says nothing about ETH or SOL (SOL spot starts 2020-09).

## 6. Evidence and reversal

`.local-evidence/range-mining/E5-oos/FREEZE.md` (pre-registration),
`run_oos.py` (rule, permutation test, both periods), `oos.pkl`.

```bash
python .local-evidence/range-mining/E5-oos/run_oos.py
```
