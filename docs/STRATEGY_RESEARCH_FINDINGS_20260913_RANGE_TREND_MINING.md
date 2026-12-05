# Strategy Research Findings 2026-09-13 — Range vs Trend Labelling and What Actually Separates Them

**Verdict: the hindsight range label is real and separates per-trade P&L by 2-3x,
and trailing volatility predicts it with AUC 0.79-0.84. But for BTC, once
volatility is controlled for, nothing else separates the classes.** That last
measurement explains why every extra detector filter in the ledger cut more good
weeks than bad ones.

This is the owner-directed line: label which historical segments are range and
which are trend, then find the commonalities and differences between them. The
labelling follows the repository's own oracle definition rather than inventing one.

---

## 1. The label (repository's own oracle definition)

From `scripts/backtest_oracle_weekly.py`:

- a **day** is range if `7d efficiency ratio < 0.30` **and** `7d high-low range ∈ [2 %, 8 %]`;
- a **week** is range if **≥ 4 of its 7 days** are range days;
- weeks are anchored to **Monday 00:00 Asia/Shanghai**, the BTC weekly decision instant.

| | weeks | range weeks | share |
| --- | ---: | ---: | ---: |
| BTC | 397 | **52** | **13.1 %** |
| ETH | 397 | **21** | **5.3 %** |
| SOL | — | — | **not computable**: `candles` has no perp `SOLUSDT` daily row (only spot daily and perp 1m) |

BTC range share by year swings hard: 2021 **1.9 %**, 2022 5.8 %, **2023 30.8 %**,
2024 5.7 %, 2025 19.2 %, 2026 25.8 %. Range weeks average `+0.33 %` weekly return
against `+1.16 %` for the rest, and a 7-day range of 6.1 % against 13.4 %.

## 2. What separates the classes: volatility level, and almost nothing else

Features were built **only from information available at the decision instant**
(UTC daily bars strictly before the decision Sunday 16:00 UTC). Univariate AUC
against the label, sign-adjusted to "higher = more range-like":

| feature | BTC AUC | ETH AUC |
| --- | ---: | ---: |
| `rng20` (trailing 20d high-low range) | **0.763** | 0.800 |
| `atr_pct` | 0.758 | **0.858** |
| `vol20` | 0.753 | 0.770 |
| `rng5` / `rng3` | 0.754 / 0.753 | 0.767 / 0.820 |
| `range_persist` (10d share with 7d range < 8 %) | 0.693 | 0.784 |
| `er3` / `er10` | 0.643 / ~0.55 | 0.62 / 0.68 |
| `adx14` | ~0.52 | ~0.55 |

**The ranking is dominated by volatility level.** A rank-composite of the whole
volatility family scores **AUC 0.786 (BTC)** and **0.837 (ETH)**.

### Holding volatility fixed

Restricting to the middle of the volatility distribution (where a grid could
plausibly deploy) and removing the volatility composite leaves, for BTC:

| feature | residual AUC | positives |
| --- | ---: | ---: |
| `rng_ratio`, `er3`, `ret20`, `er10`, `er_ratio` | 0.587 / 0.414 / 0.570 / 0.570 / 0.434 | **23 range weeks** |

**Every residual AUC is 0.57-0.59.** On 23 positives that is indistinguishable
from noise. For BTC there is **no non-volatility signal** in this feature set.

ETH appears to show residual signal (`er10` 0.724, `er7` 0.703,
`range_persist` 0.703) but those rest on **7 in-band positives**, so they are
recorded as a candidate requiring more data, not as a finding.

### A walk-forward classifier does not rescue it

An annual walk-forward HGB on the weekly label returns `nan` AUC in most years:
the positive class is 1-16 weeks per test year. **The label is too rare for a
weekly ML classifier to be estimated**, which is itself part of why the causal
detector is imprecise.

## 3. The label does separate P&L — with a caveat that must be stated

BTC grid legs from the two baseline replays, joined to the label:

| window | label | legs | total | mean | hit | **disasters** |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | range | 4 | **+37.42** | **+2.528 %** | 100 % | **0** |
| 2020-2022 | not-range | 27 | **−188.10** | −1.903 % | 48.1 % | **9** |
| 2023-2026 | range | 13 | +131.44 | **+1.705 %** | 84.6 % | **0** |
| 2023-2026 | not-range | 42 | +143.13 | +0.525 % | 59.5 % | **3** |

- Range weeks earn **2-3x more per trade** and hit far more often.
- **All 12 disasters across both windows occurred in label-not-range weeks; 0 of 17 range weeks hit one.**
- Over 2020-2022, trading only label-range weeks would have turned the BTC grid's
  **−150.69 into +37.42** — the entire loss pool.

**The caveat, stated because it materially limits the claim:** the label requires
the week's *own realised* 7-day range to be ≤ 8 %. A week in which price escaped
the band has a large realised range **by construction**, so it cannot be labelled
range. The 0-of-17 disaster result is therefore **partly definitional, not purely
predictive**. The label is a legitimate target to *aim at*, but it cannot be cited
as evidence that a causal filter will avoid disasters.

## 4. Where the strategy actually deploys (2023-2026 BTC)

| | weeks | share |
| --- | ---: | ---: |
| Total | 188 | — |
| Hindsight range | **37** | 19.7 % |
| Weeks the BTC grid ran | **55** | 29.3 % |
| Deployed **and** range | 13 | — |
| Deployed but **not** range | **42** | — |
| Range but **not** deployed | **24** | — |

Deployment precision against the label is **13/55 = 24 %**; recall is **13/37 = 35 %**.
By volatility quintile, the strategy over-deploys where range is rare:

| volatility quintile | weeks | range share | deployed share |
| --- | ---: | ---: | ---: |
| 0 (lowest) | 38 | **31.6 %** | 34.2 % |
| 1 | 37 | 27.0 % | **54.1 %** |
| 2 | 38 | 26.3 % | 34.2 % |
| 3 | 37 | **8.1 %** | **21.6 %** |
| 4 (highest) | 38 | 5.3 % | 2.6 % |

Quintile 3 deploys **2.7x more often than its range share justifies**; quintile 1
deploys 2x its range share. Those are locatable, quantified mis-deployments.

## 5. Why this matters for the owner's objective

- The **disaster tail is what drives the drawdown**, and the label localises it
  entirely to not-range weeks (12 of 12). Whether a *causal* proxy can capture
  that is the open question, and §3's caveat means it cannot be assumed.
- The **only** measured causal signal is volatility level (AUC 0.79-0.84), and the
  BTC rule already uses a volatility band (`0.03 <= rng72 <= 0.06`). So the
  remaining headroom is in **band placement and deployment rate**, not in new
  features — for BTC.
- ETH is the one place with a possible residual signal (`er7`/`er10`/`range_persist`,
  residual AUC ~0.70), but it needs more positives before it can be trusted.

## 6. Why this is not simply a re-run of the refuted detector rows

The ledger refutes richer detector variants with the note *"Every extra filter
cuts more good weeks than bad ones."* §2 now gives the **mechanism** for that
result: conditional on volatility, BTC has no residual signal to filter on, so any
added filter can only remove weeks at random with respect to the label. That is a
measurement the earlier rows did not contain, and it is why this line is recorded
as an explanation rather than a fresh attempt.

## 7. Next step (not yet run)

A frozen single-variable experiment on **deployment rate in the high-volatility
region** — quintile 1 and quintile 3 are the two locatable over-deployments — with
the refutation gate set so that a filter which removes more winning weeks than
losing weeks is rejected. Note the honest tension: quintile 3 holds only 5
non-range deployments, so the first-order prize is small; the larger question is
whether disasters can be filtered at all without the definitional advantage.

## 8. Evidence and reversal

Local-only under `.local-evidence/range-mining/`:
`build_label.py` (label), `mine.py` (univariate AUC + walk-forward),
`residual.py` (§2 conditional), `deployment_region.py` (§4), `label_vs_pnl.py` (§3).
Derived pickles: `weekly-<SYM>.pkl`, `features-<SYM>.pkl`.

```bash
python .local-evidence/range-mining/build_label.py
python .local-evidence/range-mining/mine.py
python .local-evidence/range-mining/residual.py
python .local-evidence/range-mining/deployment_region.py
python .local-evidence/range-mining/label_vs_pnl.py
```
