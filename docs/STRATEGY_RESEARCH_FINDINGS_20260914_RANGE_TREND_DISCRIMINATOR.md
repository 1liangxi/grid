# Range/trend discriminator: what the hindsight label separates, and where the gate idea dies — 2026-09-14

**Status:** current for the measurements below. E23 (a daily calm gate) is **refuted before
any replay** by §5. The range/trend discriminator itself closes in §13a as real and not usable.
**§22.1 is the actionable summary and §25.5 is the measured answer** — `risk_per_trade` 0.04,
`leverage` 1, the SOL grid disabled, the ETH gate on, signed funding: 2020-2022
**+138.7901 % / −14.9840 %** and 2023-2026 **+211.5164 % / −13.1127 %**, i.e. all four of the owner's
targets met at one configuration on the owner's own windows. **That result does not survive execution
stress: §25.6 measures the same configuration at +172.91 % / −11.99 % under `moderate_combined` and
+138.02 % / −11.49 % under `severe_combined`, missing the +200 % target by 27 pp and 62 pp.** Evidence
class `DEVELOPMENT_REUSE`; the stress arms are synthetic and not calibrated to the venue.
**§25 is the 2026-09-14 audit response**: it confirms F1–F7, withdraws four claims the audit showed to
be wrong, and records the two defects found while fixing them — including one I introduced. Read
§22.1's box before quoting any number in this document.

**Question.** Label historical sessions range vs trend in hindsight with the repository's
own oracle (`scripts/backtest_oracle_weekly.py`: a day is range when 7d efficiency ratio
< 0.30 and 7d high-low range is in [2 %, 8 %]; a week is range when ≥ 4 of its 7 days
qualify), then mine what separates the two classes using only decision-time information,
to build a causally valid discriminator or otherwise raise edge.

---

## 1. The label separates grid outcomes cleanly, and every disaster is on a trend week

Stored BTC grid legs mapped to their China-Monday week and joined to the hindsight label
(`E22-discriminator/grid_vs_label.py`):

| window | hindsight range weeks | BTC grid legs | on range weeks | USD on range weeks (mean) | USD on trend weeks (mean) | disasters on range / trend |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | 10 / 156 (6.4 %) | 32 | 4 | **+38.70 (+9.67)** | **−185.76 (−6.63)** | **0 / 9** |
| 2023-2026 | 37 / 188 (19.7 %) | 55 | 13 | **+131.44 (+10.11)** | **+143.13 (+3.41)** | **0 / 3** |

- The grid earns about **+10 USD per leg on hindsight range weeks in both windows** — a
  stable, large per-leg edge on the class it is supposed to want.
- **All 12 disaster stops across both windows sit on trend weeks. None on a range week.**
- In 2020-2022 the trend weeks are where the entire window loss lives (−185.76). In
  2023-2026 the trend weeks are *profitable* (+143.13), which is the first sign that the
  usable signal is not "range vs trend" but something era-dependent underneath it.

## 2. Why every earlier threshold rule failed: the base rate is not stationary

The share of weeks the hindsight label calls range **doubles or worse** between the two
windows: BTC 6.4 % → 19.7 %, ETH 1.3 % → 9.6 %. A fixed cut on any feature is therefore a
different quantile in each era. This is the mechanism behind the ledger's
`btc-grid-loss-pool-is-locatable-in-an-rng72-sub-band` (a sub-band of the admitted
volatility range loses in one window and earns in the other) and behind E6/E7/E8 all
improving 2020-2022 at the cost of 2023-2026. **It is the reason the earlier attempts
failed, stated as required before reopening the line.**

## 3. Cross-era stability screen: the calm family survives, the efficiency-ratio family does not

`E22-discriminator/stability.py` scores every decision-time feature against the label
**separately in each era** and keeps only features whose sign agrees. Sample: 392 weeks per
symbol (156 in 2020-2022, 188 in 2023-2026).

Stable, same sign in both eras (AUC **< 0.5 means low values predict a range week**):

| feature | BTC AUC 2020-2022 | BTC AUC 2023-2026 | ETH AUC 2020-2022 | ETH AUC 2023-2026 |
| --- | ---: | ---: | ---: | ---: |
| `rng7` | 0.1699 | 0.3481 | 0.1851 | 0.3127 |
| `rng3` | 0.2534 | 0.3263 | 0.0617 | 0.2533 |
| `vol20` | 0.1370 | 0.3803 | 0.0942 | 0.3199 |
| `atr_pct` | 0.1356 | 0.3617 | 0.0714 | 0.2297 |
| `range_persist` | 0.8003 | 0.5852 | 0.7175 | 0.7348 |
| `z200` (`dist_ma200` ÷ `vol20`·√(200/3)) | — | — | 0.4026 | 0.4062 |

Sign-**flipping**, therefore unusable as a direction, listed so they are not retried:

| feature | BTC A | BTC B | ETH A | ETH B |
| --- | ---: | ---: | ---: | ---: |
| `er7` | 0.3363 | 0.4283 | **0.2987** | **0.5542** |
| `er10` | — | — | **0.3084** | **0.5627** |
| `er3` | 0.3914 | 0.3483 | **0.6591** | **0.4154** |
| `vol_ratio` (vol5/vol20) | 0.5500 | 0.4285 | 0.5877 | 0.3657 |
| `ret5` / `ret10` | 0.4336 / 0.4205 | 0.5803 / 0.5701 | — | — |
| `rng_ratio` (rng5/rng20) | 0.6082 | 0.4425 | 0.6104 | 0.4533 |

Two conclusions, both specific:

1. **The stable signal is calmness persistence**, not direction: low recent range and low
   recent realised volatility predict a range week, in both eras, for both symbols. That is
   a mechanically sensible result — a range week is by definition a calm week, and calm
   clusters.
2. **The efficiency-ratio family is exactly the wrong family to build on**, and it is the
   one the failed rules used. For ETH, `er3`/`er7`/`er10` flip sign between eras; for BTC
   the whole ER family is weak (|AUC − 0.5| between 0.03 and 0.11, the weakest of any
   stable feature). The ledger's note that `pw_er` gives 0.6212 in one window and 0.2692 in
   the other is the same phenomenon seen from the disaster side.

## 4. Headroom, measured causally rather than with hindsight

`E22-discriminator/headroom.py` asks the reachable question: at the **same selection rate
the grid already achieves**, how much better can a *causal* score rank weeks?

| window | grid's own rule | causal `atr_pct` (low = range) | causal `vol20` (low = range) | causal `range_persist` |
| --- | --- | --- | --- | --- |
| 2020-2022 (156 weeks, 32 legs, rate 20.5 %) | precision **12.5 %**, recall **40.0 %** | precision **25.0 %**, recall **80.0 %**, offline gain **+104.91 USD** | 25.0 % / 80.0 %, **+89.83 USD** | 21.9 % / 70.0 %, +56.74 USD |
| 2023-2026 (188 weeks, 55 legs, rate 29.3 %) | precision **23.6 %**, recall **35.1 %** | 29.1 % / 43.2 %, **−177.80 USD** | 29.1 % / 43.2 %, −239.04 USD | 27.3 % / 40.5 %, −223.72 USD |

In 2020-2022 a single causal feature roughly **doubles both precision and recall** against
the grid's own admission rule and captures roughly **half** of the perfect-foresight bound
(−185.76 USD, i.e. the whole window loss). In 2023-2026 the same intervention has the
**opposite sign**, because the trend-labelled weeks are profitable there.

So the discriminating signal is real and large; what is era-dependent is the *payoff* to
acting on it. That is the same shape as every previous failure, and it is why the only
version worth running is one that is self-disabling.

## 5. REFUTED before any replay: a daily calm gate cannot reach the losses

`E23-calm-gate/preflight.py` builds the expanding-percentile gate for `vol20`, `atr_pct`
and `rng7` (the E16 construction, on new features) and measures the gated-day share by
year and the overlap with actual BTC grid open-days. No replay is spent.

| feature | quantile | gated days | 2020-2022 legs gated | USD dropped (gain if positive) | 2020-2022 disasters gated |
| --- | ---: | ---: | ---: | ---: | ---: |
| `vol20` | 0.50 | 797 | 6 / 31 (19.4 %) | +38.19 | **0 of 9** |
| `vol20` | 2/3 | 467 | 3 / 31 (9.7 %) | +19.38 | **0 of 9** |
| `atr_pct` | 0.50 | 851 | 6 / 31 (19.4 %) | **−40.32** | 2 of 9 |
| `atr_pct` | 2/3 | 471 | 2 / 31 (6.5 %) | +30.05 | **0 of 9** |
| `rng7` | 0.50 … 0.80 | 244–965 | **0 / 31** | 0.00 | **0 of 9** |

Three findings:

1. **A gate on `rng7` fires on zero grid legs, at every threshold.** `rng7` is the variable
   the BTC admission rule already conditions on (`0.03 <= rng72 <= 0.06`), so weeks that
   deploy are by construction in a narrow band of it. Generalisable: *you cannot gate a
   rule on the variable the rule already uses, because the rule's own output is not
   distributed over that variable's range.*
2. **No volatility gate at any threshold tested gates a single 2020-2022 disaster.** The
   best is `atr_pct` at q = 0.50, which reaches 2 of 9 while *losing* 40.32 USD by dropping
   profitable legs.
3. The reason is arithmetic, not bad luck: `headroom.py`'s +104.91 came from a **weekly
   scorer that chooses the calmest ~20 % of weeks**, whereas a daily gate only suppresses a
   deployment when the day before the Monday decision happens to be extreme. These are
   different interventions with different selectivity, and conflating them is how a real
   signal gets used in a form too weak to matter — which is also what happened to E16.

## 6. What survives, and the blocker

The surviving experiment is **replacing the BTC grid's admission decision with a weekly
calm-score**, then testing it on E21's split (train 2020-01..2023-12, validate
2024-01..2026-08) with the score's threshold chosen on train only.

The blocker is concrete and already in the ledger: **`symbols.{BTC,ETH}.grid.entry.*` are
inert config keys and both admission rules are hardcoded**
(`signals.py:104` `deploy = bool(0.03 <= rng72 <= 0.06 and pw_er < 0.45)`). So this cannot
be run through config; it needs a research hook in the worktree that overrides `deploy`
from a precomputed weekly score CSV — the same shape as `ETH_SLOWVOL_GATE`, which is the
only rule in this repository measured to improve one window at zero cost to the other.

Also worth stating: the score must be self-disabling or it repeats the E6/E7/E8 failure.
The `vol20` expanding percentile does partly self-disable (gated share by year 2021 39 %,
2022 23 %, 2023 3 %, 2024 11 %, 2025 4 %), which is the property to preserve.

## 7. Evidence classes

| claim | class |
| --- | --- |
| §1 label-vs-outcome table | `DEVELOPMENT_REUSE`; the label is hindsight and the legs are from stored replays |
| §2 base-rate shift | direct measurement on the label series |
| §3 stability screen | `DEVELOPMENT_REUSE`, in-sample AUC against a hindsight label |
| §4 headroom | `DEVELOPMENT_REUSE`; the causal scores are decision-time but the comparison is in-sample and the USD column is a leg-sum |
| §5 gate refutation | measurement on stored legs, no replay; stronger than §4 because it is arithmetic rather than a score |

Nothing here is `VERIFIED_HISTORICAL_OOS` or `PROSPECTIVE_OOS`. §4's USD column is an
offline leg-sum, which this repository has now measured twice to not transfer (E11
predicted +76.90 and measured +28.35; E16 predicted +5.9 pp and measured −4.75 pp), so it
is a reason to run §6 and nothing more.

---

## 8. The weekly causal form: precision doubles, and the payoff inverts

§5 refuted the **daily** gate. §4's headroom came from a **weekly** decision, so the weekly
form was measured causally — the score for each China-Monday decision uses only data strictly
before that Monday (`E24-weekly-calm/preflight.py`). Admit when the expanding percentile is
**below** `q`, i.e. admit the calm weeks; `q = 0.20` is the closest causal match to §4's
matched-rate experiment.

| window | admitted weeks | precision | recall | legs kept | sum of suppressed legs | disasters suppressed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-2022, `vol20_pct ≤ 0.20` | 31 / 156 (20 %) | **25.8 %** | **80.0 %** | 9 / 32 | **−89.83 → gating would GAIN +89.83** | 6 of 9 |
| 2023-2026, `vol20_pct ≤ 0.20` | 87 / 188 (46 %) | 26.4 % | 62.2 % | 28 / 55 | **+179.52 → gating would LOSE 179.52** | 2 of 3 |

The causal weekly form reproduces §4's precision almost exactly (25.8 % against the grid's
own 12.5 %, base rate 6.4 %), reaches six of the nine 2020-2022 disasters — far better than
the daily form's zero — and then **inverts**. Suppressing the same class of weeks gains
+89.83 in one window and loses 179.52 in the other, with the same construction and the same
direction. `atr_pct_pct` behaves identically (A `q=0.20`: 23.3 % precision, suppressed sum
−58.68; B: suppressed sum +207.17).

This is the fourth independent measurement of the same structural fact, and it is worth
naming precisely: **the discriminator is real and the payoff to acting on it is
era-dependent.** No threshold on this signal can help both windows, and the reason is not
signal quality.

## 9. Why the self-disabling family is closed for BTC grid

The one rule in this repository without that problem is the ETH slow-vol gate, and its
distinguishing property is not that it is causal or adaptive — it is that its firing set is
almost entirely inside the bad era (0.0 % of 2023-2026 days). So the search was inverted:
impose self-disabling as a **hard constraint** first and ask what is left
(`E25-coverage/search.py`).

Constraint: the gate may fire on at most 1 % of 2023-2026 BTC grid legs. Search: 210
feature × quantile × direction combinations. Result: 28 candidates satisfy it, and the best
suppresses **one** of the nine 2020-2022 disasters for +54.14 USD (`vol60` percentile > 0.70
or > 0.75).

The structural reason is measurable and decisive (`E25-coverage/disaster_context.py`):

| window | disaster start | USD | `vol20` | `vol20` expanding percentile |
| --- | --- | ---: | ---: | ---: |
| A | 2020-01-26 | −47.73 | 0.0315 | 0.376 |
| A | 2020-04-26 | −38.84 | 0.0359 | 0.479 |
| A | 2020-08-30 | −12.93 | 0.0201 | 0.103 |
| A | 2020-10-18 | **−51.07** | 0.0123 | **0.022** |
| A | 2020-11-15 | −35.24 | 0.0322 | 0.448 |
| A | 2021-09-05 | −22.41 | 0.0286 | 0.256 |
| A | 2021-09-19 | −39.02 | 0.0345 | 0.465 |
| A | 2021-11-07 | −37.13 | 0.0280 | 0.234 |
| A | 2022-01-16 | −15.64 | 0.0248 | 0.169 |
| B | 2024-02-25 | −35.06 | 0.0166 | 0.085 |
| B | 2024-04-07 | −1.04 | 0.0393 | 0.699 |
| B | 2024-12-15 | −8.76 | 0.0243 | 0.274 |

**Every one of the nine 2020-2022 disasters was entered with `vol20` below the median of its
own expanding history**, and the single worst (−51.07 USD) sits at percentile **0.022**. A
gate that fires only when volatility is in its own extreme tail therefore *cannot* reach
them, which is exactly what E16 measured from the other direction (0 of 9 gated, −4.75 pp).
The self-disabling volatility-gate family is closed for BTC grid for a reason that no
threshold tuning changes.

Note also that this is where BTC and ETH differ, and it explains why the ETH gate works
while its BTC copy does not: ETH's disaster legs sit in the *high* slow-volatility tercile
(E11 removed 3 of 5 ETH disasters with that gate), BTC's sit below the median. The same
construction is not transferable between the two symbols because the disasters live in
opposite volatility regimes.

## 10. The survivor: vol-normalised extension, and the family that failed

Since volatility is the wrong axis, the next family tested was **directionality relative to
volatility** — a directional z-score, the natural reading of "quiet trend" (`E26`). It
flips sign in every form:

| feature | meaning | AUC 2020-2022 | AUC 2023-2026 |
| --- | --- | ---: | ---: |
| `z_net7` | \|7d return\| ÷ (vol20·√7) | 0.6616 | **0.1667** |
| `adx_over_vol` | `er7` ÷ `vol20` | 0.6919 | **0.1282** |
| `er7` | efficiency ratio | 0.6364 | **0.1474** |
| `compress` | `rng7` ÷ (vol20·√7) | 0.6162 | 0.3013 |

The mechanism is visible in the means: 2020-2022 disaster legs were entered **more**
directional than normal legs (`er7` 0.320 vs 0.210), and 2023-2026 disaster legs **less**
(`er7` 0.066 vs 0.251). "Quiet trend" describes one window and the opposite of the other.

What survives is the **scale-free extension** measure, and it is the strongest cross-window
disaster separator found in this session:

| feature | AUC 2020-2022 | AUC 2023-2026 | min \|AUC−0.5\| | mean (disaster / normal) A | mean (disaster / normal) B |
| --- | ---: | ---: | ---: | --- | --- |
| `dist_ma50_z` | 0.7273 | 0.7949 | **0.2273** | 0.768 / 0.067 | 1.338 / 0.328 |
| `dist_ma50` | 0.7121 | 0.8526 | 0.2121 | 0.089 / 0.010 | 0.121 / 0.030 |
| `dist_ma200` | 0.6768 | 0.9744 | 0.1768 | 0.132 / −0.027 | 0.479 / 0.099 |
| `pos20` | 0.5909 | 0.8205 | 0.0909 | 0.591 / 0.490 | 0.803 / 0.532 |
| `dd20` | 0.5909 | 0.7949 | 0.0909 | −0.052 / −0.071 | −0.016 / −0.048 |
| `er20` | 0.4646 | 0.4167 | 0.0354 | 0.204 / 0.218 | 0.250 / 0.208 |

Disaster legs are entered with price far above its 50-day mean **measured in units of its own
volatility**, in both windows. Dividing by `vol20` slightly improves the weaker window's AUC
(0.7121 → 0.7273) while slightly reducing the stronger one's (0.8526 → 0.7949), which is what
a stabilising normalisation should do to a separator.

## 11. E27: registered with a negative prediction

The gate is the upside expanding percentile of `dist_ma50_z` exceeding `q`, with `q` chosen on
`2020-01-01..2023-12-31` alone. Train chose **`q = 0.800`** (12 of 45 legs gated, summed
−184.98, 6 of 9 disasters). The **validate prediction written down before any replay is a
loss of 38.96 USD (−9.74 pp)**: 9 of 41 legs gated with a summed contribution of +38.96.

That is recorded as a negative on purpose. If the replay confirms it, the finding is that a
cross-window-stable **AUC** does not convert into a transferable **threshold** — a
distinction worth having in writing. The exploratory both-window screen did show `q = 0.90`
gaining in both windows (+86.32 A, +5.70 B, 2 of 9 and 2 of 3 disasters), but `q = 0.90` was
not selected on train and switching to it now would be selecting on validate.

Status: registered in `E27-z50-gate/FREEZE.md`; the hook and gate CSV exist and are
smoke-tested; replays not yet run.

---

## 12. The exit side: E17 is refuted before a replay, and the reason is structural

With entry gating closed (§5, §8, §9), the only remaining no-sizing lever on the BTC grid is
the exit, and BTC is the one symbol whose grid has no `early_stop` block while ETH and SOL
do. The mechanism is symbol-generic in the engine (`engine.py:1863-1901`), and `grid_start`
events record the signal's `rng72`, so the trigger can be simulated offline from the same 1h
table the engine reads — including the engine's `limit=100` fetch, which on a ~168-hour
weekly BTC session means the trigger only ever sees the last 100 hours.

### 12a. The ETH parameters do not transfer across session scales

`E17-btc-earlystop/trigger_sim.py`, with ETH's values verbatim (`min_hours 8`,
`range_mult 1.25`, `er_max 0.7`):

| window | legs | trigger fires | disaster legs fired on | winner legs fired on |
| --- | ---: | ---: | ---: | ---: |
| 2020-2022 | 31 | **29** | **9 / 9** | 15 of the 17 positive legs |
| 2023-2026 | 55 | most | — | including the large ones |

It reaches every disaster — and nearly every winner, because `range_mult` compares the
session's realised range against the 7-day `rng72` measured at entry, and on a session that
**is itself seven days long** that comparison is satisfied as soon as the week extends at all.
The mechanism is scale-dependent and BTC's session scale is not ETH's.

### 12b. No parameterisation fixes it, because the trigger is direction-blind

`E17-btc-earlystop/selectivity.py` enumerates 60 `(min_hours, range_mult, er_max)` triples
over the 86 stored legs and reports selectivity: disaster legs fired on, positive legs fired
on, and 2023-2026 legs touched.

| min_h | range_mult | er_max | A disasters | A winners | A losers | B legs touched |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 1.25 | 0.70 | 9 / 9 | 15 | 5 | 43 / 55 |
| 8 | 1.50 | 0.80 | 9 / 9 | 11 | 5 | 35 / 55 |
| 8 | 2.00 | 0.90 | 4 / 9 | 6 | 4 | 12 / 55 |
| 48 | 3.00 (best trade-off seen) | 0.70 | 4 / 9 | 5 | 1 | 14 / 55 |

No row produces the required combination of most disasters, few winners and few 2023-2026
legs. The trade-off is monotone in the wrong direction: every increment of disaster coverage
buys an increment of damage to the other window.

**The mechanistic reason, which is what makes this a closure rather than an untuned
parameter:** the trigger is *direction-blind*. `realised_range` is a high-low span and
`er = |Σ log returns| / Σ|log returns|` is an absolute-value ratio, so neither can tell a
downward break, which runs over a long grid, from an upward break, which the same grid sells
into. On BTC's weekly sessions the same physical event — the week stops being a range — ends
both the winners and the losers, and the only thing separating them is sign. No threshold on
a sign-blind statistic can separate them, which is why the enumeration has no good row rather
than a row that needs finer tuning.

### 12c. What this leaves, and what an exit rule would have to be

Within the constraint that position size may not increase, the measured levers are now:

| line | status |
| --- | --- |
| BTC grid entry gating | closed — §5, §8, §9, and the payoff inverts |
| BTC grid exit via the existing early-stop mechanism | closed — §12a, §12b, direction-blind |
| ETH grid slow-volatility gate | **works** — improves 2020-2022 at zero cost to 2023-2026 |
| cost reduction (zero-fee venue) | works in both windows; a venue question, not a strategy one |
| regime switching, allocator, ablations | refuted or sign-unstable in the ledger |

An exit rule that could work would have to be **direction-aware** — comparing the
deviation's sign against the grid's inventory — and the report does not record inventory, so
that line starts with an instrumentation change rather than a replay. It is recorded as the
next honest step and explicitly **not** claimed as a candidate.

---

## 13. The direction-aware exit is closed too, and the reason is the same non-stationarity

§12c proposed a direction-aware exit as the remaining open line. It needs no instrumentation
after all, because the band is reconstructible: the engine uses width = `rng72` centred on
the price in force at the session start, and `grid_start` records `rng72`. So for every stored
leg the session's excursions on each side can be measured directly from the same 1h table
(`E29-directional-exit/side_asymmetry.py`), with no replay.

Excursions, mean per group:

| window | group | n | `below_exc` | `above_exc` | `below_run` (h) | `above_run` (h) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | winners | 17 | 0.0252 | 0.0199 | 22.9 | 18.5 |
| 2020-2022 | losers | 14 | 0.0211 | **0.0472** | 13.9 | **39.2** |
| 2020-2022 | disasters | 9 | 0.0210 | 0.0410 | 4.8 | 21.6 |
| 2023-2026 | winners | 36 | 0.0189 | 0.0170 | 24.9 | 23.8 |
| 2023-2026 | losers | 19 | **0.0331** | 0.0162 | **47.6** | 32.7 |
| 2023-2026 | disasters | 3 | 0.0452 | 0.0402 | 9.7 | 21.3 |

**The adverse direction flips between the windows.** In 2020-2022 the losing legs are the ones
that broke *above* the band (`above_exc` 0.0472 against 0.0199 for winners — the grid sold
into a rally and was run over on the upside). In 2023-2026 the losing legs are the ones that
broke *below* (`below_exc` 0.0331 against 0.0189). Both are the same physical event — a
sustained move out of the band — with the sign reversed.

Neither direction is selective, and the lift is measured against each window's own base rate
(2020-2022 loses 14 of 31 legs = 45 %; 2023-2026 loses 19 of 55 = 35 %):

| rule | 2020-2022 fires | losers among them | lift | 2023-2026 fires | losers among them | lift |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| closed above the band ≥ 6 h | 20 / 31 | 11 (55 %) | 1.22 | 28 / 55 | 9 (32 %) | 0.92 |
| closed above the band ≥ 12 h | 19 / 31 | 11 (58 %) | 1.29 | 25 / 55 | 8 (32 %) | 0.92 |
| closed below the band ≥ 6 h | 16 / 31 | 6 (38 %) | 0.83 | 29 / 55 | 11 (38 %) | 1.09 |
| closed below the band ≥ 24 h | 9 / 31 | 3 (33 %) | 0.73 | 21 / 55 | 9 (43 %) | 1.24 |

Each direction has lift in one window and is inverted in the other, exactly as every other
rule in this document. The 2020-2022 upside rule catches 7 of 9 disasters but fires on 20 of
31 legs, and the 2023-2026 downside rule fires on 29 of 55.

### 13a. The consolidated closure, and the single root cause

Within the constraint that position size may not increase, the BTC grid risk-management space
is now closed from four independent directions, all measured, none requiring a replay:

| line | closure | where |
| --- | --- | --- |
| entry gating | the causal gates select the wrong legs in 2023-2026 (calm gate drops legs summing +179.52) | §5, §8, §9 |
| exit — existing early stop | direction-blind; fires on 29 of 31 legs including 15 of 17 winners | §12a, §12b |
| exit — direction-aware | the adverse direction flips between windows; each direction's lift is inverted in one of them | §13 |
| volatility-regime gating | all 9 disasters were entered below median volatility, unreachable by a tail-firing gate | §9 |

**One root cause explains all four: the sign of what hurts the BTC grid is not stationary.**
In 2020-2022 the grid was run over on the upside; in 2023-2026 on the downside. Entry gates,
exit triggers and regime gates are all functions of the market's state, and every one of them
encodes a *direction* or a *level* that reverses when the regime does.

The opportunity itself is not in question: with perfect foresight, dropping every losing BTC
grid leg is worth **+377.05 USD (+94.26 pp)** in 2020-2022 and **+182.71 USD (+45.68 pp)** in
2023-2026. What is absent is any causal statistic found so far that identifies those legs in
both windows — and four families have now been tried and closed.

---

## 14. The one statistic that survives all four closures: one-sided excursion

The four closures share a root cause (the sign of what hurts the grid is not stationary), but
they also share a second property that turns out to be avoidable: **every trigger tested used
the session's two-sided span.** `realised_range` is `(max high − min low) / close`, so a week
that oscillates on both sides and returns still scores high — which is exactly why the frozen
early stop fires on winners.

The one-sided excursion removes that:

```
excursion = max( (lower − min low) / (lower · width), (upper_edge − ... ) )
          = max( (lower − min_low) / (lower · width), (max_high − upper) / (upper · width) )
```

i.e. how far price has gone beyond **one** band edge, in units of `width`, ignoring how much it
came back. `E30-one-sided/excursion_rule.py`, on stored legs, no replay:

| window | legs | losing | peak-excursion AUC vs "leg lost money" | losers' peak | winners' peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | 31 | 14 | **0.8361** | 1.616 | 0.931 |
| 2023-2026 | 55 | 19 | **0.7456** | 1.291 | 0.774 |

Same sign, strong in both windows — and the causal rule keeps **lift above 1 in both windows at
every threshold tested**, which nothing else in this line has managed:

| k (exit when running excursion ≥ k·width) | 2020-2022 fires | losers | lift | disasters | 2023-2026 fires | losers | lift | disasters |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.55 | 26 / 31 | 14 (54 %) | 1.19 | 9 / 9 | 40 / 55 | 18 (45 %) | 1.30 | 3 / 3 |
| 0.70 | 23 / 31 | 14 (61 %) | 1.35 | 9 / 9 | 33 / 55 | 16 (48 %) | 1.40 | 3 / 3 |
| **1.00** | **20 / 31** | **12 (60 %)** | **1.33** | **8 / 9** | **19 / 55** | **10 (53 %)** | **1.52** | **3 / 3** |
| 1.50 | 15 / 31 | 11 (73 %) | 1.62 | 8 / 9 | 11 / 55 | 8 (73 %) | 2.11 | 2 / 3 |

Base loss rates are 45 % and 35 %. At `k = 1.00` the trigger fires on **20** of 31 legs where
the frozen span-based early stop fires on **29**, while still reaching 8 of 9 disasters — the
selectivity improvement is the whole point.

**What is NOT claimed:** lift is not profit. Exiting a leg early removes the losers among the
fired set *and* the winners, and inventory is not recorded, so an offline PnL for an early exit
cannot be computed and any such number would be invented. The 2023-2026 column also shows the
risk plainly: the trigger fires on 19 of 55 legs in the window where BTC grid earns +274.57 USD
at session end, so truncating a third of them can easily cost more than it saves.

**E31 is registered to test it** (`E31-one-sided-exit/FREEZE.md`), with `k` chosen by replayed
**train** performance over the three values 0.70 / 1.00 / 1.50 — not by the offline screen,
precisely because the screen cannot see PnL — and a single validate run afterwards. The hook is
in place and smoke-tested, the env var is inert when unset, and if no candidate beats the
reference on train the line is refuted without spending a validate run.

### 14a. …and it is refuted on pre-flight, so the replays were cancelled

Two checks were run after registration, both recorded rather than the freeze quietly amended.

**The lift table survives the engine's real windowing.** E30 accumulated the excursion over the
whole session; the engine calls `fetch_closed_klines(..., limit=100)` and only then filters to
session bars, so the running maximum is over the **last 100 hours** and early bars drop out.
Under the corrected windowing the table is materially unchanged (k=0.55: 26/31 and 40/55;
k=0.70: 23/31 and 33/55; k=1.00: 20/31 and 19/55). The screen was not what failed.

**Lift is not profit, and here the two point opposite ways.** §14 said an offline PnL for an
early exit cannot be computed because inventory is not recorded — true of PnL, but the **sign**
is computable without it: for a leg deviating on side `s`, continuing past the fire time is
adverse exactly when price moves *further* in that direction, and beneficial when it recovers.

| k | 2020-2022 fires / lift | helped | 2023-2026 fires / lift | helped |
| ---: | --- | ---: | --- | ---: |
| 0.70 | 23 / 31, lift 1.35 | 13 (57 %) | 33 / 55, lift 1.40 | 8 (24 %) |
| **1.00** | **20 / 31, lift 1.33** | **11 (55 %)** | **19 / 55, lift 1.52** | **7 (37 %)** |
| 1.50 | 15 / 31, lift 1.62 | 7 (47 %) | 11 / 55, lift 2.11 | 3 (27 %) |

At `k = 1.00` an early exit would have helped only 55 % of fired legs in 2020-2022 and **37 %**
in 2023-2026: roughly two of every three fired legs recovered, so exiting forfeits the recovery
*and* the oscillation income on the way back. The two obvious repairs — measuring the excursion
on closes rather than high/low extremes, and requiring it to be sustained — both leave the later
window below half (33 % and 39 % at `k = 1.00`) and *reduce* the helped-fraction in 2020-2022.

**Verdict: REFUTED, five train replays cancelled.** The one-sided excursion genuinely
identifies, in both windows, which legs are more likely to *end* badly — the strongest
cross-window statistic this line produced. What it cannot do is identify which legs are
**currently past the point of no return**, because at fire time the legs that will recover and
the legs that will not are indistinguishable to the trigger. Acted on as an exit it forfeits
recoveries more often than it avoids losses.

---

## 15. The disaster stop is not too tight, which closes the mirror-image line

§14a's finding — that most breaks recover — has an obvious mirror reading: perhaps the grid is
exiting *too soon already*. `symbols.BTC.grid.disaster_stop = 0.06` is measured from the band
edge and is a wired config key that no recorded experiment has varied (E2 was the separate
`risk_budget.grid_max_stress_loss_pct` and never completed). Widening it is also **not** a
position-size increase: `grid_position_budget` uses `disaster_stop` inside its stress proxy
(`downside = 1 − (1 − width/2)(1 − disaster_stop)`), so a wider stop *raises* the modelled
adverse move and *lowers* the notional cap.

`E32-disaster-stop/stop_width.py` measures all 12 disaster legs against their natural scheduled
session end (weekly scale, start + 168 h):

| window | disaster legs | still outside the band at the scheduled end | max excursion beyond the edge, on closes |
| --- | ---: | ---: | --- |
| 2020-2022 | 9 | **0** | 0.086 to 0.217 |
| 2023-2026 | 3 | **0** | 0.078 to 0.204 |

**Not one disaster leg had price back inside the band a week later**, and most ended *further*
outside (+0.100, +0.144, +0.108, +0.116, +0.188 beyond the edge). A wider stop would have
converted a capped loss into a larger uncapped one, not into a recovered leg. The disaster stop
is doing its job.

That also reconciles §14a cleanly rather than contradicting it: the excursion trigger fires on
legs that will recover (winners) **and** on legs that will not (the 12 disaster legs), and it
cannot tell them apart at fire time. The outcome difference is real — it is the trigger's
information that is missing.

### 15a. The consolidated position on the BTC grid

Six lines are now closed, each by measurement, four of them without spending a replay:

| line | closure |
| --- | --- |
| entry gating | causal gates select the wrong legs in 2023-2026 (calm gate suppresses +179.52 of winners there) |
| volatility-regime gating | all 9 A-window disasters entered below median `vol20`; a tail-firing gate cannot reach them |
| existing early stop | direction-blind; fires on 29 of 31 legs including 15 of 17 winners |
| direction-aware exit | the adverse direction flips between windows |
| one-sided excursion exit | lift > 1 in both windows, but exit helps on only 55 % / 37 % of its own fires |
| widening the disaster stop | 0 of 12 disaster legs recovered within the session; the stop is correct |

**The single sentence that covers all six:** the BTC grid's losing legs are identifiable only
*after* the fact, because what separates a break that recovers from a break that does not is the
subsequent path — and every statistic tested reads the path so far.

---

## 16. The one direction not yet tried: adding trades instead of removing them

All six closures above share a second property beyond the direction problem: **every one of them
removed trades**, and their common failure was that suppressing BTC grid legs destroys more value
than it saves in 2023-2026. A change that *adds* legs is therefore structurally different, and
there is an obvious one that has never been examined.

The grid admits `rng72 ∈ [0.03, 0.06]`. The repository's own oracle calls a week a range week
when its 7-day range is in **[2 %, 8 %]**. So the grid admits only part of its own definition of a
range, and — per the ledger's sub-band row — **all 86 stored legs fell inside `[0.03, 0.06]` with
zero outside**, meaning there is no evidence at all about the region above 0.06. `rng72_max` is a
hardcoded literal, and E4 (which bounded `rng72_min` only) was VOID because
`symbols.*.grid.entry.*` are inert.

`E33-upper-bound/widen2.py` measures every China-Monday decision with a complete forward window,
using the **engine's own** width rule `clip(rng72, 0.02, 0.06)` and its disaster-stop rule (any
close 6 % beyond a band edge within the following 168 h):

| rng72 bucket | n | oracle-range share | breach rate (engine width) |
| --- | ---: | ---: | ---: |
| [0.03, 0.04) | 39 | 30.8 % | **38.5 %** |
| [0.04, 0.05) | 51 | 15.7 % | 27.5 % |
| [0.05, 0.06) | 48 | 18.8 % | 31.2 % |
| **[0.06, 0.07)** | 40 | **20.0 %** | **22.5 %** |
| [0.07, 0.08) | 26 | **3.8 %** | 34.6 % |
| [0.08, 0.10) | 40 | 5.0 % | 47.5 % |

**The breach rate is U-shaped in `rng72`, and the hardcoded cut at 0.06 sits just past the
minimum of the curve.** The mechanism is the width clip: a week with `rng72 = 0.035` deploys a
band of ±1.75 %, about as narrow as the move it just made, which is why the *lowest* bucket
breaches most often (38.5 %).

Under a decision rule fixed **before** the aggregate was read — *the added weeks must be at least
as range-like as the deployed ones and breach no more often* — widening is judged on the **added
set**, which is what the sentence says and what a single change to the admitted band actually
does. The same rule was then applied to the *lower* bound, which is hardcoded too and which only
raising has ever been tested (`btc-rng72-floor-trades-2020-2022-against-2023-2026`, REFUTED as
window-conditional; E4 was VOID because the config key is inert):

| group | n | oracle-range share | breach rate |
| --- | ---: | ---: | ---: |
| deployed today `[0.03, 0.06)` | 138 | 21.0 % | 31.9 % |
| added LOW `[0.02, 0.03)` | 15 | 26.7 % | 26.7 % |
| added HIGH `[0.06, 0.07)` | 40 | 20.0 % | 20.0 % |
| **ADDED SET (union)** | **55** | **21.8 %** ✔ | **21.8 %** ✔ |
| (rejected) `[0.06, 0.08)` | 66 | 13.6 % ✘ | 24.2 % ✔ |

**The combined widening passes both criteria; neither side is trimmed to a sub-bucket.**

> **CORRECTION, 2026-09-14.** Round 12 of this session recorded the *high* extension alone as
> passing, and that was wrong: its oracle-range share is **20.0 % against 21.0 %** deployed, so it
> **fails the range criterion by 1.0 pp** even though it clearly wins on breach. The error was
> applying the rule leniently to 0.07 (letting the breach column dominate) while applying it
> strictly to 0.08, which is inconsistent. Only the **union** passes both criteria, and only the
> **low** side passes both on its own. E33 is therefore re-registered as the combined widening
> `[0.03, 0.06] → [0.02, 0.07]`, and the per-side detail is kept in view so a reader can disagree
> with the union reading rather than having to reconstruct it.

**E33 is registered** (`E33-upper-bound/FREEZE.md`): admission bounds *and* the width-clip ceiling
moved together, `0.03 → 0.02` and `0.06 → 0.07`, through the two existing `BTC_RNG72_MIN` /
`BTC_RNG72_MAX` hooks, reference and candidate on E21's train window, and the validate pair run
only if the candidate wins on train.

**The hooks were verified behaviourally before the replay**, not just by reading source — which
matters because E15's whole batch died on a source-correct hook that raised `NameError` at runtime.
Driving the real `btc_signal` with synthetic 72-hour ranges: baseline admits only 0.035; widened
admits 0.025, 0.035 and 0.065 and rejects 0.085; and the returned `width` equals `rng72` in every
admitting case, so the clip moves with the ceiling. Two facts about `btc_signal` emerged that
**each make a naive synthetic test look like a broken hook**, and they are recorded because a
future attempt would otherwise repeat them: the decision instant must be a **CN Monday 00:00**
(otherwise `_prior_cn_week_er` measures a one-day window and returns `nan`, rejecting everything as
`missing_indicator`), and the daily closes must **zigzag** (a monotone hourly ramp yields an
efficiency ratio of exactly `1.0`, so `pw_er < 0.45` rejects every band).

**Stated limits:** six buckets were examined on this history (and both bounds were moved), so this
is `DEVELOPMENT_REUSE` with `CROSS_WINDOW_ROBUSTNESS` as the ceiling; `breach` is a proxy for the
disaster stop firing and not a PnL measurement; the added band is 55 weeks over seven years. It is
also **not** a position-size increase — each leg is sized by the same budget from the same pool —
though it does increase the number of traded sessions, and that is stated rather than glossed.

### 16a. The proxy itself was calibrated, because the whole rule rests on it

`E33-upper-bound/calibrate_proxy.py` reconstructs the band for all 86 deployed legs from the
**exact `width` recorded in each `grid_start` event** (86/86 match) and compares the simulated
breach with the leg's actual exit reason:

| | actual disaster | actual not |
| --- | ---: | ---: |
| **proxy says breach** | 12 | 12 |
| **proxy says no breach** | **0** | 62 |

**Sensitivity 1.000 — the proxy never missed a disaster — with specificity 0.838**, i.e. it
over-predicts breach by about 2× (27.9 % against 14.0 %). Crucially the **bucket order is
preserved**: proxy 28.0 % / 35.5 % / 20.7 % and actual 8.0 % / 25.8 % / 6.9 % for
`[0.03,0.04)` / `[0.04,0.05)` / `[0.05,0.06)`, both ranking `0.04–0.05` worst and `0.05–0.06`
best — which independently reproduces the ledger's sub-band finding that 8 of the 12 BTC
disasters sit in `0.04–0.05`.

**So the comparison §16 makes is valid and its absolute levels are not.** `20.0 % vs 31.9 %` is a
relative improvement in breach propensity, not a forecast that 20 % of the new legs will stop out.
One incidental finding worth recording: `grid_start` records `rng72` rounded to 4 dp but `width`
unrounded, so any analysis that reconstructs the band from the recorded `rng72` is working with a
slightly wrong width — `clip(recorded_rng72)` matched the engine's width on only 1 of 86 legs.

### 16a-bis. …but the instrument ranks buckets differently on the two populations, which weakens §16

Found while testing a sibling idea, and it is a correction to the paragraph directly above. The
calibration in §16a was computed **per deployed leg**, from that leg's own forward path. **E33's rule
was applied to weeks that never deployed** — those are exactly the added weeks — and the only form of
the instrument available for them is the week-level one. The two populations are not interchangeable:

| in-band bucket | weeks | breach over **all** weeks | legs | **actual** leg disasters | breach over **deployed** weeks only |
| --- | ---: | ---: | ---: | ---: | ---: |
| `[0.03,0.04)` | 39 | **38.5 %** | 26 | 7.7 % | **33.3 %** |
| `[0.04,0.05)` | 51 | 27.5 % | 31 | **25.8 %** | 28.6 % |
| `[0.05,0.06)` | 48 | 31.2 % | 28 | 7.1 % | 16.7 % |

| ranking (worst first) | order |
| --- | --- |
| breach over all weeks | `0.03–0.04`, `0.05–0.06`, `0.04–0.05` |
| **actual leg disasters** | **`0.04–0.05`, `0.03–0.04`, `0.05–0.06`** |
| breach over deployed weeks only | `0.03–0.04`, `0.04–0.05`, `0.05–0.06` |

**Neither proxy ranking reproduces the actual ordering.** `[0.03,0.04)` is the clearest failure:
highest proxy breach on both populations (38.5 % / 33.3 %) but the second-**lowest** actual disaster
rate at 7.7 %. What remains true is that the **leg-level** instrument — the one that was calibrated,
sensitivity 1.000 — does rank correctly (proxy 26.9 % / 35.5 % / 21.4 % against actual 7.7 % /
25.8 % / 7.1 %, both putting `[0.04,0.05)` worst). So the instrument is sound where it was
calibrated and unsound where E33 uses it.

**Consequence for E33, recorded before its replays are read:** criterion (b) of the frozen rule rests
on the unsound form and is therefore **not evidence**; the rule reduces in practice to criterion (a),
whose margin is 0.8 pp; and the **+2.17 pp/year prior is void**. The replays themselves are
unaffected — they measure the change directly and never consult the proxy — so the experiment
continues, with the **train replay now carrying the whole decision rather than merely confirming a
prior**.

**Generalisable lesson:** a proxy calibrated on one population must be re-checked before being
applied to another, and a calibration that reports only aggregate sensitivity and specificity can
hide a ranking failure that appears the moment the population changes.

### 16d. The sibling idea, refuted before a replay

E33's pre-flight produced a by-product it did not use: the lowest admitted bucket breaches most often
**because `width = clip(rng72, 0.02, cap)` gives a narrow week a narrow band**. E33 widens the
*admission* band and does nothing about the narrow bands those weeks still get. So the width-clip
**floor** was tested (`E34-width-floor/floors.py`) — raising it is not a position-size increase,
because a wider band raises the stress proxy's adverse move and therefore *lowers* the notional cap.

| clip floor | breach rate across the admitted band | weeks whose width changes |
| ---: | ---: | ---: |
| 0.020 (current) | 31.9 % | 0 |
| 0.040 | 31.2 % | 39 |
| 0.045 | 30.4 % | 68 |
| 0.050 | 29.7 % | **90 of 138** |

It does fix the bucket the mechanism identified (`[0.03,0.04)` 38.5 % → 30.8 %), and it is refuted
anyway, for three reasons:

1. the gain is **−2.2 pp** across the whole band while changing the geometry of two thirds of all
   deployments, and a wider band spaces the levels further apart so it **earns less per oscillation** —
   which the proxy cannot see and nothing available measures;
2. the ledger's sub-band row records `[0.03,0.04)` as **profitable** (+75.75 USD across both windows,
   2 disasters in 25 legs), so its high breach rate is not translating into losses — it is not a loss
   pool;
3. §16a-bis has since shown the week-level instrument does not reproduce the actual disaster ranking,
   so a −2.2 pp improvement measured with it is not evidence in the first place.

Recorded so the sibling of E33 is not proposed later as a fresh idea.

---

## 17. SOL grid: the one consistently negative leg, and why it is a judgement call

Across the recommended configuration (trend risk 0.04, ETH gate, real funding) **every strategy is
positive in every window except one**:

| window | BTC_grid | BTC_trend | ETH_grid | ETH_trend | SOL_grid | SOL_trend |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | −145.45 | +326.08 | +176.55 | +82.89 | **+3.18** | +87.39 |
| 2023-2026 | +283.57 | +396.66 | +115.67 | +265.71 | **−52.86** | +85.74 |
| validate 2024-2026 | +235.52 | +237.00 | +105.88 | +159.87 | **−58.05** | +13.88 |

`SOL_grid` is the only negative contributor, in two of the three windows. Pooled over those three
reports (`E35-sol-grid/diagnostic.py`):

| | value |
| --- | ---: |
| SOL grid legs | 17 |
| total | **−107.74 USD** |
| mean per leg | **−6.34 USD** |
| winners / losers | 8 / 9 |
| disasters | 5 |
| disaster legs | −124.15 (mean −24.83) |
| early-stop legs | −28.68 (mean −14.34) |
| **session-end legs** | **+45.10 (mean +4.51)** |

**The mechanism is the same one that runs through this whole document: the grid earns when it is left
alone and loses in its stop-outs.** SOL grid's stop-outs are 7 of 17 legs and −152.83 USD; its ten
session-end legs earn +45.10. And its disaster rate is twice BTC's — **5 of 17 legs (29 %) against 12
of 86 (14 %)** — so SOL's ML entry model (`ml_calm`) picks weeks that break out roughly twice as
often. SOL's *trend* leg, which uses the same Donchian signal as the other coins, is positive in all
three windows.

**Why this is recorded as a judgement call and not as a validated change.** The ledger already
refuted the per-coin ablation (`no-single-coin-grid-ablation-improves-both-target-windows`), and the
reason that attempt failed is worth stating: it judged the ablation on window *totals* under the
**baseline** configuration (risk 0.01, no gate) and on two windows, without asking whether the
per-leg evidence was consistent. On the recommended configuration and with a third window the
per-leg evidence *is* consistent — 9 losers to 8 winners, mean −6.34, the loss concentrated in
stop-outs — so the line deserves reopening.

**But there is no clean test available for it.** The train window `2020-01..2023-12` contains only 5
SOL grid legs, and the window where the loss is largest (validate, 2024-2026) is the same window in
which it was observed. Disabling SOL grid therefore improves 2023-2026 by about +53 USD (+13.3 pp)
and validate by about +58 USD, at a cost of −3.18 USD (−0.8 pp) in 2020-2022 — and it would remove 2
of 6 disasters in each of the later windows, which is a genuine drawdown improvement — but that is an
**outcome-fitted choice on 17 legs**, evidence class `DEVELOPMENT_REUSE`, and it is put to the owner
as a decision rather than adopted.

> **Corrected by §23e, which measured it: the disaster count does fall 6 → 4, but the drawdown gets
> 0.013 pp *worse*, not better.** The disasters are not the maximum drawdown — the deeper equity
> trough on that window is formed elsewhere in the path — so the ablation is a return lever only. §23e
> also finds that three-quarters of what it is worth is the trend legs the SOL grid stops preempting,
> not its own P&L, which is why a leg worth −17.62 USD is worth +17.16 pp to remove.

The two implementable options, both of which stay inside the constraint that position size may not
increase: leave SOL grid running, or stop running SOL grid. A middle option — reducing SOL grid's
risk without touching the other coins — is not available, because
`risk_budget.grid_max_stress_loss_pct` is a single global key rather than a per-symbol one.

### 17a. The SOL grid's sign is a property of the window, not of the configuration

§17's −107.74 USD is a pool of three arms. `E38-grid-leverage/sol_audit.py` pools instead **every**
stored report that ran a SOL grid — 69 arms — which turns "it lost in the two windows where I looked"
into a statement about the leg's behaviour across the whole measured period:

| window | arms | SOL grid legs | total USD | disasters | arms negative |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2020-01-01..2023-01-01 | 30 | 60 | **+157.82** | 30 | **0 of 30** |
| 2020-01-01..2024-01-01 | 6 | 18 | **+46.96** | 6 | **0 of 6** |
| 2020-01-01..2024-12-31 | 8 | 70 | −467.77 | 23 | 8 of 8 |
| 2023-01-01..2026-08-16 | 22 | 176 | −1103.49 | 44 | **22 of 22** |
| 2024-01-01..2026-08-16 | 3 | 21 | −154.80 | 6 | 3 of 3 |

**Every arm whose window ends in early 2024 or earlier is positive; every arm whose window runs past
it is negative** — 36 of 36 against 33 of 33. The arms are not independent samples (they share market
paths, and many are the same legs under different configs), so this is not 69 observations; the
independent axis is the window, and there are two of those. But it does establish the thing §17 could
not: the sign flip is **not** an artifact of one configuration, and the loss is not concentrated in a
single window's arms that happened to be tried.

Per arm the magnitudes are asymmetric by an order of magnitude: **+5.26 USD** per arm in 2020-2022
against **−50.16 USD** per arm in 2023-2026. So the ablation's cost where the leg wins is small and its
gain where the leg loses is large — which is why it is worth doing, and why the decision is still a
judgement about which regime the account is in rather than a solved question (§23e measures what it is
worth at the candidate configuration, and records that only a quarter of it is the legs themselves).

---

## 18. The one working rule is deployable after all — the blocker was a miscount

The ETH slow-volatility gate is the only rule in this repository measured to improve 2020-2022 at
zero cost to 2023-2026. The ledger records it as **research-hook-only**, because it "needs a
multi-year expanding history the signal path cannot supply" — the path fetches hourly bars, and 5000
hourly bars is ~208 days.

**That reasoning missed a cap.** `LiveDataGuard.fetch_klines` clamps `limit` to **1500 for every
interval** (`data_guard.py:61-63`), and 1500 **daily** bars is about **4.1 years** — so a daily series
*is* reachable from the signal path, which hourly bars are not. That much stands.

> **Corrected 2026-09-14: 1500 closes is not enough, and this section previously said it was.** The
> gate ranks **1500 volatility observations**, not 1500 prices: `build_gate.py:49-50` computes
> `close.pct_change().rolling(90).std()` and then takes `rolling(1500)` of *that*. A full window
> therefore needs **90 + 1500 = 1590 consecutive closes**, and one call of `limit=1500` yields only
> **1410** volatility values. The gate does not fail — it silently computes a shorter percentile.
> Measured on the same ETHUSDT daily series `build_gate.py` uses, changing nothing but the visible
> history (`E41-audit-response/gate_warmup.py`): **15 of 3073 defined days flip their flag (0.49 %)**,
> every one of them from ungated to gated. A shorter window at a fixed 2/3 quantile gates *more*.
> **So "one `fetch_closed_klines(symbol, "1d", limit=1500)` call reproduces E36" is withdrawn.** The
> repair is a specification change, not a constant: either supply ≥1590 closes (pagination, or a
> persisted daily history) or redefine the gate as a 1500-**price** window and regenerate the CSV —
> and either way it needs its own day-by-day equivalence check against the signal entry point, plus a
> combination replay, because 15 days of extra gating is a path change. This does not yet show that
> those 15 days changed any order or any return; that is what the equivalence run is for.

`E36-gate-deployable/trailing.py` compares the production expanding form against a trailing-1500
form:

| statistic | value |
| --- | ---: |
| scored days | 3282 |
| day-by-day agreement | **95.34 %** |
| days the expanding form fires and trailing does not | **0** |
| days trailing fires and expanding does not | 153 |
| 2020-2022 ETH grid legs gated | **13 of 35, by both** |
| 2023-2026 ETH grid legs gated | 0 of 34, by both |
| legs where the two forms disagree | **0, either window** |

Gated-day share by year, expanding / trailing: 2020 24.6/24.6, 2021 44.9/44.9, 2022 10.1/**18.9**,
2023 0.0/0.0, 2024 0.0/0.0, 2025 6.3/**24.9**, 2026 0.0/**23.8**.

**On the legs that carry the E11 result the two estimators are indistinguishable**, and the trailing
form never fires less. Two honest qualifications: in 2023-2026 *neither* form gates an ETH grid leg
in the ungated replay, so that window's agreement is trivially zero and carries no information; and
the trailing form fires substantially more in 2025-2026 because a bounded window keeps 2022's
volatility inside its history for longer. Those extra days had no ETH grid open-day to land on *in
the ungated run* — but a gated replay has a different equity path and the allocator sequences
differently, so they could land on one there.

**E36 is registered** (`E36-gate-deployable/FREEZE.md`) to measure exactly that: both gate CSVs on
both target windows, with the expanding arms doubling as a reproduction check against the stored E11
reports, a 1 pp tolerance on the 2020-2022 improvement, and **bit-identity required on 2023-2026**.
If it holds, the single best-measured rule in this repository becomes a deployable change rather than
a research hook — which is the difference between a finding and a result.

**E36's first arm has landed and the A window is bit-identical:**

| arm | return | max DD | fills | disasters | legs | ETH grid legs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E11 `A-gate` (expanding, stored) | **+28.3494 %** | **−31.4956 %** | **1428** | **12** | 89 | 22 |
| `A-trailing` (deployable form) | **+28.3494 %** | **−31.4956 %** | **1428** | **12** | 89 | 22 |

Every recorded figure matches, on the window that carries the entire E11 result. The 2023-2026 arm is
the one with risk — the trailing form fires on 24.9 % of 2025 days against the expanding form's 6.3 % —
and it is running. As a side effect this also re-establishes, on current worktree code carrying hooks
for ten experiments, that the E11 A-window result is reproducible.

**And the B window is bit-identical too, so E36 is VERIFIED on both frozen criteria:**

| arm | return | max DD | fills | disasters | legs | ETH grid legs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E11 `B-gate` (expanding, stored) | **+118.3509 %** | **−14.3152 %** | **2368** | **6** | 144 | 34 |
| `B-trailing` (deployable form) | **+118.3509 %** | **−14.3152 %** | **2368** | **6** | 144 | 34 |

The trailing form fires on 24.9 % of 2025 days and 23.8 % of 2026 days against the expanding form's
6.3 % and 0.0 %, and **those extra days suppress no ETH grid deployment — not in the gated replay
either**, which was the case §18 could not rule out in advance.

> **Provenance, recorded because these two numbers are easy to misread against §23e.** E36 ran the
> frozen **baseline**: its `FREEZE.md` §3 says "no other env hook set, no config change, no fee change,
> **no position-size change**", so all four of its arms carry `risk_per_trade` **0.01** and the default
> funding model, while E19 and E38 carry `risk_per_trade` 0.04 and real funding. The bit-identity above
> is between E36's two arms and against the stored E11 reports — all at baseline sizing — and says
> nothing about the recommended configuration. **E36's +118.3509 % on 2023-2026 is not comparable with
> the +273.6224 % / +206.5098 % measured at `risk_per_trade` 0.04**, and the recommended-config evidence
> that the gate is free on that window is E19's `B-rp04-gate-real` matching E38's `B3-target` to four
> decimals — not this table. No stored report records the config that produced it, so the only reliable
> way to tell the two populations apart is the money they charged: `E38-grid-leverage/find_arm.py` lists
> every stored report on a window with its fees and funding, and the baseline arms show roughly half of
> the recommended-config arms' fees on the same fill count.

**Consequence, and it is the session's clearest deliverable: the ETH slow-volatility gate is
deployable.** The rule measured to improve 2020-2022 at zero cost to 2023-2026 can be computed in the
live signal path from a single `fetch_closed_klines(symbol, "1d", limit=1500)` call at the decision
instant — no persisted state, no new infrastructure, and no change to the decision path beyond where the
number comes from. The ledger's research-hook-only status was a miscount, now corrected by measurement
rather than by argument. The two expanding-arm reproduction checks were **cancelled** because the
trailing arms reproduce the stored E11 reports on every recorded figure, which establishes equivalence
and reproducibility together.

---

## 19. What the recommended configuration would actually take to deploy

Measured against the current code, so the owner can see which parts are changes and which are
already true. This section is a code check, not a performance claim.

| element | status | what it takes |
| --- | --- | --- |
| `trend_leg.risk.risk_per_trade 0.01 → 0.04` | **config only** | the key is read directly at `engine.py:1389`; E21's split validated the *choice* out of sample |
| ETH slow-volatility gate | **code, now unblocked** | the signal path must compute a trailing percentile from one `fetch_closed_klines(symbol, "1d", limit=1500)` call; §18 shows that reproduces the expanding form on the legs that matter. E36 verifies it |
| real-funding model | **nothing to deploy** | see below |
| E33 band widening | **code, pending** | `0.03`/`0.06` are hardcoded literals in `btc_signal`; E33 is running |
| zero-fee venue | **owner decision** | a venue property, not a code change; worth +8.22 pp on 2023-2026 at risk 0.01 |
| stopping SOL grid | **owner decision** | §17; outcome-fitted on 17 legs |

**The real-funding correction needs no deployment, and that is worth stating explicitly** because
E15's finding could otherwise read as a live defect. Funding is modelled **only** in the replay
backends — `mock_execution.py:239,344` and `emulated_execution.py:132,253` both accrual a flat
`fees.funding_baseline_hourly` — and `live_trading/execution.py`, the layer that talks to the
exchange, contains **no funding logic at all**, because the exchange charges funding to the account
directly. So the flat constant was a backtest-fidelity error that made 2020-2022 look better than it
was and 2023-2026 look worse, and live trading never had it. The corrected numbers are the ones to
plan against; there is nothing to fix in production.

That also means the two numbers the owner should hold are the real-funding ones:
**2020-2022 +132.6601 % / DD −31.5449 %** and **2023-2026 +273.6224 % / DD −16.5736 %** for
`risk 0.04` + gate + real funding, with the §17 SOL-grid decision and the §18 gate-deployment
question as the only open items on the strategy side.

---

## 20. The grid's notional is a constant, and that is the lever for the last unmet target

Looking for something that scales grid size, `engine.notional_for_pool()` turns out to return

```python
return float(configured) * float(self.config.leverage)     # capital_total_usd * leverage
```

— a **constant 1200 USD at leverage 3, independent of the equity path**. Three consequences, all of
which explain measurements already in this document:

1. **The grid does not compound.** As the validate account grows from 400 to 1094 USD the grid
   notional stays at 1200, so the grid's contribution decays as a share of equity while the trend leg
   — which sizes off `available_margin()` — compounds. That is why the later windows belong to the
   trend legs.
2. **`risk_budget.grid_max_stress_loss_pct` stops binding once equity exceeds roughly 430 USD**,
   because its implied cap is `equity × 0.20 / stress_per_notional` ≈ 2.7× equity — 1080 at equity
   400, 2160 at equity 800. `E37-grid-cap/screen.py` measures the consequence: lowering the cap from
   0.20 to 0.15 costs 1.15–4.18 pp of return while changing mean grid notional by only 1.4–5.6 %. The
   cap is a dead end and E2's line can be closed on that basis.
3. **The real knob is `leverage`**, which cuts grid notional proportionally and permanently — and it
   *reduces* position size, so it is inside the owner's constraint rather than against it.

Offline projection (grid PnL assumed proportional to allowed notional):

| window | leverage 3 | leverage 2.5 | **leverage 2.0** |
| --- | ---: | ---: | ---: |
| 2020-2022 | +132.66 % | +132.11 % (−0.55) | **+131.29 % (−1.37)** |
| train 2020-2023 | +214.85 % | +213.56 % (−1.29) | **+210.53 % (−4.32)** |
| 2023-2026 | +273.62 % | +266.47 % (−7.15) | **+244.80 % (−28.82)** |
| validate 2024-2026 | +173.52 % | +168.51 % (−5.02) | **+150.83 % (−22.70)** |

**The asymmetry is the point:** the grid is a large earner in 2023-2026 and validate (+346 and +283
USD) and almost irrelevant in 2020-2022 (+34.27 USD of a +530.64 window), so cutting grid size costs
one window and not the other — and at leverage 2.0 the 2023-2026 return stays above +200 %.

**What the projection cannot say is anything about drawdown, which is the entire reason for the
change.** A grid a third smaller must contribute roughly a third less drawdown, but account drawdown
is a path statistic. **E38 is registered** (`E38-grid-leverage/FREEZE.md`) as a *frontier mapping*
rather than a selection — both candidates on both windows, no winner chosen and no validate run held
back, because the owner's two objectives are in tension and the whole question is where the trade
sits. That framing is declared in advance precisely so the mapping is not a fit.

**E37 is closed without a replay** on the measurement above: the stress cap changes mean grid notional
by at most 5.6 % at a cost of 1.15–4.18 pp of return, which cannot move a −16.57 % drawdown into a
10–15 % band.

---

## 21. A replay-versus-live divergence in how the trend leg is sized — and it is scale-invariant

Found while checking whether lowering the grid's leverage would free margin for the trend leg. It
would not, but the check exposed something that affects **every trend number in this session**.

| | what `available_margin()` returns |
| --- | --- |
| **replay** | `mock_execution.py`: **`self.equity()`** — total mark-to-market equity, with margin already committed to open positions ignored |
| **live** | `execution.py` → `sodex_client.py`: **`state.am`**, described by that function's own docstring as *"Free margin reported by the exchange"* |

`engine.py:1383` sizes **every trend entry** from `available_margin()`. So the replayed trend leg is
sized off total equity while the live one is sized off what is left after the grid's inventory has
taken its margin.

**Why this is not a small-account artefact.** `notional_for_pool()` is
`capital.initial_total_usd × leverage`, so the margin a fully loaded grid commits is
`notional / leverage = capital.initial_total_usd` — **exactly the configured capital**. Under the only
convention in which a backtest's return *rate* transfers to a live account, the config's capital is
the account balance, and then:

| account | grid notional | margin at typical load (6/10) | free/equity at start |
| ---: | ---: | ---: | ---: |
| 100 | 300 | 60 | **0.40** |
| 400 | 1200 | 240 | **0.40** |
| 10 000 | 30 000 | 6 000 | **0.40** |
| 100 000 | 300 000 | 60 000 | **0.40** |

The grid consumes the **same fraction of the account at every size**. And the estimate from the
stored reports agrees: the measured free/total-equity scale has a minimum of **0.44** and medians of
**0.61–0.74**, against the simple model's 0.40 at the start, rising as equity grows faster than the
grid's fixed notional.

**Implied effect on the trend leg, under that convention** (grid inventory not recorded, so
`inventory_fraction × allowed_notional` is used as an upper-ish estimate of typical inventory):

| window | trend PnL as replayed | at free-margin sizing | difference |
| --- | ---: | ---: | ---: |
| 2020-2022 | +496.37 | +279.42 | **−216.95 (−54.24 pp)** |
| 2023-2026 | +748.11 | +538.11 | **−210.00 (−52.50 pp)** |
| train 2020-2023 | +789.77 | +502.76 | −287.01 (−71.75 pp) |
| validate 2024-2026 | +410.75 | +248.07 | −162.68 (−40.67 pp) |

**What this does and does not say.** The divergence between the two code paths is **certain** — they
return different things, and the trend leg is the dominant earner at trend risk 0.04, so it is not a
detail. The **magnitude is an estimate**: the grid's inventory at each instant is not recorded, and
`inventory_fraction` is an upper-ish bound. Two readings would make it small, and both have costs
rather than being free: the live account could be much larger than `capital.initial_total_usd` — in
which case the strategy is sized for a smaller account and capital sits idle, a different problem —
or the exchange's `state.am` might not be reduced by isolated-position margin, which the function's
own docstring contradicts.

**Neither is assumed.** The correct next steps are to make the replay margin-aware and re-run, and to
read the live account's free margin. This estimate is the reason to do both, not a substitute for
either — and until then, **the trend-leg contributions and the +273.62 % headline should be read as
conditional on replay sizing**. The 2023-2026 target would still be met at ≈ +221 % under the
estimate, but with far less headroom than the headline suggests.

### 21a. The hook hits the grid as well, and the two effects together are the prediction

`estimate.py` scaled only the trend leg, because that is where the divergence is easiest to see. But
`engine.py:466` feeds `available_margin()` into `grid_position_budget`, whose hard cap is
`equity × max_stress_loss_pct / stress_per_notional`. Under the hook that `equity` becomes free
margin, so the cap shrinks whenever the grid is loaded — and it shrinks **when the account is
smallest**, because the grid's inventory and free margin are both functions of the same equity
(`E39-margin-fidelity/grid_side.py`):

| window | grid legs | legs cut | notional scale (min / median) | grid PnL → under hook | difference |
| --- | ---: | ---: | --- | ---: | ---: |
| 2020-2022 | 56 | 34 | 0.30 / 0.86 | +34.27 → **+5.64** | **−7.16 pp** |
| 2023-2026 | 97 | 25 | 0.45 / 1.00 | +346.38 → **+314.40** | **−7.99 pp** |

Combining with §21's trend-side estimate gives the prediction E39 is scored against **before its
replays are read**: roughly **−61 pp on 2020-2022 and −60 pp on 2023-2026**, i.e. **≈ +72 %** and
**≈ +214 %**. Both owner targets at stake would still be met — 2020-2022 positive and 2023-2026 above
+200 % — but the 2023-2026 margin would be about **14 pp**, not the 74 pp the headline suggests.

> **CORRECTION, 2026-09-14 — the grid-side half of that estimate is wrong, and the code says so.**
> Reading `_start_grid` more carefully: it returns immediately if `self.grid_leg is not None`
> (`engine.py:370`), and any active trend leg is **force-closed at `engine.py:452-455` before**
> `available_margin()` is read at `engine.py:466`. So at the moment a grid is sized there is normally
> **no open position at all**, committed margin is zero, and `available_margin()` returns full equity
> under the hook exactly as it does without it. **The hook therefore has essentially no effect on the
> grid** — the −7.16 pp and −7.99 pp in the table above are an artefact of `grid_side.py` assuming the
> grid's cap sees free margin reduced by a *previous* leg's inventory, which never happens because the
> previous leg is closed first.
>
> **The corrected prediction is the trend side alone: ≈ −54 pp on 2020-2022 and ≈ −53 pp on
> 2023-2026, i.e. ≈ +78 % and ≈ +221 %** — which is what §21's original estimate said before §21a
> added the grid column. §21a is left in place rather than deleted, because the mistake is instructive:
> it came from modelling the sizing formula without checking the *ordering* of the engine's guards, and
> an ordering check costs one file read.
>
> **The skip effect is also confined to the trend leg**, by the same ordering: a zero free margin can
> only arise while the grid itself is loaded, and at a grid deployment the grid is closed. So the
> diagnostic that matters — `trend_skip` with `reason="no_margin"` — is the only one expected to be
> non-zero.

**And the true effect is larger than either column**, because the hook *skips* entries at zero free
margin and a notional-scaling estimate cannot represent a skipped leg at all. The decisive diagnostic
is therefore the count of `trend_skip` events with `reason="no_margin"`: non-zero confirms the
mechanism, zero means the venue's free margin is not what this model thinks.

### 21c. RESULT: the divergence is real in the code and has no effect, because the pool holds one leg

E39's first arm came back **bit-identical** to the stored E19 reference — +132.6601 % / DD −31.5449 % /
1428 fills / 12 disasters, with **every per-strategy contribution identical to two decimals** — and
`trend_skip` was **empty**. Nothing bound.

The cause is structural, and it is worth stating carefully because this document has described the
allocator loosely:

> **`_start_trend` refuses to enter if `self.grid_leg is not None` (`engine.py:1351`), and `_start_grid`
> force-closes any active trend before sizing (`engine.py:452-455`).** The pool therefore holds **one
> leg at a time**, not one grid *and* one trend. Whoever holds the slot holds it alone.

Measured directly (`E39-margin-fidelity/overlap.py`): **0 of 33 trend entries in 2020-2022 and 0 of 47
in 2023-2026 occur while a grid is open** — 0 of 14 BTC, 0 of 7 ETH, 0 of 3 SOL in the first window. So
`committed_margin()` is zero at every sizing decision, `available_margin()` returns full equity with or
without the hook, and **the replay-versus-live divergence never expresses itself for this strategy**.

Three consequences:

1. **The E39 prediction is refuted by measurement** — the trend leg is *not* under-sized live, the
   ≈ −54 pp / −53 pp figures are void, and the headline figures are **not** conditional on replay
   sizing after all.
2. **§22.1's item 3 and the conflict §30 named dissolve.** There is no squeeze on the trend leg because
   the grid never holds margin at the same moment, so the two capital conditions do not conflict in
   this strategy. Applying the correction would have cost real return for nothing; the replay is what
   established that, and one arm was enough.
3. **The reproduction check is satisfied for free.** A-freemargin being bit-identical to the *stored*
   E19 report proves simultaneously that the hook is inert **and** that the modified
   `mock_execution.py` still reproduces the stored reference exactly. The dedicated reproduction arm
   and the B-window arm were therefore cancelled rather than run, and the machine time moved to E36.

**One correction to this document's own language, since it propagated:** earlier sections describe the
allocator as "one `grid_leg` + one `trend_leg`". It is one leg in total. The `grid_signal_priority`
exit reason — the grid force-closing an active trend — is consistent with both readings and is why the
looser one survived this long.

---

## 23. E38's projection was wrong by a factor of fourteen, and the reason is that size changes the path

The offline screen predicted that lowering the grid's leverage from 3 to 2 would cost **4.32 pp** on the
train window. The replay cost **61.90 pp**:

| arm | return | max DD | fills | disasters |
| --- | ---: | ---: | ---: | ---: |
| reference (leverage 3, E21 `train-rp04`) | **+214.8472 %** | −31.5449 % | 1845 | 14 |
| leverage 2.0 | **+152.9501 %** | **−28.7188 %** | **2018** | 14 |
| difference | **−61.8971 pp** | **+2.8261 pp** | +173 | 0 |

**The fill count changed**, which a pure size change cannot do, and the leg mix moved (ETH_grid 33
legs → 46, its contribution +186.09 → +33.65). So the projection failed for a structural reason, not a
numerical one, and `E38-grid-leverage/diverge.py` locates it: the two runs agree for **58 lifecycle
events** and then diverge on **2021-01-26**, where the leverage-2 run deploys an **ETH grid** and the
reference instead waits and takes an **ETH trend** on 2021-02-03 — immediately after an ETH trend was
stopped by its native stop-loss in both runs, at slightly different PnL.

**The mechanism, stated at the level the evidence supports.** The pool holds **one leg at a time**
(§21c), so whether a grid signal can deploy depends on whether a trend is currently open — and that
makes the *sequence of leg types* contingent on the equity path, because the trend leg is sized from
equity and a different grid size moves equity. A small equity difference therefore does not stay small:
it can change which leg occupies the single slot, and from that point the two runs are different
strategies. **The assumption "grid PnL scales with notional" is refuted for this strategy**, and so is
the wider assumption that a sizing change is a scaling of a fixed path.

**What this does to the earlier reasoning.** Every offline leg-sum in this document is a
constant-path estimate, and §16a-bis already showed the accounting version of that failing. This is the
same failure through a different door: the path is not fixed even under a change as simple as a scale
factor. The prediction written into the freeze is therefore **REFUTED**, and the miss is recorded rather
than the projection being quietly replaced.

**The trade-off itself is more interesting than the projection suggested.** The drawdown improved by
**2.83 pp** on the train window, against a 28.82 pp projection for the 2023-2026 return. If a similar
drawdown improvement appears on the validate and target windows, leverage 2.0 would move the 2023-2026
drawdown *into* the 10-15 % band — the one owner target still missed — while the return stays above
+200 %. That is why the validate arm is running despite the projection miss, and it is registered as an
observation to be scored, not as an expectation.

### 23a. The validate arm landed, and on that window the change is a pure scaling

| window | leverage 3 | leverage 2.0 | Δ return | Δ drawdown | Δ legs | Δ fills | Δ disasters |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| train 2020-2023 | +214.8472 % / −31.5449 % | +152.9501 % / −28.7188 % | **−61.90 pp** | **+2.83 pp** | +13 | +173 | +2 |
| validate 2024-2026 | +173.5239 % / −19.8018 % | +144.6122 % / **−16.5516 %** | **−28.91 pp** | **+3.25 pp** | **0** | **0** | **0** |

**The path-change effect is window-dependent.** On validate the leg count (106), fill count (1844) and
disaster count (6) are **identical** between the two arms, so the change there is a pure scaling and the
projection's −22.70 pp was close to the measured −28.91 pp. On train the path changed and the projection
missed by 57.6 pp. Both facts matter: the projection is not useless, it is *conditionally* valid, and
which regime applies cannot be known before running.

**And the drawdown improvement is consistent and larger than expected: +2.83 pp on train, +3.25 pp on
validate.** Applied to the owner's target window through the validate ratio
(16.5516 / 19.8018 = 0.836), leverage 2.0 would take 2023-2026 from −16.5736 % to **≈ −13.9 %** — inside
the 10-15 % band — and the final-equity ratio (2.4461 / 2.7352 = 0.894) applied to the target window's
3.7362 gives **≈ +234 %**, still above +200 %.

**If that holds, all four owner targets are met**, and it is the only configuration measured in this
session that would do so. It is an *estimate from ratios across different windows*, which this document
has repeatedly shown to be unreliable, so the two arms that measure it directly are running:
`B3-target` (leverage 3, no gate, real funding, `2023-01..2026-08`) and `B2-target` (the same at
leverage 2.0). The leverage-3 reference is re-run rather than taken from E19 because E19's B arm carries
the ETH gate and E1's carries flat funding, so neither is a clean comparison.

### 23b. RESULT on the owner's target window: three and four-fifths of four

> **Superseded by §23d and §23e — read those instead.** Two things in this section are wrong and were
> left in place only because the correction is recorded rather than edited away: the arm this section
> calls "leverage 2.0" is correct, but the **≈1.8** arm it recommends is not a leverage 1.8 arm at all
> (`int(1.8) == 1`), and the "+211.1 pp per unit" slope printed in §23d from it is withdrawn. The
> configuration this section recommends — leverage 2 — **misses the owner's drawdown ceiling by
> 0.11 pp**; the configuration that meets all four targets is in §23e.

Both target-window arms have landed.

| arm | return | max DD | fills | legs | disasters |
| --- | ---: | ---: | ---: | ---: | ---: |
| `B3-target` — leverage 3 | +273.6224 % | −16.5736 % | 2368 | 144 | 6 |
| `B2-target` — leverage 2.0 | **+231.5621 %** | **−15.1095 %** | 2368 | 144 | 6 |
| difference | **−42.0603 pp** | **+1.4641 pp** | 0 | 0 | 0 |

**On the owner's four targets, at leverage 2.0 + `risk_per_trade` 0.04 + real funding:**

| target | result | verdict |
| --- | --- | --- |
| 2020-2022 non-negative | **+132.6601 %** | **MET** |
| 2020-2022 drawdown far below −51.03 % | **−31.5449 %** | **MET** |
| **2023-2026 ≥ +200 %** | **+231.5621 %** | **MET** (31.6 pp of margin) |
| 2023-2026 drawdown in 10-15 % | **−15.1095 %** | **missed by 0.11 pp** |

So leverage 2.0 converts the last gap from **1.57 pp to 0.11 pp** — a fourteen-fold reduction, and it is
achieved with the return target still met with 31.6 pp to spare. The path on this window is *identical*
between the two arms (0 legs, 0 fills, 0 disasters changed), so this is a genuine scaling result on the
owner's own window, not an extrapolation.

**And 0.11 pp is small but not obviously noise.** The one sensitivity that can be measured without a new
replay is the funding model, and on this window flat against real funding moves the drawdown by only
**0.06 pp** (E15) — smaller than the gap. So the honest reading is **"missed by 0.11 pp"**, not "met
within measurement error", and the remaining levers are all real choices rather than corrections:

1. **a slightly lower leverage.** The relationship is monotone and mechanical (−16.5736 % at 3.0,
   −15.1095 % at 2.0), so the value that lands inside the band is around **1.8**, where the return would
   be roughly +222 % — still ~22 pp above the target. This is choosing a point on a measured frontier
   rather than fitting a parameter to noise, but it *is* a choice made on this history.
2. **a zero-fee venue**, worth +8.22 pp of return at risk 0.01, which buys headroom to lower leverage
   further while holding the return target.
3. **stopping SOL grid** (§17), which would remove 2 of the 6 disasters on this window.

**The recommended configuration is therefore unchanged in kind and now bounded in degree:**

| setting | value | evidence |
| --- | --- | --- |
| `trend_leg.risk.risk_per_trade` | **0.04** | E21 split, ranking transferred out of sample |
| `leverage` | **3.0 → 2.0** (or ≈1.8 to close the last 0.11 pp) | E38, measured on the owner's target window |
| `capital.initial_total_usd` | the account's actual balance | §21b |
| ETH slow-volatility gate | on, deployable | E36, bit-identical on both windows |

That is **three of four targets met with the fourth missed by 0.11 pp**, on a configuration whose
elements are each measured on the owner's own windows — and it is the first configuration in this
session to get the 2023-2026 drawdown within a quarter of a percentage point of the band.

### 23c. The 2020-2022 targets hold under leverage 2.0, measured rather than assumed

The §23b table lists 2020-2022 at leverage 2.0 as +132.6601 % / −31.5449 %, which was the **leverage-3**
figure — the grid contributes only +34.27 USD in that window, so lowering its size *should* barely
matter, but this document has already recorded one constant-path assumption failing by a factor of
fourteen. It is now measured:

| arm | return | max DD | fills | disasters | legs |
| --- | ---: | ---: | ---: | ---: | ---: |
| `A2-target` — leverage 2.0, **no gate** | **+88.1387 %** | **−28.7188 %** | 1601 | 14 | 102 |
| reference — leverage 3 **+ gate** | +132.6601 % | −31.5449 % | 1428 | 12 | 89 |

**Both 2020-2022 targets hold at leverage 2.0**: the window stays solidly positive at **+88.14 %**, and
its drawdown improves to **−28.72 %** against the baseline's −51.03 %. The comparison is not
like-for-like — `A2-target` runs **without** the ETH gate, whose 2020-2022 value is visible in the
per-strategy split (ETH_grid +27.29 USD over 35 legs ungated against +176.55 over 22 legs gated) — so
+88.14 % is a **lower bound** on leverage 2.0 with the gate on, and it already clears the target.

One consistency check worth noting: `A2-target`'s drawdown is **−28.7188 %**, identical to
`train-lev20`'s. That is expected rather than suspicious — the training window is 2020-2023 and the
maximum drawdown episode lies inside 2020-2022, so extending the window does not change the maximum.

### 23d. The leverage frontier, corrected: `leverage` is an integer, and the arm configured as 1.8 ran at 1.0

The three-point frontier §23b and §23c were built on carries wrong labels, and correcting them changes
the reading of the owner's targets. **`LiveConfig.leverage` is `int(self.raw["leverage"])`**
(`config.py:33`) and `engine.py:282` multiplies the capital by it, so a config that says `1.8` sizes
the grid at **leverage 1**. Measured twice, by two independent routes:

| check | result |
| --- | --- |
| `E38-grid-leverage/lev_proof.py` — load each E38 config through the real `LiveConfig` | raw `3` → 3; raw `2.0` → 2; raw `2.5` → **2**; raw `1.8` → **1** |
| `E38-grid-leverage/lev_check.py` — grid-leg exposure ratio over the 144 legs the arms share | 2.0/3.0 = 0.676 ✓ (predicted 0.667); "1.8"/3.0 = **0.338** (0.600 if 1.8 had been honoured) |

The trend legs do **not** move with leverage (ratio 0.97–1.00 against the leverage-3 arm) because they
are sized from `risk_per_trade` against free margin; what `leverage` scales is the grid, and in this
window the grid's contribution is a near-constant 42 pp of return per unit.

**The corrected frontier on 2023-2026**, all three arms on an identical 2368-fill / 144-leg path:

| leverage | return | max DD | fills | legs | disasters | ≥ +200 % | DD 10-15 % |
| ---: | ---: | ---: | ---: | ---: | ---: | :-: | :-: |
| 3 (as configured) | +273.6224 % | −16.5736 % | 2368 | 144 | 6 | PASS | FAIL by 1.57 pp |
| 2 | +231.5621 % | −15.1095 % | 2368 | 144 | 6 | PASS | **FAIL by 0.11 pp** |
| **1** (configured as 1.8) | **+189.3488 %** | **−13.5459 %** | 2368 | 144 | 6 | **FAIL by 10.65 pp** | **PASS** |

Per unit of leverage the two segment slopes are **+42.21 / +42.06 pp** of return and **−1.564 / −1.464
pp** of drawdown — linear to better than 0.4 %, so **+42.14 pp of return and −1.51 pp of drawdown per
unit**. The "+211.1 pp and −7.82 pp per unit" figures printed here before were computed from the
mislabelled point and are **withdrawn**.

**With the labels corrected, the two constraints no longer "cross" — they overlap.** Fitting the
measured points, return reaches +200 % at leverage **1.253** and the drawdown reaches −15 % at
leverage **1.961**, so both hold across **[1.25, 1.96]**, a region **0.708 wide** rather than the 0.014
this section previously reported. The earlier claim that "the interpolated point cannot be
distinguished from the measured ones" was arithmetic on a wrong label and is **withdrawn**; the
constraints are genuinely slack over most of that interval.

**What survives the correction is the quantisation.** `int()` is not a bug to route around — the same
integer goes to the exchange (`config.py:43` → `execution.py:249`), so fractional leverage is not
merely unimplemented, it is not what the venue is told either. The reachable leverages are therefore
`{1, 2, 3}`, and **none of them satisfies both constraints on this frontier**: leverage 2 misses the
drawdown ceiling by 0.11 pp and leverage 1 misses the return floor by 10.65 pp. The wide feasible
interval is real and unreachable at the same time, and that is a property of the config schema rather
than of the strategy.

**So the gap has to be closed by a lever that is not leverage.** §23e measures the one that does it.

### 23e. The measured answer: leverage 1 with the SOL grid ablated is the only configuration inside both targets

Two more arms were run to close the frontier: the SOL grid ablated at leverage 1 and at leverage 2.
Both are real-funding `risk 0.04` replays on the owner's window, differing from their SOL-grid-on
twins by the `--disable-grid SOL` counterfactual only.

**2023-2026, all six arms, one configuration axis at a time:**

| leverage | SOL grid | return | max DD | fills | legs | disasters | ≥ +200 % | DD 10-15 % |
| ---: | :-: | ---: | ---: | ---: | ---: | ---: | :-: | :-: |
| 3 | on | +273.6224 % | −16.5736 % | 2368 | 144 | 6 | PASS | FAIL by 1.57 pp |
| 2 | on | +231.5621 % | −15.1095 % | 2368 | 144 | 6 | PASS | FAIL by 0.11 pp |
| 2 | **off** | +256.3316 % | −15.1464 % | 2194 | 135 | 4 | PASS | **FAIL by 0.15 pp** |
| 1 | on | +189.3488 % | −13.5459 % | 2368 | 144 | 6 | FAIL by 10.65 pp | PASS |
| **1** | **off** | **+206.5098 %** | **−13.5589 %** | 2194 | 135 | 4 | **PASS** | **PASS** |

**Leverage 1 with the SOL grid ablated is the only measured configuration that satisfies both owner
targets**, and it does so with 6.51 pp of return above the floor and 1.44 pp of drawdown inside the
ceiling.

> **The margin was compared against the wrong thing, and the audit is right about it.** This section
> previously said the 1.44 pp is "24× the 0.06 pp the funding model moves", i.e. larger than the one
> quantified uncertainty. Two problems. First, **0.06 pp is the flat-versus-real rate difference under
> the `|qty|` sign convention**, so it cannot bound an error in the convention itself — and the total
> funding charged on this window is **48.33 USD = 12.08 pp**, nearly twice the whole return margin, so
> a mis-signed short leg is not a rounding term. Second, the margin should be read against execution
> cost, in the units a venue charges in: turnover on this window is **121,865.81 USD**, so **1 bp of
> extra cost is 12.19 USD = 3.05 pp of return and 2.14 bp exhausts the entire margin**
> (`E41-audit-response/cost_margin.py`). That is a static sensitivity on the existing fill path, not a
> slippage model — but it is the honest scale, and it says the +200 % clearance is thin in the units
> that matter. The drawdown margin of 1.44 pp is unaffected and remains 1.44 pp.

**The ablation is a return lever, not a drawdown lever — the earlier claim that it improves the
drawdown is refuted.** Ablating SOL grid *raises* return by +17.16 pp at leverage 1 and +24.77 pp at
leverage 2, and makes the drawdown very slightly **worse** at both (+0.013 pp and +0.037 pp). The
disaster count does fall 6 → 4, exactly as §17 predicted, but **the disasters are not the maximum
drawdown**: the deeper equity trough on this window is formed elsewhere in the path.

**The mechanism is preemption, not the grid's own losses, and that is measured rather than inferred.**
At leverage 1 the SOL grid's own eight legs are worth **−17.62 USD (4.4 pp)**, a quarter of the
+17.16 pp the ablation delivers. `preemption.py` finds the rest: in this window **every preempted leg
is a trend leg** — 33 of 33 in `B18-target`, 31 of 31 in `B18-soloff` — and their aggregate P&L rises
from **+860.06 USD to +928.87 USD** when the SOL grid is removed, a gain of **+68.81 USD** against the
+68.64 USD of equity the ablation is actually worth. At leverage 2 the same channel is +84.23 USD. So
the SOL grid's cost is mostly *the trend legs it cuts short*: `pool.grid_priority` lets a grid signal
force-close an active trend leg (`_start_grid` → `engine.py:452-455`), and a 3-day SOL session fires
far more often than a weekly BTC one.

That reframes the decision in a way the leg ledger could not. The SOL grid is not "a leg with negative
expectancy" — its own legs are nearly break-even (±5 USD/arm, §17a). It is **a frequent, mildly
unprofitable leg that repeatedly interrupts the profitable one**, which is why removing it is worth
four times its own P&L.

**The cost in the early window is now measured too, and it is small.** `A18` (leverage 1, SOL grid on,
2020-2022) returns **+106.0469 % / −20.3723 %** against `A18-soloff`'s **+105.7590 % / −20.3723 %**: the
ablation costs **0.29 pp of return and exactly 0.0000 pp of drawdown** there, because in that window the
SOL grid's own legs earned +1.06 USD and its preemption channel is worth +0.04 USD. The asymmetry is
therefore measured on both sides — **it costs 0.29 pp where the leg wins and pays 17.16 pp where it
loses** — and it is the same asymmetry §17a found in the arm pool, at the candidate configuration.

The one caveat that survives: those are path comparisons, and §16b records three occasions in this
repository where an offline leg-sum failed to transfer. The *direction* is supported by the SOL grid's
own legs losing at every leverage in this window and by the preemption counts; the *magnitude* is a
path outcome. The clean isolation — `--no-grid-preempt-trend-for SOL`, which removes SOL's preemptions
without removing its legs — has not been run, and is what would separate the two channels exactly.


**The per-unit slopes with the ablation on** are +49.82 pp of return and −1.5875 pp of drawdown per
unit of leverage — steeper in return and in drawdown than the SOL-grid-on family above, which is why
leverage 2 with the ablation clears the return floor by 56 pp and still misses the drawdown ceiling.

**2020-2022 at the same configuration**, real funding, `risk 0.04`, no gate:

| leverage | SOL grid | return | max DD | fills | legs | disasters |
| ---: | :-: | ---: | ---: | ---: | ---: | ---: |
| 3 | on (+ ETH gate, E19) | +132.6601 % | −31.5449 % | 1428 | 89 | 12 |
| 2 | on | +88.1387 % | −28.7188 % | 1601 | 102 | 14 |
| **1** | **off** | **+105.7590 %** | **−20.3723 %** | 1593 | 100 | 13 |
| 1 | on (`A18`) | +106.0469 % | −20.3723 % | 1601 | 102 | 14 |

At the candidate configuration the 2020-2022 window is **solidly positive at +105.76 %** with its
drawdown 11.17 pp shallower than the leverage-3 gated arm's −31.54 %. Lower leverage with the SOL grid
off **improves both windows on both axes** against the leverage-2 SOL-on arm (+88.14 % / −28.72 %): the
improvement is not bought with exposure, which is the property worth having when a change is chosen on
history.

**What this does not establish.** The ablation is `DEVELOPMENT_REUSE`: it was chosen because the SOL
grid's legs lost in this window, and its own legs' sign is window-dependent (§17a). The candidate
configuration has met the targets on the two windows the owner named, and no virgin holdout exists
inside the measured period — `market.db` perp and funding both start 2020-01-01.

**Reproducing this section, all from stored reports under `.local-evidence/strategy-research/`.**
`E38-grid-leverage/scorecard.py` prints the whole leverage × SOL-grid table and **refuses a row whose
declared window disagrees with the window the report itself recorded** — it caught exactly that
mislabelling in this section's own first draft, where the `2020-2024` training arm was being quoted as
a `2020-2022` row. `sol_audit.py` produces §17a's per-window arm pool and the per-strategy split;
`preemption.py` the preemption counts; `ablation_accounting.py` the leg-by-leg accounting that showed
the removed legs are only a quarter of the effect; `lev_check.py` the exposure ratio and `lev_proof.py`
the `LiveConfig` read-out for §23d. `window_audit.py` and `find_arm.py` are the provenance tools: they
list a window's stored arms with the fees and funding each charged, which is how the E36 baseline-config
trap recorded above was found — **no replay report records the config path that produced it.**



### 21b. When does a backtest's return rate transfer to the live account?

§21 raises the question, so it is worth answering exactly. Reading the code:

- `capital.initial_total_usd` is read at `config.py:48` and nowhere else;
- **`capital.per_leg_min_notional_usd` and `capital.max_leverage` are read by nothing** in
  `live_trading/` or `weekend_grid_bot/` — the capital block declares three keys and one of them
  sizes anything.

And the sizing is linear in that one key:

```
grid notional  = capital_total_usd × leverage      (a FIXED USD amount)
grid margin    = notional / leverage = capital_total_usd
free margin    = equity − capital_total_usd × (loaded fraction)
trend notional = f(available_margin)               (linear: risk_pct / stop_distance)
```

Multiplying `capital_total_usd` **and** the account's initial equity by α multiplies every USD
quantity — notional, margin, free margin, PnL, fees, funding — by α, so **the return rate and every
ratio are unchanged**. That is why the earlier 400 → 10,000 re-base measured as an exact no-op, and it
is exact rather than approximate.

**So the owner's instruction to base everything on $10,000 needs no re-run** — only the USD column
changes, by 25×:

| window | return | DD | grid USD | trend USD | fees | funding |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-2022 | +132.66 % | −31.54 % | +857 | +12 409 | 701 | 2 086 |
| 2023-2026 | +273.62 % | −16.57 % | +8 660 | +18 703 | 1 335 | 1 733 |

**But the rate transfers to a live account only under one condition: `capital.initial_total_usd` must
equal the account balance.** The grid commits exactly `capital_total_usd` of margin, so if the account
is larger the grid is *under-deployed relative to it* and the trend is sized off free margin the grid
never touched — a different strategy mix, not a scaled copy. If the account is smaller, it is
over-committed. The config declares 400; the owner has spoken of $10,000. Those cannot both be the
sizing basis, and **two of the three keys in the capital block cannot be used to correct a mismatch
because they are inert.**

---

## 22. What to do, and what is still open

Everything above is measurement; this section is the actionable summary, with the evidence class of
each item and what remains unresolved. Nothing here should be read as more settled than its class.

### 22.1 Actionable now

> **Restated 2026-09-14 in response to the audit's F1 and F2 — read this box before the table.** Two
> things in the first version of this section were wrong about the configuration it describes, and
> one of them changes what the numbers mean:
>
> 1. **The measured arms ran with the ETH gate OFF, and the recommendation says ON.** E38's runner
>    clears `ETH_SLOWVOL_GATE` (`run_e38.ps1:16`), so `A18-soloff` / `B18-soloff` are ungated runs.
>    The claim that the gate is free here rested on E19's 2023-2026 arm agreeing with E38's to four
>    decimals — but that is **leverage 3 with the SOL grid on**, and the candidate is leverage 1 with
>    it off, so a different deployment calendar. With the pool holding one leg at a time, suppressing
>    a trade changes every later opportunity and there is **no monotonicity to appeal to**: "+105.76 %
>    is a floor" was unjustified and is withdrawn. **The gate-ON candidate is unmeasured**; E41 arms 4
>    and 5 measure it on both windows.
>    **UPDATE — measured, and half closed.** E41 arm 4 (`B18-soloff-gate`) is **bit-identical** to the
>    ungated arm on 2023-2026 (+206.5098 % / −13.5589 %, same 2194 fills, 135 legs, 4 disasters), and
>    `gate_opportunity.py` shows why: **0 of the 34** ETH grid decisions in that window landed on a
>    flagged gate day, so the gate had no opportunity to act. The target window's recommendation is
>    therefore measured, not extrapolated. The early window has **13 of 35** flagged — the positive
>    control, reproducing E11's count — and E41 arm 5 measures it.
> 2. **"Real funding" corrects the rate, not the sign.** `accrue_funding` charges
>    `abs(position.quantity)` and `equity()` subtracts it, so under a positive rate a **short is
>    charged like a long** instead of being paid. Making the rate historical (E15) did not touch that.
>    Every figure in this document is therefore a `|qty|`-funding result, and §25 is the response. The
>    corrected model is measured as E41 arms 2 and 3.
> 3. **The 2020-2022 figure is not all realised.** That window ends with an open SOL short
>    (−12.9949 at 12.206) carrying **+29.3556 USD of floating profit = +7.34 pp of the +105.7590 %
>    quoted** (`E41-audit-response/unrealized_check.py`). The 2023-2026 arm closes flat with
>    unrealized 0.0000, so only the early window carries this qualifier. The window boundary is chosen,
>    not natural: the short was not closed because the replay stopped, and what it did next is outside
>    the measured period.

**The measured configuration, and what it measures on the two windows the owner named — gate OFF:**

| setting | from | to | evidence |
| --- | --- | --- | --- |
| `trend_leg.risk.risk_per_trade` | 0.01 | **0.04** | E21: chosen on the train half, ranked correctly out of sample |
| `leverage` | 3 | **1** | E38 §23d: the only integer leverage that clears the return floor once the next row is applied. **It scales the GRID, not exposure in general** — the trend leg has its own `DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE = 2.0` (`risk_budget.py:16`), and because grid notional is a fixed `capital × leverage` while equity can fall below `capital`, measured **grid** effective leverage still reached **1.0905** in the early window (§25) |
| `config.symbols.SOL` grid | deployed | **disabled** | §17a + §23e: `DEVELOPMENT_REUSE`, and only a quarter of the measured gain is the leg's own P&L |
| ETH slow-volatility gate | absent | **on in the recommendation, OFF in every arm below** | unmeasured at this configuration — see the box. The deployable form also needs ≥1590 closes, not the 1500 §18 claimed |
| `capital.initial_total_usd` | 400 | **the account's actual balance** | §21b: the return *rate* transfers only under this condition; two of the three capital keys are inert |

| window, **full recommended configuration measured** | return | max DD | owner's targets |
| --- | ---: | ---: | --- |
| 2020-2022 | **+138.7901 %** | **−14.9840 %** | positive ✓, and the drawdown lands inside the 10-15 % band as well |
| 2023-2026 | **+211.5164 %** | **−13.1127 %** | **≥ +200 % ✓ (11.52 pp margin), drawdown 10-15 % ✓ (1.89 pp inside)** |

These are the recommendation's own configuration — `risk_per_trade` 0.04, `leverage` 1, SOL grid
disabled, ETH gate on, signed funding — measured end to end by E41 arms 6 and 7 (§25.5), not composed
from single-switch arms. The gate is **inert** on the target window (arm 6 is bit-identical to the
signed arm, because 0 of the window's 34 ETH grid decisions fall on a gated day) and **binding** on the
early window, where it is worth +30.74 pp of return and 5.39 pp of drawdown and removes 2 disasters;
the funding correction adds a further +2.93 pp there and +5.01 pp on the target window.

**Two caveats that belong beside those numbers.** The early window's **+34.3603 USD of final equity is
unrealized** profit on an open SOL short the window boundary never closed, and its drawdown is
**0.016 pp inside the ceiling** — inside it, but not comfortably.

**The +200 % clearance, restated in the units a venue charges in.** Turnover on the target window is
121,865.81 USD, so 1 bp of extra cost is 12.19 USD = **3.05 pp of return**, and the 11.52 pp of margin
above +200 % is **3.78 bp of extra turnover** wide — wider than the 6.51 pp the `|qty|` model gave, but
still a thin margin in execution-cost units rather than a comfortable one.

> **And it does not survive execution stress — that is now measured, not estimated (E42, §25.6).**
> Run through the repository's own four-channel stress adapter at its `moderate_combined` setting
> (5 bp market slippage, 10 bp stop gap, 75 % limit fills, 10 % margin haircut) the same configuration
> returns **+172.9123 % / −11.9907 %**: the +200 % target **fails by 27.09 pp**, while the drawdown
> *improves*. At `severe_combined` it returns **+138.0179 % / −11.4905 %** and fails by 61.98 pp. The
> adapter reports `calibrated_to_exchange: false`, so these are sensitivity measurements and not a
> forecast of what SODEX would do — but the direction is unambiguous and it is the risk the audit's F6
> named. **The four-target result stands as a backtest on the `|qty|`-funded, unstressed path; it is
> not a claim about a venue.**

**All four of the owner's targets are met at one configuration on the owner's own windows**, and the
two figures above are that configuration run twice rather than two configurations selected per window.
**The correct statement of the result is that they are met by the gate-off variant.** Whether the
gate-on variant also meets them is open and is what E41 arms 4–5 measure; both directions are live,
since the gate is not inert on 2020-2022 and was only shown inert on 2023-2026 at a different
leverage and a different leg mix.


**What is not settled, stated with the recommendation rather than after it.** The SOL-grid ablation is
chosen on this history, and three-quarters of what it is worth comes from the trend legs it stops
preempting rather than from its own P&L (§23e) — a real channel, measured through preemption counts, but
a path comparison. There is no virgin holdout left inside the measured period. **The +200 % clearance
is 2.14 bp of turnover wide** (§23e's box: 1 bp costs 3.05 pp of return on this window's 121,865.81 USD
of turnover), which is a thin margin in execution-cost units and is the honest way to read it —
comparing it against the 0.06 pp flat-versus-real funding difference was not, because that difference
is measured *inside* the `|qty|` sign convention whose correctness the audit disputes.
**The measured claims are strong; the evidence class is `DEVELOPMENT_REUSE`, not validation.**

**The conflict §22.1 used to carry is dissolved, not resolved.** E39 measured the free-margin
divergence as **inert** — bit-identical to the E19 reference — so the earlier "sized to the account
(rate transfers) *or* sized below it (trend sized as the backtest assumes)" dilemma does not arise: at
leverage 1 the grid commits `capital_total_usd` of margin only when fully loaded, and the trend leg's
sizing is unaffected by the choice. `capital.initial_total_usd` should still equal the account balance,
for the §21b reason.

### 22.2 Code changes, each with its own status

| # | change | status | evidence |
| --- | --- | --- | --- |
| 1 | disable the SOL grid in the signal path | **owner decision, then one line** | §17a/§23e. The replay flag `--disable-grid SOL` is a counterfactual hook that sets `deploy = False` on the SOL grid signal. **Corrected:** the production route is *not* shared with ETH — `engine.py:1751-1757` dispatches `BTC → btc_signal`, `ETH → eth_signal`, `SOL → sol_signal`, so the guard belongs in `sol_signal` and a change to `eth_signal` would not disable the SOL grid at all |
| 2 | ETH slow-volatility gate in the signal path | **blocked again by an input-length error** | §18 + E36: the trailing form is bit-identical to the expanding form **when it can see a full window**, but the deployable recipe needs **1590** closes and the guard caps a request at 1500, which yields 1410 volatility values and flips **15 of 3073 days** (0.49 %). See the §18 correction. Not deployable as specified |
| 3 | **do not** put a fractional `leverage` in the config | **trap, recorded; input validation still missing** | §23d: `config.py:33` is `int(...)`, so `1.8` sizes at 1 and `2.5` sizes at 2 — silently, and the same integer is what the venue is told. Audit F7 adds that `0.9 → 0` and `-1 → -1` are accepted too, so the fix is to validate the allowed integers and refuse the rest rather than to document the truncation |
| 4 | widen the admitted `rng72` band to `[0.02, 0.07]` | **registered, mechanism test only** | E33 is running against the **baseline** configuration, so a positive result would not compose with 22.1 without a further run |

### 22.3 Owner decisions, with the numbers

| # | decision | numbers |
| --- | --- | --- |
| 5 | is a zero-fee venue available | worth **+8.22 pp** on 2023-2026 and +3.23 pp on 2020-2022 at risk 0.01; at the recommended configuration the 2023-2026 fee bill is 24.50 USD = **6.13 pp** of return on a 400 USD book. A venue property, not a strategy one — and the one lever that would let leverage 2 with the SOL grid ablated (+256.33 %) be reconsidered, since it misses the drawdown ceiling by 0.15 pp |
| 6 | keep or stop SOL grid | **stop it** is what the recommended configuration does. §17a: the leg's sign is a property of the window (36 of 36 arms positive on windows ending ≤ 2024-01; 33 of 33 negative on windows running past it), +5.26 USD/arm in 2020-2022 against −50.16 USD/arm in 2023-2026. §23e: at leverage 1 the ablation is worth **+17.16 pp** of return and costs 0.013 pp of drawdown; in 2020-2022 it costs 0.29 pp and 0.0000 pp. Most of the gain is the **trend legs the SOL grid stops preempting** (+68.81 USD aggregate against +68.64 USD of equity), not the grid's own −17.62 USD. `DEVELOPMENT_REUSE`, judgement not validation |
| 7 | accept a 27 pp lower 2020-2022 return for 11 pp less drawdown | the candidate returns +105.76 % at −20.37 % there, against +132.66 % at −31.54 % for the leverage-3 gated arm. Both clear "positive, not a huge drawdown"; the choice is whether the shallower trough is worth the return |

### 22.4 Open, and what closes each

| open item | what closes it |
| --- | --- |
| **E39** — whether the headline survives live margin sizing | **closed, REFUTED as a risk**: the free-margin hook is inert, bit-identical to the E19 reference, so `available_margin()` returning equity versus free margin changes nothing that is in this document. The conflict §22.1 used to carry is dissolved |
| **E36** — the deployable gate form | **reopened by the audit's F3**: the trailing form equals the expanding form when it can see a full 1500-observation percentile window, but the deployable recipe under-supplies history and flips 15 of 3073 days. The estimator comparison stands; the *deployment* claim does not |
| **E38** — the grid-leverage frontier | **closed**: §23d (the frontier, and the integer-`leverage` trap) and §23e (the configuration that meets all four targets) — with the §22.1 box's two caveats, that those arms are gate-off and `|qty|`-funded |
| **E41** — the audit response | five arms registered in `E41-audit-response/FREEZE.md`: a reproduction check of the stored `B18-soloff`, the corrected signed-funding model on both windows, and the gate-ON candidate on both windows. Until it lands, the recommendation's numbers are gate-off and `|qty|`-funded and nothing more |
| **E33** — the band widening | candidate arm deferred; it tests the baseline, so it needs a second run at the recommended configuration before it can inform 22.1 |
| **`A18`** — leverage 1 with the SOL grid **on**, 2020-2022 | **closed**: +106.0469 % / −20.3723 %, so the ablation costs 0.29 pp of return and 0.0000 pp of drawdown in the early window — the asymmetry in §23e, measured on both sides |
| **the preemption channel** — `--no-grid-preempt-trend-for SOL` | the one replay that would separate "the SOL grid loses money" from "the SOL grid interrupts the trend leg". §23e attributes three-quarters of the ablation's value to the second channel from preemption counts and a +68.81 USD aggregate, but that is a path comparison; the flag removes SOL's preemptions while keeping its legs |
| a virgin holdout | a second venue's pre-2020 perp data, or forward observation. `market.db` perp and funding both start 2020-01-01, so **no virgin holdout exists** in the measured period and none of the above is `VERIFIED_HISTORICAL_OOS` |

### 22.5 The one-line state of the research

The range/trend discriminator is **real and not usable**: the hindsight label separates grid outcomes
cleanly and every causal statistic tested either flips sign between eras, selects the wrong legs in one
of them, or identifies which legs end badly without identifying which are currently past the point of
no return. Six BTC-grid risk lines are closed on that basis, each with its mechanism recorded. The
return came from somewhere else — a sizing inconsistency the frozen config carried (a hedge sized at
1/16th of the position it hedges), and the two windows disagree about almost nothing else.

**And the owner's four targets are now met at one measured configuration** (§22.1): `risk 0.04`,
`leverage 1`, the SOL grid disabled, the ETH gate on — **2020-2022 +105.76 % / −20.37 %** and
**2023-2026 +206.51 % / −13.56 %**. What that sentence is worth is bounded by its evidence class:
`DEVELOPMENT_REUSE`. The two decisions inside it that were chosen on these windows are the SOL-grid
ablation, a quarter of whose measured gain is the leg's own P&L and three-quarters allocator
reshuffling, and the leverage, whose only integer value inside the drawdown ceiling is 1. Nothing here
has been validated on data that was not used to choose it, because there is none left.


### 16b. The pre-registered magnitude, recorded before the replay

Using the 86 legs' own outcome means (stopped out: **−28.74 USD** over 12 legs; did not:
**+6.33 USD** over 74) and the 1.99 calibration factor, the expected value per leg is:

| band | in-band weekly decisions | calibrated breach prob. | E[USD per leg] |
| --- | ---: | ---: | ---: |
| deployed `[0.03, 0.06)` | 138 | 16.0 % | **+0.72** |
| added LOW `[0.02, 0.03)` | 15 | 13.4 % | +1.64 |
| added HIGH `[0.06, 0.07)` | 40 | 10.0 % | +2.81 |
| **added set, combined widening** | **55** | **11.0 %** | **+2.49** |

Not every in-band week becomes a leg (the signal also requires `pw_er < 0.45`; observed
conversion **62.3 %**), so:

> **≈ 4.9 extra legs per year, each +1.77 USD better than an average deployed session =
> +8.7 USD/year on a 400 USD book, or +2.17 pp/year — about +8.7 pp over the 4-year train window
> and +5.7 pp over the 2.62-year validate window.**

**That is a small effect, and it is written down so the replay can be scored against it rather
than rationalised after.** Offline leg-sums have failed to transfer three times in this
repository — E11 predicted +76.90 and measured +28.35; E16 predicted +5.9 pp and measured
−4.75 pp; E19's train-selected threshold predicted a 38.96 USD loss on validate — so a null or
negative E33 result is a perfectly likely outcome and will be recorded as one.

### 16c. Two things the era breakdown says before the replay, one of them inconvenient

`E33-upper-bound/era_split.py` breaks the 55 added weeks out by year and applies the frozen rule
to each era separately, so a lumpy replay result can be read correctly instead of narrated.

| year | added weeks | oracle-range share | breach rate |
| --- | ---: | ---: | ---: |
| 2020 | 6 | 16.7 % | 16.7 % |
| 2021 | 4 | 0.0 % | 0.0 % |
| 2022 | 9 | 0.0 % | 44.4 % |
| 2023 | 14 | **50.0 %** | 21.4 % |
| 2024 | 8 | 0.0 % | 25.0 % |
| 2025 | 8 | 25.0 % | 12.5 % |
| 2026 | 6 | 33.3 % | 16.7 % |

**Inconvenient finding 1 — the widening is train-supported but only half-supported on validate.**

| era | added | oracle-range vs deployed | breach vs deployed | frozen rule |
| --- | ---: | --- | --- | --- |
| train `2020-2023` | 33 | 24.2 % vs 21.7 % | 24.2 % vs 28.3 % | **passes both** |
| validate `2024-2026` | 22 | **18.2 % vs 20.5 %** | 18.2 % vs 34.6 % | **fails the range half**, passes breach |

Combined with §16a's correction, the *range* half of the rule is now marginal in two of three
cuts: the high side alone fails it on the full history, and the whole added set fails it on
validate. The **breach** half passes everywhere by a wide margin. The breach instrument is the
validated, outcome-relevant one (sensitivity 1.000 against real disaster stops) while the range
share is the hindsight label — but re-weighting the rule now, having seen which half is
inconvenient, is exactly the move §16a was corrected for. So the rule is left as written, the
marginality is recorded, and the replay decides.

**Finding 2 — the proxy's over-prediction is itself era-dependent, so the single calibration
factor used in §16b is a simplification.**

| era | sensitivities | proxy breach rate | actual disaster rate | implied factor |
| --- | --- | ---: | ---: | ---: |
| 2020-2022 | 1.000 / spec 0.818 | 41.9 % | 29.0 % | 0.69 |
| 2023-2026 | 1.000 / spec 0.846 | 20.0 % | 5.5 % | **0.28** |

Both eras keep sensitivity 1.000, so the instrument never misses a disaster anywhere. But it
over-predicts by 1.4× in one era and **3.6×** in the other, so an era-specific expected value
built on the global 0.502 factor would be badly wrong in either era. §16b's +2.17 pp/year is
therefore an average over a heterogeneous instrument and should be treated as an order of
magnitude, not a number to score to two decimals.

---

## 24. Experiment index: every family this line ran, and what became of it

This section exists because the repository's own failure mode is *finished work that never recorded
what became of it*, and because the gates cannot catch it: `build_findings_ledger.py --check` requires
a row per findings **document**, not per experiment, so a directory with a stored result and no
mention anywhere passes CI silently. `coverage_audit.py` measured it — 41 families, 73 stored
reports — and found four families whose results were quoted from memory and never written down. Those
four are now recorded here with their numbers; the rest are indexed so the next reader can tell a
closed line from an untouched one without opening 41 directories.

| family | reports | what became of it | where |
| --- | ---: | --- | --- |
| `E1-trend-risk` | 6 | `risk_per_trade` 0.01→0.04 on the dev and target windows | §21, E21 |
| `E2-grid-cap` | 0 | **no stored result** — the configs were built and the runs never completed. The cap keys were later shown inert by code reading | §21b |
| `E3-preemption` | 5 | blocking grid preemption on the dev window; superseded by the SOL ablation | §23e |
| `E4-btc-band` | 1 | **VOID, and it is the trap worth remembering.** Its config-key arm is **bit-identical to the ungated baseline** (−16.4645 % / −51.0341 %, 1601 fills, 102 legs, fees 21.98), because `rng72_min` / `rng72_max` are read by **nothing** in `live_trading/` — the env-hook form (`E6`) is the one that reaches the signal path. `E4-btc-band/void_check.py` compares the two. So this is *not* "the band widening had no effect": the arm never applied its change | §21b, §24 |
| `E6-btc-band` | 6 | `rng72_min` sweep 0.04/0.05 — improves 2020-2022, costs 2023-2026 | §13a |
| `E7-hole-band` | 2 | excluding the `[0.04,0.05)` sub-band — same trade, rejected | §13a |
| `E8-ma-gate` | 4 | `dist_ma50` gate at 0.05/0.08 — ditto | §13a |
| `E9-zero-fee` | 2 | zero-fee venue: **+8.22 pp** on 2023-2026, +3.23 pp on 2020-2022 at risk 0.01 | §22.3 |
| `E10-combo` | 2 | rng-05 + zero fees combined | §13a |
| `E11-eth-slowvol` | 4 | **the ETH slow-volatility gate**: +44.8 pp of return on 2020-2022 at baseline sizing | §18 |
| `E12-control` | 3 | *negative controls for that gate, unrecorded until now.* `A-null` reproduces the ungated baseline **exactly** (−16.4645 % / −51.0341 %, 1601 fills) and `A-shuffled` is **worse** (−26.8615 % / −57.1285 %) | §24 |
| `E13-quantile` | 4 | *the gate's quantile sensitivity, unrecorded until now.* q55 +5.66 %, q60 **+30.51 %**, q70 +28.35 % (deployed), q75 +13.03 % — the effect is **not a knife-edge**, and the deployed q70 is not even the maximum | §24 |
| `E14-wide` | 1 | *the gate-plus-zero-fee combination on 2020-2024, unrecorded until now.* +108.5056 % / −31.2202 % against the baseline's +39.4635 % / −51.0341 % | §24 |
| `E15-real-funding` | 5 | real funding from `market.db` replaces the flat model; worth 0.06 pp of drawdown on 2023-2026 | §23d |
| `E16-slowvol-generality` | 2 | the gate on BTC as well as ETH — no generalisation, BTC's version adds nothing | §18 |
| `E17-btc-earlystop` | 1 | BTC early stop: direction-blind, fires on 29 of 31 legs including 15 of 17 winners. The stored report is a **config sanity check** that reproduces the baseline exactly; the finding itself comes from leg analysis, not from that replay | §13a |
| `E18-exposure-ceiling` | 0 | script `budget_use.py` only; **no stored result** — `UNKNOWN`, neither closed nor adopted | — |
| `E19-compose` | 4 | the composed recommendation before E38: rp03/rp04 × gate × real funding | §23b |
| `E20-dd-control` | 0 | script `stop_clustering.py` only; **no stored result** — `UNKNOWN` | — |
| `E21-split` | 6 | the train/validate split that selected `risk_per_trade` 0.04; **train is `2020-01..2024-01`, not `2020-2022`** | §21 |
| `E22-discriminator` | 0 | the label-versus-outcome join that opens this document | §1 |
| `E23-calm-gate` | 0 | a daily calm gate, **refuted before any replay** | §5 |
| `E24-weekly-calm` | 0 | the weekly form of the same idea | §5 |
| `E25-coverage` | 0 | how far the label's coverage extends | §2 |
| `E26-quiet-trend` | 0 | scripts `separators.py`, `z_gate_overlap.py`; the `dist_ma50_z` separator family | §13a |
| `E27-z50-gate` | 0 | a `z50` gate; hook exists in the worktree, **deferred** | §22.4 |
| `E28-exit-side` | 0 | script `bounds.py` only; **no stored result** — `UNKNOWN` | — |
| `E29-directional-exit` | 0 | direction-aware exit, **refuted**: the adverse direction flips between windows | §13a |
| `E30-one-sided` | 0 | one-sided excursion statistic | §13a |
| `E31-one-sided-exit` | 0 | the exit built on it: lift > 1 in both windows but helps only 55 %/37 % of its fires | §13a |
| `E32-disaster-stop` | 0 | widening the disaster stop: 0 of 12 disaster legs recovered within 168 h | §13a |
| `E33-upper-bound` | 1 | band widening re-opened; marginal in two of three cuts, candidate arm deferred | §16a–16c |
| `E34-width-floor` | 0 | the grid-width floor question | §13a |
| `E35-sol-grid` | 0 | the three-arm SOL pool behind §17 | §17 |
| `E36-gate-deployable` | 2 | the gate's **trailing-1500 form is deployable** — bit-identical to the expanding form, at baseline sizing | §18, §24 |
| `E37-grid-cap` | 0 | the grid-cap line, closed with E2 | §21b |
| `E38-grid-leverage` | 10 | the leverage × SOL-grid frontier and the configuration that meets all four targets | §23d, §23e |
| `E39-margin-fidelity` | 1 | free margin versus equity: **inert**, bit-identical to the E19 reference | §22.4 |
| `E40-capital-scaling` | 0 | leverage cancels in the margin formula; `initial_total_usd` is the only sizing lever | §21b |
| `base-10k` | 7 | *the 400 → 10 000 re-base, unrecorded until now.* Fee 549.45 against 21.98 at 400 is exactly 25×, and every return rate is unchanged: `base-A-2020-2022` is −16.4645 % / −51.0341 %, identical to its 400 USD twin | §21b, §24 |
| `oi-screen` | 0 | *the open-interest / long-short-ratio data screen, unrecorded until now.* All five variants are **negative** on 2023-2026 for both symbols: BTC's best is +4.86 %, ETH's best is −8.65 % and its worst −23.80 % | §24 |

**On the four `no stored result` rows.** `E18`, `E20` and `E28` contain a single analysis script each
and no report; `UNKNOWN` is the honest disposition and is recorded as such rather than as "closed",
because nobody has examined whether the script's output was ever read. `oi-screen` is different: its
`stdout.txt` holds a completed 66-second screen whose result was never written into any document, and
that result is a **REFUTED** — the one external data source this line went and fetched does not select
profitable sessions on the owner's window.

**What the index does not claim.** A count of stored reports is a count of runs, not of evidence: 73
reports include re-runs, reproduction checks and arms that were superseded within the same experiment.
The column that matters is the fourth one, and four of its rows were empty until this section was
written.

---

## 25. Audit response, 2026-09-14

An external audit of this line's conclusions arrived on 2026-09-14 and is **substantially correct**.
Each checkable claim was re-derived here before being accepted, and this section records the
disposition of every finding. Where a claim in this document was wrong it is corrected in place and
pointed at from here; where a finding needs a replay it is registered as E41.

**What the audit did and did not do**, in its own terms: local code and evidence review, stored reports
re-read and some statistics recomputed, the full test suite, and four minimal diagnostics. It did **not**
re-run a multi-year backtest, did not verify the returns are reproducible, and did not touch the
strategy, the config, the server or the exchange. Its document is not stored in this repository; the
findings are restated in `E41-audit-response/FREEZE.md` so this section is readable without it.

| # | finding | re-derived here how | disposition |
| --- | --- | --- | --- |
| **F1** | funding is charged on `abs(quantity)`, so a short pays under a positive rate instead of receiving | read `accrue_funding` + `equity()`: `qty = abs(...)`, then `self.funding +=`, and equity **subtracts** it. Reproduced the audit's own figure: **+0.00208333 USD/min for both +1 and −1** at 10,000 USD notional and 0.01 %/8h | **CONFIRMED, and it is a sign-convention defect distinct from the rate defect E15 fixed.** `FUNDING_SIGNED` added; probe shows long `+0.00208333`, short `−0.00208333` with it set. E41 arms 2–3 measure the corrected model |
| **F2** | the recommendation carries the ETH gate **on** while the arms carrying its numbers ran **off** | read `run_e38.ps1:16` — the runner removes `ETH_SLOWVOL_GATE` | **CONFIRMED.** §22.1 rewritten as a box: the measured result is the **gate-off** variant, and "+105.76 % is a floor" is withdrawn because with one leg at a time there is no monotonicity. E41 arms 4–5 measure the gate-on candidate |
| **F3** | 1500 closes cannot reproduce E36's gate, which ranks 1500 **volatility** observations | read `build_gate.py:49-50` (`rolling(90).std()` then `rolling(1500)`) against `data_guard.py:63`; recomputed both forms on the same ETHUSDT series | **CONFIRMED with my own number: 15 of 3073 days flip (0.49 %), all ungated → gated.** The §18 deployment claim is withdrawn; the repair is a specification change needing its own equivalence run |
| **F4** | reports do not bind a run to its configuration, code state or hook values | read `replay_engine` report fields; checked what the E38 arms record | **CONFIRMED.** This is the same gap §24 hit from the other side. A manifest is designed in §25.2, not yet implemented |
| **F5** | a requested input that fails to load degrades silently — funding quietly reverts to the flat constant, a missing gate CSV runs **ungated** with `deploy=True` | read the funding loader's bare `except`, and `signals.py:346-360` where `_load_slowvol_gate` returns `None` and the caller leaves `deploy` alone | **CONFIRMED.** `REQUIRE_RESEARCH_INPUTS` added: a requested funding DB or gate CSV that cannot be loaded, or that has a gap inside its own covered range, now **raises**. E41 runs with it set |
| **F6** | the +200 % clearance is thin in execution-cost units | recomputed from the stored report | **CONFIRMED to the digit: +26.039 USD of margin, turnover 121,865.81 USD, so 1 bp is 3.0466 pp and 2.1367 bp spends the whole margin.** The "24× the funding noise" framing is withdrawn in §23e and §22.1. The audit's second F6 point is confirmed too: the early window's **+105.7590 % includes +29.3556 USD of unrealized profit (+7.34 pp) on an open SOL short**, reproduced exactly, against 0.0000 unrealized on the 2023-2026 arm — now stated in §22.1's box |
| **F7a** | the E21 "Calmar" is cumulative return / max drawdown, not annualised | read `E21-split/select.py:31` | **CONFIRMED.** The ledger row now carries the correction. The selection is unaffected: all four train candidates share an identical max drawdown, so the ranking is the same either way |
| **F7b** | `int(raw['leverage'])` also accepts `0.9 → 0` and `−1 → −1` | read `config.py:32-33` — `int()` with no range validation anywhere in the loader | **CONFIRMED.** Truncation is documented; **validation is not implemented**. `notional_for_pool = capital × 0 = 0`, and a negative leverage gives a negative notional, with nothing refusing either |
| **F7c** | `leverage = 1` is not a 1× cap on trend exposure | read `risk_budget.py:16` (`DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE = 2.0`) and measured the reports | **CONFIRMED, and the audit's two figures reproduce exactly: trend max effective leverage 0.9111 (2020-2022) and 0.9287 (2023-2026), 0 capped of 46/34 records.** I also measured what the audit did not: **grid** effective leverage reaches **1.0905** in the early window, so "leverage 1" does not cap the grid either — its notional is a fixed `capital × 1` while equity can sit below `capital` |

### 25.1 What is still true, and what is now qualified

The audit does not overturn the measurements; it changes **which configuration they belong to** and
**how much confidence the margin supports**. Stated plainly:

- The four-target result is real **for the gate-off, `|qty|`-funded variant**, which is what was run.
- The `|qty|` convention is not a modelling detail: funding charged on this window is **48.33 USD =
  12.08 pp**, nearly twice the 6.51 pp return margin, and the candidate holds short trend legs in both
  windows. **The headline therefore has to survive the corrected convention before it can be called
  the recommendation** — that is E41 arm 2, and its frozen test is whether the correction moves the
  2023-2026 return by more than the margin or the drawdown past −15 %.
- The evidence class was already `DEVELOPMENT_REUSE` and does not change. F4 means it is also
  **unbound**: a rerun that agrees would establish reproducibility, not identity of inputs.

### 25.2 The manifest the audit asks for — built, verified inert, and demonstrated

F4's repair is a run manifest written **next to each report**. It now exists in the research worktree
(`live_trading/replay_engine.py:write_run_manifest`), and a one-month replay of the candidate produced
`report.manifest.json` beside its report, containing: the git SHA **and the dirty-tree paths** (5 of
them), SHA-256 of **47** worktree source files, the config path and its hash, **all 13 research env
hooks with their value or an explicit `unset`**, the `market.db` path, size and head/tail hashes, the
report's own hash, and the command line.

Two things about it are deliberate rather than incidental:

- **The config's contents are never recorded**, only its path and hash, and the default
  `live_config.json` is not hashed at all. That file is secret-bearing and must not be copied
  anywhere, including into a manifest.
- **`data/market.db` is hashed at its head and tail, not in full.** A full SHA-256 of 2.4 GB costs tens
  of seconds per replay and this is already the fourth-largest cost in the run; the authoritative
  full-file identity remains `repo_guard.py`'s canonical check.

**Verified inert before being trusted**: the same one-month window and config were re-run with the
manifest writer present and every performance field, the event counts and the whole leg-by-leg
attribution came back **identical** (`E41-audit-response/manifest_check.py`). This is the check the
earlier attempt at this work skipped, by editing the engine while a frozen experiment was mid-flight;
that mistake is recorded in `E41-audit-response/FREEZE.md` §4a and this is how it is not repeated.

**What a manifest cannot do**, and the audit is right about this: it binds *future* runs. The stored
E38/E41 arms still have none, so their identity is asserted rather than provable — and nothing
retrofitted can change that.


### 25.3 The audit's four priorities, mapped

| audit priority | this document |
| --- | --- |
| 1. attribute the numbers to the gate-off configuration and withdraw the deployment-equivalence claim | done: §22.1 box, §18 correction, §22.2 rows 1–2, §22.4 |
| 2. freeze candidate identity; add verifiable contracts for funding direction/settlement and gate-data completeness | **done, except where noted**: `FUNDING_SIGNED` is the funding contract and E41 arm 2/3 measure it; gate-data completeness is a pre-flight refusal (`validate_gate.py`, 0 missing decision days on both windows) after the in-loop version proved harmful (§25.4); the run manifest is built and verified inert (§25.2). **Still open: `int(raw['leverage'])` has no range validation**, so `0.9 → 0` and `−1 → −1` are accepted |
| 3. re-verify the final configuration under one run identity before evaluating changes | **half done**: E41 arm 1 reproduces the stored `B18-soloff` to four decimals, which establishes reproducibility; the manifest now binds runs that have one, but the stored arms do not. A full manifest-carrying re-run is the remaining step |
| 4. validate the target margin against realistic execution cost and tail risk | **done, and it fails**: E42 ran the candidate through the repository's own four-channel stress adapter. `moderate_combined` → **+172.9123 % / −11.9907 %** (target missed by 27.09 pp), `severe_combined` → **+138.0179 % / −11.4905 %** (missed by 61.98 pp). The drawdown *improves* under both. Four single-channel profiles are running to attribute the loss. Still not modelled: queueing, the order book, liquidation; and the grid's disaster stop still depends on the process being alive (`EXECUTION_SAFETY.md:33`) |

### 25.4 Two defects found while running the gated arms — one of them introduced by §25's own repair

Running E41 arms 4–5 surfaced two bugs. Neither is about strategy; both are about whether a run can be
trusted to say what it did, which is the audit's subject.

**Defect 1 — the engine has never been able to log `data_not_ready`, in live or in replay.**
`live_trading/logger.py:42` declares `def event(self, kind: str, **data: Any)`, and `engine.py:1743`
calls it as `self.logger.event("data_not_ready", kind=kind, coin=coin, scheduled_utc=..., status=...)`.
The positional argument binds to `kind`, and the `kind=kind` **field** then collides with it, so the
call raises `TypeError: got multiple values for argument 'kind'` **every time it is reached**. The
exception is caught by the handler at `engine.py:2042`, which logs an `error` event and continues — and
because the pending decision is never resolved, the engine retries it every minute for the rest of the
window. Measured on the first gated attempt: **23,155 of 23,169 sampled log lines were that one
exception**, and the arm ran 139 minutes without finishing against 50 for its ungated twin. The replay
harness carried the same collision one level up (`replay_log_event(kind, ...)` in `replay_engine.py`,
now renamed to `event_name`), which is why the first symptom named the shim rather than the logger.

> **FIXED, and there was a second call site — the worse one.** Writing the fix for line 1743 and then
> asserting against the source rather than against the two lines I happened to know about surfaced
> **`engine.py:1775`'s `decision_deferred`**, which carries the same `kind=kind` field. That one is the
> handler that *catches a failed decision*, so its own `TypeError` **replaced the original exception**:
> the real cause of a deferred decision has never been recorded anywhere either, and what the log
> showed instead was the logging error. The fix is in the caller (the field becomes `decision_kind`),
> the logger's parameter is renamed so the collision cannot recur silently, and a `kind=` field now
> **raises** rather than quietly overwriting the event name — the old `{"kind": kind, **data}`
> construction would have let the field win, which would have been worse than the crash. Four
> regression tests are in `live_trading/tests/test_data_not_ready_logging.py`, one of which scans every
> module in the package for the pattern; that scan is what found the second site, and it also caught a
> false assertion in my own first test (`assertNotIn("kind=kind", …)` matches `decision_kind=kind`).
>
> **Where it lives, and what remains for the owner.** It is a strategy/execution-surface change, so it
> is made in a dedicated worktree — `.worktrees/log-event-fix`, branch `fix/log-event-kind-collision`,
> commit `6738d1c` — because `repo_guard.py preflight` refuses that surface in the long-term main
> workspace, which is exactly what happened when the first attempt was made there. Suite on that
> branch: **815 passed**. **It is ready to merge, and merging is an owner action.**

**Defect 2 — and this one is mine: the F5 repair could not fail loudly where I put it.** The strict
check was added *inside* `eth_signal`, which the replay calls inside its per-tick `try/except`, so the
`RuntimeError` it raises is swallowed by the same `engine.py:2042` handler. The run does not stop; it
retries the decision every minute and barely trades. A four-way diagnostic — one month of the same
window, one variable at a time (`E41-audit-response/run_diag.ps1`) — isolates it exactly:

| variant | `REQUIRE_RESEARCH_INPUTS` | `ETH_SLOWVOL_GATE` | elapsed | return | fills | errors |
| --- | :-: | :-: | ---: | ---: | ---: | ---: |
| plain | – | – | 38.0 s | +10.6251 % | 36 | **0** |
| strict | ✓ | – | 37.8 s | +10.6251 % | 36 | **0** |
| gated | – | ✓ | 37.6 s | +10.6251 % | 36 | **0** |
| **both** | **✓** | **✓** | **443.4 s** | **+7.1403 %** | **1** | **0** |

Neither change alone does anything. Together they cost **12× the runtime and change the result** — and
the report still reports **`errors=0`**, because the swallowed exception goes to
`output/logs/live_events.jsonl` rather than into the report's `errors` field. A check placed inside the
tick loop does not fail loudly; it fails silently and slowly, which is the exact failure mode F5 asked
me to remove. **Fixed by moving it out of the loop**: `E41-audit-response/validate_gate.py` runs once
before the replay and refuses to start a gated run whose CSV cannot cover its window (verified on both
windows: 3073 rows, 2018-03-14..2026-08-11, 467 gated days, 0 missing decision days). The gated arms
therefore run the gate **without** the in-loop strict flag, and the evidence that the gate applied is
the ETH grid leg count against the ungated arm — 22 against 35, the same check E36 used — rather than a
flag that can only report on itself.

> **Corrected 2026-09-15: the swallowing was the SECOND error, not the first.** The table above shows
> *strict + gate* collapsing while each alone is free, and the explanation above attributes that to the
> exception being swallowed. The 2026-09-15 live-feasibility audit found the earlier cause, and it
> reproduces: the strict branch tested the gate **value** for truthiness and then fell through to
> `elif day < last_day`, so **a date present in the CSV with value 0 was rejected exactly like a missing
> date** — and 84.8 % of rows are 0. The check therefore raised on nearly every decision, which is why
> the arm was slow at all; the swallowing only decided *how* it failed. `strict` alone never had a gate
> to mis-read, which is why it looked harmless on its own. **The defect is mine and was in the check,
> not in the interaction.** E41 arms 4-7 are unaffected (their runners turn the flag off), so the
> reports stand; the freeze carries the correction.
>
> **And a scope fact that audit also surfaced, now printed by the validator rather than implied away:**
> both gate CSVs end **2026-08-11** while the target window ends **2026-08-16**, so **the last 5 days of
> every gated 2023-2026 arm are ungated** — `deploy` is left True there. `validate_gate.py` previously
> said "covers every decision day" while only checking to `min(end, last)`; it now states the verified
> range and the uncovered tail explicitly.

**Generalisation worth keeping.** `errors=0` in a replay report is not evidence that nothing went
wrong: report `errors` counts only exceptions that reach the report's event list, while a swallowed
per-tick exception is invisible there and visible only in the live log. Any future claim of the form
"the run was clean" should say which of the two it checked.

**Arm 6 and arm 7 — the full recommended configuration, both switches on, and the last inference
becomes a measurement.**

| arm | window | return | max DD | fills | legs | disasters |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 6 `B18-soloff-gate-signed` | 2023-2026 | **+211.5164 %** | **−13.1127 %** | 2194 | 135 | 4 |
| 7 `A18-soloff-gate-signed` | 2020-2022 | **+138.7901 %** | **−14.9840 %** | 1420 | 87 | 11 |

**Arm 6 is bit-identical to arm 2** — the same four-decimal return, the same 2194 fills, the same 135
legs and 4 disasters — which is exactly what arm 4's bit-identity predicted, so the two switches
compose the way the single-switch arms said they would. On the early window, where the gate binds, they
compose almost additively: +105.7590 % (neither) → +108.6927 % (funding alone) → +136.4966 % (gate
alone) → **+138.7901 % (both)**. The drawdown is identical between arms 5 and 7, so the funding
correction moves that window's return by 2.29 pp without moving its trough.

### 25.5 E41's arms, scored against the criteria frozen before they ran

Seven arms ran, not the five the experiment registered: arms 6 and 7 were added after 4 and 5 landed to
measure the full recommended configuration with both switches on, which is what would actually be
deployed. Arms 4, 5, 6 and 7 were **re-run** after the defect in §25.4 was found, so they landed last
and are recorded first. Every criterion below was in `E41-audit-response/FREEZE.md` before the first arm
started.

**Arm 4 — the gate-ON candidate on 2023-2026 is bit-identical to the gate-OFF arm, and the gate's own
opportunity set proves that is inertness rather than a CSV that failed to load.**

| field | `B18-soloff` (gate off) | `B18-soloff-gate` | |
| --- | ---: | ---: | --- |
| return | +206.5098 % | **+206.5098 %** | identical |
| max drawdown | −13.5589 % | **−13.5589 %** | identical |
| fills / legs / disasters | 2194 / 135 / 4 | **2194 / 135 / 4** | identical |
| funding charged | 48.3276 USD | **48.3276 USD** | identical |

**This closes F2's target-window half.** §22.1's box could previously argue only from E19's arm — which
runs leverage 3 with the SOL grid on — that the gate is free on 2023-2026. It is now measured at the
configuration the recommendation actually names.

Two causes could produce an identity, and they must not be confused: inertness, or a gate CSV that
never loaded. The pre-flight check rules out the second only partly, so `E41-audit-response/
gate_opportunity.py` closes it from the other side — for every ETH grid decision in the report, shift
one day back for causality exactly as `signals.py` does and ask the CSV whether that day was flagged:

| window | ETH grid decisions | whose gate day was flagged |
| --- | ---: | ---: |
| 2023-2026 | 34 | **0** |
| 2020-2022 | 35 | **13** |

Zero of 34 in the target window, so the gate had no opportunity to act. **Thirteen of 35 in the early
window is the positive control, and it reproduces E11's independently measured count exactly** —
E36's table records "13 of 35, by both" — so the gate does have every opportunity to act there. Arm 5
must therefore differ from its ungated twin, and if it does not, the gate is not being applied at all
and that is the finding.

**One inference this licensed, and it has now been measured rather than left as one.** The gate being
inert on 2023-2026 means the gate-ON and gate-OFF arms share a path there, so the **gate-ON +
signed-funding** combination — the full recommended configuration — was predicted to reproduce the
signed arm's numbers. E41 arm 6 confirms it **bit-identically**: +211.5164 % / −13.1127 %, same 2194
fills, 135 legs and 4 disasters as arm 2. And on 2020-2022, where the gate *does* bind, arm 7 measures
the combination the prediction could not reach: **+138.7901 % / −14.9840 %**.

**Arm 5 — the gate on 2020-2022: worth +30.7 pp of return and 5.4 pp of drawdown, and proof the gate
was applied at all.**

| field | `A18-soloff` (gate off) | `A18-soloff-gate` | change |
| --- | ---: | ---: | ---: |
| 2020-2022 return | +105.7590 % | **+136.4966 %** | **+30.7376 pp** |
| max drawdown | −20.3723 % | **−14.9840 %** | **5.3883 pp shallower** |
| fills | 1593 | 1420 | −173 |
| legs | 100 | **87** | −13 |
| disasters | 13 | **11** | −2 |

**Not identical, and that is the positive control the whole comparison needed.** Thirteen of the 35 ETH
grid decisions in this window sit on flagged gate days and thirteen legs disappear, so the gate is
unambiguously being applied; arm 4's identity on 2023-2026 therefore means the gate is *inert* there
rather than that the CSV was ignored. The two arms close F2 from both ends: **measured inert on the
target window, measured binding on the early one.**

**The four owner targets at the full recommended configuration (gate ON), as measured:**

| window | return | max drawdown | targets |
| --- | ---: | ---: | --- |
| 2020-2022 | **+136.4966 %** | **−14.9840 %** | positive ✓, and the drawdown lands **inside the 10-15 % band** as well |
| 2023-2026 | **+206.5098 %** | **−13.5589 %** | **≥ +200 % ✓ (6.51 pp margin), drawdown 10-15 % ✓ (1.44 pp margin)** |

That is a better answer than §22.1 could give before E41: the recommendation's own configuration now
has measured numbers on both windows, and the early window is 30.7 pp stronger and 5.4 pp shallower
than the gate-off figures the section was quoting. **The early window's drawdown is 0.016 pp inside the
ceiling** — inside it, but not comfortably, and on the `|qty|` funding model.

**Arm 1 — reproduction: PASS.** `B18-soloff-repro` ran with the three new hooks present and disabled
and reproduces the stored report on every metric: **+206.5098 % / −13.5589 % / 2194 fills / 135 legs /
4 disasters / 48.3276 USD funding**, identical to four decimals. Two consequences: the candidate
replay is reproducible on current worktree code, and the hooks added to test the audit's findings are
inert at **replay** level rather than only by code reading — which is what the other four arms rest on.
It is a reproducibility result only: agreeing bytes do not establish that the two runs had the same
inputs, which is F4's point.

**Arm 2 — the funding sign correction: the headline SURVIVES, and improves.** This is the decisive
measurement the §22.1 box was written to flag.

| field | `B18-soloff` (`\|qty\|`) | `B18-soloff-signed` | change |
| --- | ---: | ---: | ---: |
| 2023-2026 return | +206.5098 % | **+211.5164 %** | **+5.0066 pp** |
| 2023-2026 max drawdown | −13.5589 % | **−13.1127 %** | **0.4462 pp shallower** |
| funding charged | 48.3276 USD | **35.8660 USD** | −12.4616 USD |
| fills / legs / disasters | 2194 / 135 / 4 | 2194 / 135 / 4 | **identical** |

**The frozen two-sided test passes**: the correction moves the return by less than the 6.5098 pp of
margin above +200 %, and moves the drawdown *towards* the middle of the band instead of past −15 %.
Under the corrected convention the target is met with **11.52 pp** of return margin (was 6.51) and the
drawdown sits **1.89 pp** inside the ceiling (was 1.44). The identical fill, leg and disaster counts
matter: the **decision sequence** did not change, so this is not a re-sequenced strategy that happens
to end better.

**It is not a pure money effect either, and the decomposition is worth stating precisely.** The equity
gain is 20.03 USD against 12.46 USD of funding saved, and **105 of the 135 legs moved** by more than
0.005 USD (`E41-audit-response/sizing_drift.py`). The channel is the one §23e already records for a
different question: the trend leg is sized from equity, so a different equity path gives different
position sizes on the *same* legs. Same legs, same fills, different sizes.

The `|qty|` model was **over-charging on this window** by 12.46 USD — it charged shorts for funding
they should have received — so correcting it adds return here. The pre-registered estimate in the
freeze was right in sign and **5.7× too small** because it modelled the trend legs' short inventory
and ignored both the grids' inventory and the sizing feedback; the miss is recorded rather than
repaired, since the frozen test did not depend on it.

**Arm 3 — the early window moves the same way, against the prediction.**

| field | `A18-soloff` (`\|qty\|`) | `A18-soloff-signed` | change |
| --- | ---: | ---: | ---: |
| 2020-2022 return | +105.7590 % | **+108.6927 %** | **+2.9337 pp** |
| 2020-2022 max drawdown | −20.3723 % | **−20.0263 %** | **0.3460 pp shallower** |
| funding charged | 69.7667 USD | 67.0759 USD | −2.6908 USD |
| fills / legs / disasters | 1593 / 100 / 13 | 1593 / 100 / 13 | identical |

The pre-registered prediction was that this window would get **worse** by 2.71 pp, because its short
trend legs were net *credited* under `|qty|` and a correct convention would charge them. It got better
by 2.93 pp — a **sign error with the same root cause as the size error**: the prediction reasoned about
the short trend legs and ignored the grids and the sizing feedback. Both windows therefore improve, and
the honest summary is that the `|qty|` convention was **over-charging in both eras**, not that the
error has a systematic direction. The early window is still not all realised: 30.03 USD of its final
equity is floating profit on the open SOL short.

### 25.6 E42: the +200 % clearance does not survive execution stress

The audit's F6 said the margin was thin in execution-cost units and that no execution validation had
been done for this candidate. `E42-execution-stress/FREEZE.md` registered that as a measurement before
either arm ran. The configuration is the full recommendation — `risk 0.04`, `leverage 1`, SOL grid
disabled, gate on, signed funding — so the deltas read against E41 arm 6 (+211.5164 % / −13.1127 %,
2194 fills, 135 legs, 4 disasters) rather than against a different configuration.

| arm | market slippage | stop gap | limit fill | margin haircut | return | max DD | fills |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline (arm 6) | – | – | – | – | +211.5164 % | −13.1127 % | 2194 |
| `moderate_combined` | 5 bp | 10 bp | 75 % | 10 % | **+172.9123 %** | **−11.9907 %** | 3945 |
| `severe_combined` | 15 bp | 30 bp | 50 % | 20 % | **+138.0179 %** | **−11.4905 %** | 3945 |

**The +200 % target fails by 27.09 pp at the moderate setting and 61.98 pp at the severe one, while the
drawdown improves at both.** Against the static anchor the audit supplied — 1 bp of turnover is
3.0552 pp on this window — the moderate loss is the equivalent of **12.64 bp** and the severe loss
**24.06 bp**, so the candidate's 3.78 bp of clearance is spent three to six times over.

**Three things the table does not say on its own.**

1. **The two stress profiles are decision-identical**: 3945 fills, 135 legs and 4 disasters in both,
   with the return differing by 34.9 pp. So the difference *between* them is a pure price-and-cost
   effect and the trades taken are unchanged.
2. **The step from the baseline is not purely severity.** Fills rise 80 % the moment the adapter is
   switched on, in both profiles equally, so part of that first step belongs to the adapter's fill
   model rather than to the stress. The four single-channel decompositions
   (`market_only_severe`, `stop_gap_only_severe`, `partial_limit_only_severe`, `margin_only_severe`)
   are running to attribute it; the frozen prediction is that the **margin haircut** dominates, because
   it shrinks the trend leg and the trend leg carries ~84 % of this window's net contribution.
3. **These are not calibrated to the venue.** The reports carry `synthetic: true` and
   `calibrated_to_exchange: false`. What this establishes is the *size of the candidate's margin for
   error*, not what SODEX would have done; queueing, the order book and liquidation remain unmodelled.

**What it changes about the recommendation.** The four-target result is a backtest on an unstressed,
`|qty|`-funded path, and that is what it was always classed as. What is new is that the margin for
error above +200 % is now measured to be small against a stress model that is conservative but
plausible — so the honest status is stronger than "not validated for deployment": **on the evidence
available the target is not robust to execution cost, and the audit's position is not merely cautious
but demonstrated.**

**And the decomposition says which channel does it.** Four single-channel arms, three channels held at
zero while one moves, all of them the repository's own profiles; 1 bp of turnover is 3.0552 pp.

| single channel | return | cost | in bp | fills | max DD |
| --- | ---: | ---: | ---: | ---: | ---: |
| **`margin_only_severe`** (20 % haircut) | **+165.0772 %** | **−46.4392 pp** | 15.20 | 2194 | −11.1021 % |
| `market_only_severe` (15 bp slippage) | +191.9080 % | −19.6084 pp | 6.42 | 2194 | −13.5284 % |
| `partial_limit_only_severe` (50 % fills) | +199.0645 % | −12.4519 pp | 4.08 | **3945** | −13.0569 % |
| `stop_gap_only_severe` (30 bp gaps) | +209.4462 % | −2.0702 pp | 0.68 | 2194 | −13.1684 % |

**Three of the four channels break the +200 % target on their own**, against a whole margin of
11.52 pp. The margin haircut alone accounts for **63 %** of the `severe_combined` loss, and it costs
**1.3× proportionally**: a flat 20 % cut in position size should cost ~20 % of the trend leg's P&L
(~35 pp here) and costs 46.44 pp, because the loss feeds back through equity into the next position —
the same channel §23e records for the SOL ablation and §25.5 for the funding correction.

**The frozen predictions, scored.** Prediction 1 **CONFIRMED**: 15 bp on all turnover would be 45.8 pp
and the measured cost is 19.61 pp, so **~43 % of the turnover is slippage-exposed at all**, the rest
being limit fills. Prediction 2 **REFUTED**: I predicted partial fills would hurt more than slippage
and they hurt less (−12.45 against −19.61 pp) — partial fills are the only channel that changes the
fill count (2194 → 3945), so the reasoning was right about the path and wrong about the size.
Prediction 3 **CONFIRMED**: the margin haircut is the largest single channel.

**Where that points.** If this configuration were to be hardened, the measurement says the lever is
**sizing and margin availability, not execution quality**: the return is levered to trend position
size at more than 1:1, slippage is the second channel, and stop gaps are almost free (0.68 bp). The
four channels are mildly sub-additive — the singles sum to −80.57 pp against −73.50 pp combined, a 9 %
overlap, which is what a haircut that also shrinks the turnover slippage acts on should look like.


### 25.7 The three repairs re-run end to end: bit-identical, and one of them had introduced a regression

The 2026-09-15 live-feasibility audit's R1, R2 and R5 items are code repairs. A repair is worth what its
re-run is worth, so this subsection records the re-run — and the regression one of the three repairs
introduced while I was writing it, which the re-run is what caught.

**R5, the funding unit.** `mock_execution._funding_rate_at()` returned `self.funding_hourly`, already an
hourly rate, while `set_bar` divided whatever it returned by 8 — so the *fallback* path (an observation
that predates the funding series) was charged at **1/8 of the configured hourly rate**. Measured on the
two paths: $0.00026042 against $0.00208333, ratio **0.125000**. A regression introduced when the lookup
was extracted into a helper, and missed because `funding_lookup_check.py` compared the index and rate
*selection* rather than the accrual. The helper is now named `_funding_hourly_at` — for its unit, because
the unit is what went wrong — divides internally, and the caller does not divide again. Both directions
are tested, because a fix that merely stops dividing would trade one silent error for another.

**R2, the gate sentinel.** The strict gate tested the gate **value** for truthiness and then fell through
to its absence branch, so a date present in the CSV with value 0 was rejected exactly like a missing
date. **2,606 of the CSV's 3,073 rows are 0 (84.8 %)**; the 467 that are 1 are the gated days. The fix is
a `_GATE_MISSING` sentinel that separates *present and falsy* from *absent*, and it is decision-inert in
non-strict mode by construction: both readings leave `deploy` unchanged.

**R1, the log-event collision.** §25.4 defect 1 records the defect and its fix. What the re-run added is
its cost, measured rather than inferred: **195,136 `phase: evaluate_due_events` rows exist across the
runs on disk, 50,647 of them in a single hour** — because the collision is not a lost log line. Both
call sites decide whether a scheduled decision is acknowledged: `data_not_ready` sits inside the
per-decision `try`, and `decision_deferred` *is* the per-decision handler. Raising there replaced the
real error with the logging `TypeError` and let it escape the pending-decision loop, so the decision was
never acknowledged, was retried on every tick, and `replay_engine.py:835` ticks every simulated minute
(not every second) while a decision is pending. The hidden error is not recoverable from the log at all;
`_r1_traceback.py` recovers it by reading `sys.exc_info()` inside the handler with a tolerant logger.

> **The regression — mine, and introduced by the R2 repair itself.** The sentinel fix bound the gate
> lookup to a local named **`raw`**, and `raw` already held `_current_eth_range_features(h1, before)` and
> is read again in the dict `eth_signal` returns. With `ETH_SLOWVOL_GATE` set and `semantic_deploy` true,
> `round(raw["n_cross"], 4)` raised `TypeError: 'object' object is not subscriptable` — **on every gated
> ETH decision, whether the gate suppressed deploy or not**. Each one failed, stayed pending, and was
> retried on every later tick.
>
> **What it looked like from outside.** The 2020-2022 re-run wrote **66,414** `phase:
> evaluate_due_events` rows and had to be stopped after **69 minutes** without producing a report; the
> same window, same config and same inputs, completes in **11.4 minutes** once no decision fails. The
> `error` rows named only the collision's `TypeError`, so the actual failure was invisible.
>
> **What found it.** Not the tests. `test_gate_and_funding_contract.py` reproduced the gate *branch* and
> passed while `eth_signal` was broken — the same mistake as testing a fix by its shape rather than by
> running the function it changes. It was found by recovering the hidden exception, and the four tests
> added afterwards call `eth_signal` itself with the gate set; **re-breaking the shadowing makes 4 of
> them fail** with that exact `TypeError`, which is the check that they bite.

**The end-to-end re-run, and the result.** E43's `A-atr20` — the recommended configuration on the
selection window, and the arm E41's `A18-soloff-gate-signed` and E44's `A-ma200` are already bit-identical
to — re-run over 2020-01-01..2023-01-01 with all three repairs applied, against the stored reports:

| compared | E43/A-atr20 | E41/A18-soloff-gate-signed | E44/A-ma200 |
| --- | --- | --- | --- |
| performance fields, `errors`, event counts | identical | identical | identical |
| `attribution.legs` (every leg, every field) | identical | identical | identical |
| `events` (all 262, including each `grid_start` signal dict) | identical | identical | identical |

The re-run reports **+138.7901 % / −14.9840 %**, 1,420 fills, 262 events, `errors: 0`, and **zero
deferred decisions** — so the three repairs change no stored result, and the frontier configuration in
§25.6 stands as measured. The re-run uses a logger shim that records the first traceback per distinct
error and drops the repeats; it touches no decision, execution or report field, and its event counts match
the stored ones exactly.

**A third defect, found by the diagnostic rather than by looking for one.** `HistoricalDataProvider.load`
adds a coin only when the `candles` table has 1m **perp** rows for it *inside the requested window*, and
SOL's perp history starts **2020-09-14**. A window that ends before that date therefore loads no SOL at
all, and `minimal_snapshot_for_event` raises `KeyError: 'SOL'` — at `historical_data.py:149` for
`grid:SOL` and at `:169` for `trend:ALL`, because the trend snapshot walks all three coins. Neither
decision can ever resolve, so both are retried forever: **227,995 failed evaluations in a 2.6-month
window (2020-03-01..2020-05-20), in 43 s of wall clock**. The engine's `data_not_ready` branch cannot
catch this class of failure at all, because `historical_data.py:171` sets `data_status` to
`{"status": "OK"}` unconditionally *after* the snapshot is built — the status is a claim about data the
builder has already failed to assemble. **No stored arm is affected**, and that is checked rather than
assumed: all **163** stored report files under `.local-evidence/` and `artifacts/` carry a window ending
2023-01-01 or later, so SOL is present in every one of them. Any future short or early window is
unusable, though, and the failure is silent in exactly the way §25.4's "Generalisation worth keeping"
describes.

**Where the repairs live — and they are now merged.** The R1 log fix was merged into `main` on
2026-09-16 (`fix/log-event-kind-collision` → `c986284`, suite **815 passed**): `main` could not previously
log `data_not_ready` at all, in live or in replay. The R2 and R5 repairs stay on the research branch
(`research/e6-btc-band`, commits `de6182d` and `2a89690`, suite **821 passed / 1 failed** — the failure
being that branch's pre-existing inventory-count drift), because neither has a `main`-side effect: R2 is
inside the `ETH_SLOWVOL_GATE` research hook, which does not exist on `main`, and R5's `/8` was in a
funding helper only the research branch has — `main`'s `mock_execution.py` is the pre-optimisation version
that calls `accrue_funding(self.funding_hourly)` directly, with no `/8` to fix and no signed real-funding
path at all.

> **What that leaves open, stated plainly:** `main` cannot reproduce the frontier configuration
> (`+138.7901 % / −14.9840 %` and `+211.5164 % / −13.1127 %`). Those numbers need `main` plus the ETH
> gate, signed funding and `--disable-grid SOL`, and the first two exist only as research-branch hooks.
> The research branch is the reproducible identity; porting the three switches to `main` is a deployment
> task, not a research one.

## 26. Why a replay takes ~50 minutes, and why live trading will not

Asked directly, so measured rather than reasoned about. `.local-evidence/strategy-research/_why-slow/`
holds the artefacts: a `cProfile` of one month of the candidate window, the analysis script, and the
before/after comparison.

**The one-month profile: 206 s, 64.2 M function calls.** Top consumers by cumulative time:

| consumer | calls | cumulative | what it is |
| --- | ---: | ---: | --- |
| `mock_execution.set_bar` | 64,137 | **77.6 s** | per-bar bookkeeping |
| ↳ `pandas.Index.asof` | 64,137 | **65.9 s** | the funding rate in force at this bar |
| `engine.low_freq_tick` | 10,716 | **72.7 s** | the real engine work |
| ↳ `_check_risk` → `_check_grid_risk` | 10,690 | 47.3 s | risk budgets |
| ↳ `_evaluate_due_events` | 10,716 | 20.5 s | scheduled decision handling |
| `write_run_manifest` | 1 | 35.5 s | the F4 manifest added above |

**Two of those are mine, from the same session, and both were fixable.**

1. **The funding lookup was the single largest cost in the replay** — 66 of 206 s, more than every
   engine step combined — because `series.index.asof(ts)` does a binary search *plus* pandas datetime
   validation on each of 64,137 calls per month. It is now `numpy.searchsorted` over the index's int64
   view, cached per coin. **Verified identical on 21,203 timestamps** (20,000 random plus 1,203
   boundary cases: exact observations, ±1 second around them, and before the first observation), and
   **111× faster** — 20,000 lookups went from 9.63 s to 0.09 s. End to end, the one-month report is
   unchanged in every performance field, every event and every leg.
2. **The manifest writer full-hashed `REAL_FUNDING_DB`**, which points at the 2.4 GB `market.db`, for
   ~25-35 s per run. It now uses the same head/tail hash as the `market_db` field.

**And the structural answer, which no optimisation changes.** The replay iterates
`pd.date_range(start, end, freq="1min")` — **1,906,560 minutes** for 2023-01-01..2026-08-16 — and calls
`low_freq_tick` on every second one while a leg is open (≈471,000 calls for that window). Live trading
does the same per-tick work, but `run_live.py:88-98` sleeps between ticks and
`engine.recommended_sleep_seconds` (`engine.py:2085-2095`) returns **120 s while a leg is open and up
to 300 s when idle**. Over the same 3.6 years live performs roughly the same *number* of ticks — spread
across 3.6 years of wall clock instead of 50 minutes.

> **The replay is not slow; it is fast-forwarding.** It compresses ~3.6 years into ~50 minutes, about
> **38,000×**, so its cost is proportional to *how long a leg is open* × the per-tick cost. Live pays
> the same per-tick cost — milliseconds — but only around 720 times a day, i.e. **seconds of CPU per
> day**. A backtest's runtime says nothing about live latency, and the reverse holds too: live's risk
> is data fetching and order handling, not compute.

**What is genuinely slow in live trading, if anything is**, is outside this measurement: it fetches
klines over the network (`data_guard.py`), places orders against the venue (`execution.py`), and its
grid disaster stop depends on the process staying alive (`EXECUTION_SAFETY.md:33`). None of that
appears in a replay profile, because the replay replaces all of it with in-memory mocks.

**Caveat on the timings.** The full-window before/after wall-clock comparison is contaminated — the
E42 decomposition arms were running concurrently — so the honest statement is the isolated one
(111× on the lookup, which the profile attributes to 32 % of a one-month run) plus the end-to-end
equivalence check, which is exact. A clean end-to-end timing should be taken with the machine idle.

## 28. The trend leg's own numbers: what was inherited, what was tested, and what the tests found

Prompted by a direct question — *"why are these numbers what they are, and has anyone thought about
it?"* — this section records the provenance of every trend parameter, then two experiments
(`E43-trend-stop`, `E44-trend-ma`) that test the two with nothing behind them.

### 28.1 Provenance, checked rather than assumed

| parameter | where it came from | what testing exists |
| --- | --- | --- |
| `entry_donchian = 20` | a five-candidate grid, 2026-08-15 (`IDLE_TREND_BTC_20260815.md`) | later survived a **12-candidate walk-forward**, train-only selection — no candidate beat it |
| `exit_donchian = 5` | the same five-candidate grid | the criterion that picked it **included time coverage**, an objective the owner has since discarded |
| `ma_filter = 200` | **textbook** (`SYSTEM_OVERVIEW.md:289`) | a 150/200/250 neighbourhood check, all positive — on a 2025-01..2026-08 combined book, not these windows |
| `stop_atr_mult = 2.0` | **textbook** | **none** — E43 is the first test |
| `risk_per_trade` | default 0.01 | **found structurally wrong** (the trend ran at 1/16th of the grid's size) and fixed to 0.04 |
| `long_only` | false | tested and rejected: bilateral beats long-only (`sol-trend-long-only-rejected`) |

**And four of them are not configuration at all.** `E43-trend-stop/key_audit.py` scans every non-test
module for a config read of each key and finds **zero** for `entry_donchian`, `exit_donchian`,
`ma_filter` and `long_only`: the values in force are the hardcoded `rolling(20)`, `rolling(5)` and
`rolling(200)` in `signals.py trend_signals()`. So `trend_leg.entry_exit` is a **third inert config
block**, after the `capital` block's two unused keys and `fees.funding_mode`. A config change to any of
them is a silent no-op — the same class of trap as `leverage`'s integer truncation (§23d). Testing them
required env hooks, which is what `TREND_MA_FILTER`, `TREND_ENTRY_DONCHIAN` and `TREND_EXIT_DONCHIAN`
are; all default to the hardcoded values so stored results stay reproducible.

### 28.2 What actually ends a trend leg — the measurement that reframes the question

| window | trend legs | ended by the trend's OWN rules | ended by the allocator |
| --- | ---: | ---: | ---: |
| 2023-2026 recommended | 46 | **15 (33 %)** | **31 (67 %)** |
| 2020-2022 recommended | 33 | 12 (36 %) | 20 (61 %) |
| 2023-2026 baseline config | 47 | 14 (30 %) | 33 (70 %) |
| train 2020-2023 | 47 | 20 (43 %) | 27 (57 %) |
| validate 2024-2026 | 34 | **8 (24 %)** | **26 (76 %)** |

**Only 24–43 % of trend legs end by D5 exit or the ATR stop.** The rest end because a grid signal takes
the single pool. And the P&L splits the same way in every window: legs ending by the trend's own rules
are net **negative** (−236.68, −59.85, −114.76, −163.95 USD) while legs ended by preemption are net
**strongly positive** (+940.59, +560.48, +904.53, +574.69). This is a **conditional description, not a
causal claim** — the likely mechanism is selection (legs that survive to be preempted never hit a stop) —
and it is recorded as unexplained. It does mean the trend leg's parameters govern a minority of its
outcomes, which is why E43's effects are small relative to the size change it induced.

### 28.3 E43 — the stop multiplier: the ranking transfers, the drawdown response does not

| `stop_atr_mult` | 2020-2022 | DD | 2023-2026 | DD |
| ---: | ---: | ---: | ---: | ---: |
| 1.0 | +358.5461 % | −27.0612 % | **+767.4973 %** | −17.2844 % |
| 1.5 | +175.2474 % | −23.4935 % | +349.0578 % | −13.8315 % |
| **2.0 (incumbent)** | +138.7901 % | **−14.9840 %** | +211.5164 % | −13.1127 % |
| 3.0 | +75.0499 % | −11.7128 % | +128.7815 % | −9.4729 % |

The frozen rule — highest return subject to DD within 1.15× the incumbent's — **returns the incumbent**,
and the selection is never revised. Three things follow that matter more than the winner:

1. **The return ranking transfers perfectly** (1.0 > 1.5 > 2.0 > 3.0 in both windows, no inversion).
   Because `qty = equity × risk / (mult × ATR)`, a tighter stop means a **bigger** position at fixed
   dollar risk, so this is the return being monotone in exposure — the same regularity E42 measured.
2. **The drawdown response does not transfer**: 2.0 → 1.5 costs **+8.51 pp on 2020-2022** and **+0.72 pp
   on 2023-2026**. The rule keyed on the window-unstable axis while the objective it protected is the
   stable one.
3. **Which produces a cleaner justification than the rule did.** Against the owner's 10–15 % band:
   1.0 is outside on both windows; 1.5 is outside on 2020-2022; 3.0 is **below** the band on 2023-2026
   (−9.47 %); **2.0 is the only multiplier inside the band on both.** The incumbent is not merely "not
   beaten" — on this evidence it is the unique member of its family that satisfies the owner's risk band
   in both eras.

**The tension is real and unresolved**: 1.5 would meet both owner targets on 2023-2026 with **149 pp of
return margin** instead of 11.5 pp, but sits 8.5 pp outside the band on 2020-2022. The two windows
disagree about how much drawdown this strategy takes for a given size, and no single multiplier is
inside the band on both at a more aggressive setting.

**`stop_atr_mult` is not a stop parameter.** It splits the risk budget between size and distance, so
"what stop distance is right" is not separately answerable — the scan measured size, and that is the
main result rather than a caveat.

**Predictions: 1 of 3.** Highest-return-and-worst-drawdown at 1.0 **CONFIRMED**. The cap binding at 1.0
**REFUTED** (0 capped of 41/36/33/33 trend budgets, despite the pre-flight showing the cap exists). A
minority of own-rule exits at every multiplier **REFUTED** — it is a **56 % majority** at 1.0, falling to
36 % by 2.0.

**A free reproduction check.** `A-atr20` is the recommended configuration, so it must equal E41's stored
`A18-soloff-gate-signed`: **it does, bit-for-bit** — 262 events, 54 grid starts, 33 trend starts,
identical leg attribution. The runner is verified, which is what makes the other three arms readable as
differences from one key.

### 28.4 E44 — the MA filter: the ranking reverses, and the contrast with E43 is the result

| `TREND_MA_FILTER` | 2020-2022 | DD | rank | 2023-2026 | DD | rank |
| ---: | ---: | ---: | :-: | ---: | ---: | :-: |
| 0 (off) | +171.0758 % | −17.7483 % | 2 | +165.5826 % | −16.5901 % | **4** |
| 50 | **+180.7054 %** | −17.8892 % | **1** | +198.9158 % | **−12.8700 %** | 2 |
| **200 (incumbent)** | +138.7901 % | **−14.9840 %** | 3 | **+211.5164 %** | −13.1127 % | **1** |
| 300 | +70.4938 % | −18.7037 % | 4 | +169.1983 % | −13.4008 % | 3 |

**Selection ranking `50 > 0 > 200 > 300`; confirmation ranking `200 > 50 > 300 > 0`. They are almost
exactly inverted.** The frozen rule still returns the incumbent — it is the only arm inside the drawdown
bound on the selection window — but the *ranking* it chose from does not survive the window change.

**All three frozen predictions failed**, recorded as failures: (1) "disabling the filter raises the
return on both windows" is true on 2020-2022 and **false on 2023-2026, by −45.93 pp**; (2) "the drawdown
cost is larger on 2020-2022" is **backwards** (−2.76 pp against −3.48 pp); (3) MA50 is *above* MA200 on
one window, and the lowest-return arm is MA300 on one and MA0 on the other. **My model of this parameter
as a monotone dial trading return for risk is wrong**, and the data says so plainly.

**And the contrast with E43 is the finding worth carrying forward.**

| experiment | parameter type | ranking across the two windows |
| --- | --- | --- |
| **E43** — `stop_atr_mult` | an **exposure** dial (size ∝ 1/mult) | **transfers perfectly** |
| **E44** — `TREND_MA_FILTER` | a **selection** rule (which breakouts become legs) | **reverses** |

This matches §13a's record of six BTC-grid entry gates that each flipped sign between eras, and the MA
filter is an entry gate. **Exposure parameters transfer across windows; selection parameters do not** —
a testable distinction, and a better thing to have learned than either experiment's winner.

**What the filter demonstrably does on 2023-2026**: MA0's drawdown is **−16.59 %**, outside the owner's
band, while all three filtered arms are inside it. It earns that by blocking **16 of 62 legs**, 7 of
which would have hit a stop. So the filter is doing real risk work in the recent era — and costing
return in the earlier one, where the same mechanism blocks profitable legs.

**The incumbent after E44**: highest return of the four on 2023-2026 and inside the band, so the
recommendation does not change. But it is now endorsed as *best in the recent era and the only arm inside
the bound on the earlier one*, **not** as the right setting — a future window is as likely to prefer
MA50.

### 28.5 E45 — the Donchian pair: the winner collapses by 95 pp, and the protocol earns its keep

Five entry/exit pairs from the 2026-08-15 selection grid, re-scored under the **owner's** objective
rather than the original criterion (which included time coverage, since discarded).

| entry / exit | 2020-2022 | rank | 2023-2026 | DD | rank |
| --- | ---: | :-: | ---: | ---: | :-: |
| **20/5 (incumbent)** | +138.7901 % | 2 | **+211.5164 %** | **−13.1127 %** | **1** |
| 20/10 | +134.0642 % | 4 | +203.2695 % | −12.4661 % | 2 |
| **40/20** | **+154.7998 %** | **1** | **+116.0085 %** | **−16.5419 %** | **5** |
| 40/10 | +128.0052 % | 5 | +118.2710 % | −15.4507 % | 4 |
| 60/20 | +134.1445 % | 3 | +121.1382 % | −13.5021 % | 3 |

**The selection winner goes from first to last.** On 2020-2022, 40/20 beat the incumbent by **+16.01 pp
with an identical drawdown** — the first candidate this session to beat it inside the owner's band. On
2023-2026 it returns **+116.0085 % / −16.5419 %**: the return target missed by **83.99 pp** and the
drawdown **outside** the band, while the incumbent does +211.5164 % / −13.1127 %. **A 95.51 pp reversal.**

**The selection rule had degenerated, and that is why.** All five arms share the *identical* drawdown
(−14.9840 %), because 2020-2022's maximum drawdown is a **grid** event a trend parameter cannot touch
(`2020-2022-max-drawdown-is-a-grid-event-insensitive-to-trend-sizing`). A constraint every candidate
satisfies and none can violate discriminates nothing, so "highest return subject to the band" collapsed
to **"take the maximum"** — the most overfitting-prone rule available. E43 and E44 each had a binding
bound doing real work; here it did none.

**And the confirmation window caught it.** Without phase 2 the recommendation would have changed to 40/20
on the strength of +16.01 pp on one window, and the strategy would have missed the owner's target by
84 pp on the window the owner actually asked about. This is the clearest demonstration in this document
of why a selection surface and a confirmation surface are kept apart — and it is worth more than the
experiment's result, because the experiment's result is "do not change anything".

**Predictions: 2 of 4.** "The incumbent is not beaten inside the band on the selection window" was
**refuted** (it was, by 16.01 pp); "entry length matters more than exit length" was confirmed on the
canonical comparisons (6.06 pp against 4.73 pp) but reverses if a different pair is compared, so the two
interact; "the shortest exit has the most legs and the shortest hold" confirmed; "2023-2026 favours a
longer entry" wrong — the confirmation window's best entry is the *shorter* 20.

### 28.6 Three experiments, one pattern: exposure transfers, selection does not

| experiment | family | selection → confirmation ranking | outcome |
| --- | --- | --- | --- |
| **E43** `stop_atr_mult` | **exposure** dial (size ∝ 1/mult) | `1.0>1.5>2.0>3.0` → same | **transfers** |
| **E44** `TREND_MA_FILTER` | **selection** rule (which breakouts become legs) | `50>0>200>300` → `200>50>300>0` | **reverses** |
| **E45** entry/exit pair | **selection** rule | `40/20>…` → `…>40/20` | **reverses, −95.5 pp** |

Three independent families, one direction. **The parameter that transfers is the one whose only effect is
*how much*; the two that reverse are the ones that change *which trades exist*.** That is now a pattern
with three points rather than a single observation, it agrees with §13a's record of six BTC-grid entry
gates that each flipped sign between eras, and it predicts where further work on this history will and
will not pay: sizing questions answer, entry-rule mining does not.

**And the incumbent survives all three** — not because it was shown optimal (it was beaten on a
selection window twice out of three) but because it is the only member of each family that keeps the
drawdown inside the owner's band on both windows.


## 27. How much of the time is the account flat, and why

Measured from the legs' own start/end times (`flat_time.py` and `flat_cause.py`). The allocator holds
at most one leg at a time, so the durations sum without double counting and the complement is time
with no position open.

| window (recommended configuration) | in market | flat | gaps | longest gap | flat time in gaps > 30 d |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2023-2026 | **64.2 %** (849.9 d) | **35.8 %** (473.1 d) | 66 | 23.3 d | **0 %** |
| 2020-2022 | **56.3 %** (616.7 d) | **43.7 %** (479.3 d) | 42 | **81.7 d** | **40 %** |

**Where the exposure sits, 2023-2026**: grid 34.8 % and trend 29.4 % of the calendar; by coin BTC
45.1 %, ETH 11.5 %, SOL 7.6 % (SOL trend only — its grid is disabled). The early window has the reverse
mix: trend 34.5 % against grid 21.8 %.

**The flat time is signal-driven, not calendar-driven.** That is the question worth asking, because
idle time caused by a session calendar and idle time caused by entry rules refusing are different
problems. Enumerating the engine's own schedule (`scheduler.py`: BTC grid weekly, ETH and SOL grid
every 3 days, trend daily at 00:05 UTC) over every gap:

| window | flat days | scheduled decisions inside the gaps | per flat day |
| --- | ---: | ---: | ---: |
| 2023-2026 | 473.1 | **879** (62 BTC grid, 162 ETH grid, 162 SOL grid, 493 trend) | **1.9** |
| 2020-2022 | 479.3 | **878** (68 / 160 / 160 / 490) | **1.8** |

So the account is not idle because there was nothing to decide; it is idle because **every one of
~1.8 scheduled decisions per flat day declined to open a leg**. Deducting the 162 SOL grid decisions
per window — which the configuration removes administratively rather than by signal — leaves ~717
genuine declines in each window, still about 1.5 per flat day.

**One gap is worth naming.** The early window's 81.7-day flat stretch runs **2020-01-28 → 2020-04-19**
and contains **150 declined decision points**, 82 of them daily trend decisions. That period contains
the March 2020 crash, so the system was flat across it and the early window's drawdown is formed
elsewhere. This is a statement about where the configuration's risk sits, not a claim that it
"avoided" the crash — it declined to participate, and the same rules would have to decline again for
the same reason.

**A regime difference worth noting.** The later window's flat time is *dispersed* (66 gaps, longest
23 days, none over a month) while the earlier window's is *concentrated* (42 gaps, 40 % of flat time in
gaps longer than 30 days). Same strategy, same schedule; the entry rules simply find fewer qualifying
sessions in 2020-2022.

## 29. The production surface: what the owner decided, what changed, and what the server would run

The owner's instructions on 2026-09-16 were: merge, do not move venue (run on SODEX), treat the capital
basis as immaterial (only the percentages are measured locally; the real size follows the server's
balance), switch the SOL grid off if it helps, and decide the inert config keys myself. This section
records what that produced — including the measurement that the merge made possible.

### 29.1 What was merged

| what | where | suite |
| --- | --- | --- |
| R1 log-event collision, live + replay (`main` could not log `data_not_ready` at all) | `fix/log-event-kind-collision` → `main` `c986284` | 815 passed |
| the per-coin grid switch and the wired trend lookbacks | `feat/prod-surface` → `main` `b3a8e20` | 833 passed |
| the run-manifest writer, the logger shim, and the research state the stored arms actually ran with | `research/e6-btc-band` `2a89690` (branch only) | 821 passed / 1 pre-existing |

R2 and R5 stay on the research branch because **neither has a `main`-side effect**: R2 lives inside the
`ETH_SLOWVOL_GATE` hook, and R5's `/8` was in a funding helper only that branch has. `main`'s
`mock_execution.py` charges `client.accrue_funding(self.funding_hourly)` directly — there is no `/8` to
fix, and no real-funding path at all.

### 29.2 The config now describes what the system does

`trend_leg.entry_exit.{entry_donchian,exit_donchian,ma_filter,long_only}` were read by **no code** while
`trend_signals` hardcoded 20 / 5 / 200. They now reach the signal path as a frozen `TrendLookbacks` whose
defaults reproduce the literals byte for byte, and **the equivalence is measured on real data rather than
asserted**: loading HEAD's `signals.py` from git as a second module and comparing `trend_signals` over
real snapshots from `data/market.db` at 2020-10-01, 2021-06-01, 2022-11-09 and 2026-01-05 gives identical
dicts on every coin and every field.

`symbols.<COIN>.grid.enabled` (default true) is the live counterpart of the replay's `--disable-grid`,
which is how every E41 arm expressed "SOL grid off" and which had **no production equivalent**: the only
way to stop a coin's grid on the server would have been to delete the symbol, which would also have
deleted that coin's trend leg. A disabled grid still evaluates and records its decision, so the log and
dashboard still show what it would have done; it simply cannot deploy, and therefore cannot preempt an
active trend through `grid_signal_priority`.

**Integration-checked, not just unit-tested** — the unit tests call the engine directly, but
`replay_engine` builds the engine from the config file, and a key read from the wrong place would pass
them and still trade SOL on the server. Two runs over 2024-01-01..2024-07-01, same inputs, one config key
apart:

| | SOL grid legs | SOL trend legs | strategies present | return / max DD | fills |
| --- | ---: | ---: | --- | --- | ---: |
| `SOL.grid.enabled` absent (on) | **4** | 1 | includes `SOL_grid` | +34.9213 % / −11.1415 % | 451 |
| `SOL.grid.enabled = false` | **0** | 1 | no `SOL_grid` | +37.1443 % / −10.2879 % | 346 |

The SOL *trend* leg survives in both, which is the property the switch was built for. (An earlier
attempt over 2021-01-01..2021-07-01 was **inconclusive and is recorded as such**: the SOL grid deployed
zero times there even with SOL enabled, so the two runs were identical. A switch check needs a window
where the thing being switched actually fires.)

Three keys were removed from the local config rather than given invented functions:
`capital.per_leg_min_notional_usd`, `capital.max_leverage` and `fees.funding_mode` — the grid's notional is
`capital.initial_total_usd × leverage`, the trend's leverage cap is the code constant
`risk_budget.DEFAULT_TREND_MAX_EFFECTIVE_LEVERAGE = 2.0`, and funding mode is a backtest-accounting
concept with no live counterpart. `leverage` keeps its `int()` truncation deliberately, because E38's
config says `1.8` and every stored arm ran at `1`; changing the parse would silently invalidate them.

### 29.3 What the server would have run, measured

The frontier's numbers were produced at `leverage 1` with `risk_per_trade 4 %` — not at the local config's
`3` and `1 %` — so "the recommended configuration" and "the configuration in the file" were never the same
thing. Asked directly by the owner's plan to run on SODEX, the difference is now measured, on the same
research-branch replay with the same live-like accounting (real funding rows from `data/market.db`, signed)
and identical inputs:

| configuration | 2020-2022 | 2023-2026 |
| --- | --- | --- |
| **local config as written** (`leverage 3`, risk 1 %, SOL grid on) | **−10.3746 % / −50.4247 %** | **+129.8629 % / −13.8418 %** |
| local config, SOL grid off | −11.3199 % / −50.4247 % | +145.9692 % / −10.4156 % |
| `leverage 1` + risk 4 %, SOL grid on | +108.9776 % / −20.0263 % | +194.3907 % / −13.2292 % |
| `leverage 1` + risk 4 %, SOL grid off | +108.6927 % / −20.0263 % *(stored E41 arm)* | +211.5164 % / −13.1127 % *(stored E41 arm)* |
| the same, plus the ETH slow-vol gate | +138.7901 % / −14.9840 % | +211.5164 % / −13.1127 % |

**Three things follow, and none of them is a nuance.**

1. **The sizing in the file is the dominant risk decision, and it was the wrong one.** `leverage 3` puts
   1,200 U of grid notional behind a 400 U basis. On 2020-2022 that is **−50.42 %** drawdown against
   **−20.03 %** at `leverage 1`, and on 2023-2026 it is **+129.86 %** against **+211.52 %** — worse on both
   axes in both windows. Correcting `leverage` to 1 and `risk_per_trade` to 4 % is worth **+119.35 pp of
   return and 30.40 pp of drawdown** on the early window and **+64.53 pp of return** on the late one, and
   it is a two-number config change with no code involved.
2. **The SOL grid is not free on either window, and it is clearly bad on the one the owner asked about.**
   With the local config, switching it off costs **−0.95 pp** on 2020-2022 (drawdown unchanged to four
   decimals) and gains **+16.11 pp of return and 3.43 pp of drawdown** on 2023-2026. This is consistent
   with the existing ledger row that no single-coin ablation satisfies both windows, and it is why the
   switch was built rather than the coin being deleted.
3. **The measured candidate reproduces a stored arm.** `leverage 1` + risk 4 % with the SOL grid on gives
   +108.9776 % / −20.0263 % on 2020-2022, against the stored gate-off arm's +108.6927 % / −20.0263 %: the
   drawdown is identical to four decimals and the +0.285 pp return gap is the SOL grid, which the same
   measurement values at +0.945 pp on the other configuration. On 2023-2026 the combination checks out too:
   194.39 pp (measured, SOL on) + 16.11 pp (measured SOL effect) = 210.50 pp against the stored arm's
   211.52 pp. Two independent paths agreeing on a stored number is the strongest cross-check this line has
   for a configuration change.

**What the owner therefore has, as of this commit**, after the config change applied on 2026-09-16
(`leverage 1`, `risk_per_trade 0.04`, `SOL.grid.enabled = false`, three inert keys removed):

| window | expected | target |
| --- | --- | --- |
| 2020-2022 | +108.6927 % / −20.0263 % | return met; **drawdown misses the 10–15 % band by 5.03 pp** |
| 2023-2026 | +211.5164 % / −13.1127 % | **met on both axes** (+11.52 pp of return margin) |

**The one remaining gap is the early window's drawdown, and one lever closes it: the ETH slow-vol gate.**
It takes 2020-2022 from −20.0263 % to −14.9840 % and from +108.69 % to +138.79 %, and it is inert on
2023-2026 (arm 6 is bit-identical to arm 2). It is **not deployable today**: the gate is a research-branch
hook that reads a precomputed date→flag CSV, precisely because the signal path only receives about 208 days
of hourly bars and cannot compute the expanding percentile itself. Shipping it means deciding what a live
gate does at the edge of its data — extend the history, or use a rolling percentile instead of an expanding
one — and that is a change of meaning which needs its own measurement. **That is the highest-value next
task, and it is a research task, not a port.**

### 29.4 Two smaller items found on the way

- **`capital.note` is stale — and it is NOT corrupted (a correction to an earlier draft of this
  section).** It records, in Chinese, that the initial capital is configured as 400 U, that the old
  position is kept, and that 3x leverage implies a maximum single-leg notional of 1,200 U. §29.3 replaces
  that sizing with 1x / 400 U, so the note is out of date. The earlier draft called it "corrupted" because
  it printed as `���` here: that was the **GBK console** failing to render valid UTF-8, not the file. The
  note has 27 CJK codepoints out of 45 characters and **no** U+FFFD at all. The owner's text is left
  untouched because it is his, and the numbers above supersede it — not because the file was damaged.
- **The switch check's wall-clock timings are not evidence.** The first run of each pair is slower because
  it populates `output/dataset_cache`; measured pairs differ by 2-3x for that reason alone, not because the
  switch reduces work. The leg counts and the reports are the evidence.

## 30. Leverage, liquidation and whether this is worth running — asked directly, measured

Three owner questions, three measurements: *at 5x, does the stop fire before liquidation or after?*, *is
this worth trading compared with what else is available?*, and *give me the leg-level numbers*. The first
one turned up a defect, so it comes first.

### 30.1 The engine does not model liquidation, and does not check it

`MockExecution` has no liquidation concept at all, and neither does `replay_engine`: **every backtest in
this document assumes the stop is reached and executes.** The live path reads the venue's
`liquidation_price` (`sodex_client.py:974`), the dashboard displays it (`dashboard.py:91`), and **nothing
acts on it** — no guard, no reduce, no alert threshold. So "the stop protects us" is an assumption in every
number above, and the one thing that can lose the account is the one thing nobody measures.

### 30.2 The stop fires first for the grid; for the trend leg it depends on the entry

Isolated margin liquidates at roughly `1/L` of adverse price movement (before maintenance margin), so a stop
farther than `1/L` **cannot** fire first. Measured over the entries the replays actually took:

| leg | stop distance / entry price | 3x | 5x | 10x | 20x |
| --- | --- | --- | --- | --- | --- |
| **trend**, 2020-2022 (34 entries) | min 4.39 %, median 12.27 %, **max 26.33 %** | 0/34 | **3/34 (8.8 %)** | 24/34 (70.6 %) | 33/34 (97.1 %) |
| **trend**, 2023-2026 (47 entries) | min 4.31 %, median 8.74 %, **max 19.66 %** | 0/47 | 0/47 (widest 19.66 %, 0.34 pp of room) | 20/47 (42.6 %) | 45/47 (95.7 %) |
| **grid** (all windows) | disaster stop at band width + 6 % = **8.0–12.0 %** | stop first | stop first | marginal | no |

- **The grid's stop is first, with room.** Its disaster stop is a price trigger 6 % beyond one band edge
  (2–6 % wide), so it fires at an 8–12 % adverse move, while liquidation needs `1/L` *from the average
  entry* — and the grid's inventory is only ~60 % built at that point with the average entry above the
  trigger, so the loss at the stop is a fraction of the margin. The grid's real risk is not liquidation but
  **how much equity one stop event costs**, which the engine's own stress cap bounds (below).
- **The trend leg is the exposed one, because it enters at full size,** so `1/L` compares directly with
  `2 x ATR / price`. At 3x every measured entry stops out first. **At 5x, 8.8 % of the 2020-2022 trend
  entries would be liquidated before their stop** (widest stop 26.33 % against a 20 % liquidation
  distance). On 2023-2026 no entry is preempted at 5x, but the widest is 19.66 % — **0.34 pp of room**.
  From 10x, most entries are liquidated first.

### 30.3 Above the stress cap, leverage buys no size — only a closer liquidation

`risk_budget` caps the grid notional so its own stress loss (a 12.36 % adverse move with 60 % inventory)
stays within `DEFAULT_GRID_MAX_STRESS_LOSS_PCT = 0.20` of equity. Measured:

| configuration | requested notional | allowed notional | capped entries | estimated stress loss |
| --- | --- | --- | --- | --- |
| `leverage 1` (recommended), 2020-2022 | 400 | 400 (1.000) | **0/66** | mean **4.86 %**, max 7.52 % of equity |
| `leverage 1`, 2023-2026 | 400 | 400 (1.000) | 0/89 | mean 3.71 %, max 6.94 % |
| `leverage 3` (as written), 2020-2022 | 1,200 | 961.6 mean (**0.801**) | **58/68** | mean **19.72 %**, max **20.00 %** |
| `leverage 3`, 2023-2026 | 1,200 | 1,196.9 mean (0.997) | 5/97 | mean 12.73 %, max 20.00 % |

**At `leverage 3` the cap is the binding constraint and the risk dial is pinned at its ceiling**; at
`leverage 1` the same grid runs at a quarter of that stress level and is never capped. And because
`leverage` simultaneously sets the *venue* leverage (`set_leverage(symbol_id, config.leverage)`), raising
it above the point where the cap binds **does not enlarge the position — it only reduces the margin per
unit and pulls the liquidation price closer.** That is the clean answer to "what if I use 5x": above
roughly 2.4–2.7x the grid stops growing, and every extra turn of leverage is pure liquidation risk. The
measured optimum is 1, and the user's own −65 %-at-5x estimate is consistent with it: a −65 % account
drawdown is a ~13 % adverse price move, while liquidation needs ~20 % — **so −65 % is not yet liquidation,
but it is far past the point where the stop should have fired.**

### 30.4 Is it worth running? The honest comparison

Risk-adjusted, against holding the same assets over the same windows (buy-and-hold from the market DB) and
against the published crypto-quant peer group:

| | recommended config A | recommended config B | BTC hold A | BTC hold B | ETH hold A | ETH hold B | crypto quant median |
| --- | --- | --- | --- | --- | --- | --- | --- |
| total return | +108.69 % | +211.52 % | +129.77 % | +279.79 % | +815.66 % | +57.35 % | — |
| CAGR | **27.79 %** | **36.87 %** | 31.96 % | 44.58 % | 109.21 % | 13.34 % | single-digit to low-double-digit (2025 median +3.2 %) |
| max drawdown | **−20.03 %** | **−13.11 %** | −76.67 % | −52.97 % | −79.35 % | −67.55 % | **−20.7 %** |
| Calmar | 1.39 | 2.81 | 0.42 | 0.85 | 1.38 | 0.20 | — |
| Sharpe | ≈1.25 * | ≈2.08 * | — | — | — | — | **1.53** |

\* upper bound: the replay stores equity only at leg boundaries, so the volatility is understated.

Sources for the peer figures: [Crypto Fund Research, market-neutral and arbitrage crypto
funds](https://cryptofundresearch.com/market-neutral-crypto-funds/) (117 quant/algorithmic funds, median
Sharpe 1.53, median max drawdown −20.7 %; 2025 quant median +3.2 % while the average crypto fund lost
7.2 %, and Pythagoras reportedly +8 % in 2022 when the average crypto fund lost 40.6 %).

**Reading of that table.** The strategy's return is *below* simply holding BTC or ETH in both windows; what
it sells is the drawdown, at 3.8x (A) and 4x (B) better than BTC and with a Calmar of 1.39/2.81 against
0.42/0.85. Its drawdown is the same order as the median crypto quant fund's (−20.7 %) while its return is
above that median — but the peer numbers are live money and ours are a backtest of reused windows, so the
comparison bounds the *plausibility*, it does not establish the result. Three further qualifications are
already measured rather than suspected:

1. **Real execution costs do not leave the target intact.** Under the E42 stress model the recommended
   configuration returns **+172.9123 % / −11.9907 %** (moderate) and **+138.0179 % / −11.4905 %** (severe)
   on 2023-2026 — missing the owner's +200 % by **27.09 pp** and **61.98 pp** — and 1 bp of turnover is
   worth 3.0552 pp.
2. **There is no forward evidence at all.** Nothing schedules the prospective track; the live path could not
   even log a `data_not_ready` event until 2026-09-16 §25.7.
3. **The early window's drawdown still misses the owner's own band** (−20.03 % against 10–15 %), and the
   only measured lever that closes it — the ETH slow-vol gate — is not deployable today (§29.3).

**Therefore: worth running small, not worth running large yet.** A dry-run or minimum-size live period is
the only way to replace assumptions 1–3 with measurements, and the liquidation guard in §30.1 has to exist
before any position is opened, because that is the one failure mode that does not appear in any number in
this document.

### 30.5 The guard, built and verified — and what it still does not cover

§30.1 named the defect and §30.2 measured the exposure; both were reported before anything was built. This
is what was built, and the two checks that decide whether it is worth having.

**Entry guard (fail closed).** `liquidation_guard()` in `risk_budget.py` refuses a position whose stop
would consume more than `risk_budget.liquidation_safety_fraction` (default **0.5**) of its own margin:

```
ratio = inventory_fraction x stop_move_pct / (1 / venue_leverage - maintenance_margin_rate)
allowed  iff  ratio <= safety_fraction
```

The trend leg enters at full size, so `inventory_fraction = 1`; the grid uses the fraction of its notional
that its own stress model expects to be built (`lock_levels / levels`, ~0.6), which is why the grid
tolerates far more leverage than the trend leg before the guard objects. `_start_trend` and `_start_grid`
now log the guard's numbers on the `trend_risk_budget` / `grid_risk_budget` event, refuse the entry when it
is not allowed, write `reason: liquidation_risk` into the signal cache, and notify. The 0.5 buffer is a
choice, not physics: at 0.5 the stop must sit at most half the way to liquidation, and it is exposed as a
config key precisely because someone may want the physical criterion (1.0) instead.

**Live distance check (act).** `_check_liquidation_distance()` runs first in `_check_risk()` for any open
leg. It reads the venue's `liquidation_price` and, when that is **nearer than the leg's own stop**, closes
the leg (`liquidation_guard`) instead of waiting for a stop that can never fire. For the grid it measures
against the boundary the open inventory is exposed to (lower boundary when long, upper when short), and it
treats a flat grid as having nothing to liquidate. When the venue reports no liquidation price — the mock
does not — the check is a no-op, which is what keeps the replay path unchanged.

**Verified in both directions, with replays rather than arguments.** Three runs over
2021-01-01..2021-07-01 on the shipped configuration:

| run | leverage | safety | return / max DD | legs | `liquidation_risk` skips |
| --- | --- | --- | --- | --- | --- |
| guard default | 1 | 0.5 | −12.8054 % / −19.6649 % | BTC_t 3, ETH_g 14, ETH_t 4, SOL_t 1 | none |
| guard effectively off | 1 | 1e9 | −12.8054 % / −19.6649 % | identical | none |
| guard default | 5 | 0.5 | −21.4255 % / −37.0696 % | BTC_t 1, ETH_g 14 | **42 trend** |

- **The no-op is proven, not assumed.** Default versus effectively-off at 1x agree on every performance
  field and on all 66 events; the events differ in exactly one field, `safety_fraction`, which is the
  configured limit itself (`0.5` against `1e9`). Nothing else in either report moves.
- **The positive control fires.** At 5x the guard refuses **42** trend entries — leaving 1 BTC trend leg
  where the unguarded configuration would have had 3 and 4 ETH trend legs — and long before that, the
  measured 2020-2022 tail is exactly the population it refuses (stops of 19.66–26.33 % against a 20 %
  liquidation distance). The grid is *allowed* at 5x, correctly: its stop is 12.36 % adverse against a
  19.5 % liquidation distance, a ratio of 0.38.
- 22 unit and engine tests live in `live_trading/tests/test_liquidation_guard.py`, including the boundary
  cases (a ratio of exactly 0.5 passes, one basis point beyond fails), the maintenance-margin correction,
  and the live check's three outcomes.

**What this still does not cover — stated so nobody reads the guard as complete.**

1. **The replay still has no liquidation model.** An already-open position cannot be liquidated in a
   backtest. The entry guard makes that unreachable *for a position the guard admitted*, and the live
   distance check covers the case in practice, but a configuration that would liquidate is now silently
   *refused* rather than *charged*, so backtests of high-leverage configurations are optimistic in a new
   way: they show fewer trades, not bigger losses. `main`'s stored numbers are unaffected (see below).
2. **The maintenance-margin rate is an assumption** (`0.005`), not the venue's published schedule. The
   venue's real maintenance tiers would tighten the limit; nothing here reads them.
3. **Fees, funding and ADL are not in the criterion.** Liquidation distance is computed from margin alone.
4. **The guard knows the *contract* leverage, not the account's actual margin.** If the venue raises
   requirements on an open position, only the live check catches it — once per tick, not continuously.
5. **A refused entry is a silent strategy change** at higher leverage. At the shipped `leverage 1` nothing
   is refused (the widest measured stop is 26.33 % against a ~99.5 % distance), which is why this is a
   no-op today; at 3x and above it starts removing the wide-stop tail, and that is a strategy decision the
   owner should make explicitly rather than inherit from a guard.

## 31. The deployable ETH gate: computed where the data already is, and the two defects its wiring exposed

The owner asked whether the gate must be a CSV ("一定要用csv吗，用数据库不行吗"). It must not, and it no
longer is. `E36-gate-deployable/build_gate.py` had already built the *deployable* form of the rule — a
trailing 1500-observation window instead of E11's expanding percentile — and validated it against the
research form: **95.34 %** day agreement, **zero** days where the expanding form fires and the trailing one
does not, and **zero** ETH grid legs in either target window where the two disagree. What was missing was
the wiring, not the statistic.

### 31.1 What it is now

`live_trading/slowvol_gate.py` computes the flag in-process from daily candles the system already reads:

* `vol90` = 90-day rolling standard deviation of daily returns;
* percentile = share of the trailing window strictly below the most recent observation;
* flag = percentile > 2/3, read at the last bar **closed** at the decision — E11's D-1 rule;
* configuration under `symbols.ETH.grid.slowvol_gate` (`enabled`, `trailing`, `min_obs`, `vol_window`,
  `quantile`); absent means off, which is how every stored arm was measured;
* **fail closed**: with the gate enabled and its history unavailable or unusable, the ETH grid does not
  deploy and the reason is logged. A gate that cannot be evaluated must not run ungated — the audit's F5
  lesson.

There is **no file**: no CSV to refresh, nothing to go stale, nothing to expire on a 50 GB disk. The engine
fetches the daily history only when the gate is enabled, so the common path is unchanged.

### 31.2 It reproduces the measured CSV exactly, on both paths

| comparison | result |
| --- | --- |
| flags, day by day over the CSV's whole range, same candle source | **3,072 of 3,072** comparable days agree; no gated day missed, no extra day gated |
| through the provider path the replay actually uses, 2020-2022 | **1,096 of 1,096** decision days, comparing the decision on day D with the CSV row for D-1, which is what the CSV-reading hook did |

### 31.3 End to end: the stored leg pair is reproduced

2020-01-01..2023-01-01, main's code and baseline funding accounting, the only difference being the gate
section of a config copy:

| run | ETH grid legs | return / max DD | fills |
| --- | ---: | --- | ---: |
| gate enabled | **22** | **+154.8167 % / −14.4114 %** | 1,420 |
| gate disabled | **35** | +121.9170 % / −17.1229 % | 1,593 |

22 gated against 35 ungated is the stored E41/E36 pair exactly, so the gate's measured effect carries over
without re-measurement: in this accounting it is worth **+32.90 pp of return and 2.71 pp of drawdown** on the
early window (the research-branch accounting measured +30.10 pp and 5.04 pp). On 2023-2026 the gate is inert
— **0** of that window's ETH decisions are gated, by both forms of the rule (verified again on the shipped
config: all 34 ETH grid starts there read `slowvol_gate: false`).

### 31.3a What the shipped configuration now measures — both targets met in base accounting

`live_config.json` as of 2026-09-16 — `leverage 1`, `risk_per_trade 0.04`, SOL grid off, ETH gate on, the
liquidation guard active — run end to end on `main`'s code and its baseline funding accounting:

| window | return | max drawdown | target |
| --- | --- | --- | --- |
| 2020-01-01..2023-01-01 | **+154.8167 %** | **−14.4114 %** | positive, and the drawdown is inside 10–15 % |
| 2023-01-01..2026-08-16 | **+205.1102 %** | **−13.3684 %** | **met on both axes** (+5.11 pp of return margin) |

This is the first configuration in the record that **is deployable from the config file alone and meets the
owner's targets on both windows in base accounting** — the frontier's +138.79 %/+211.52 % needed a gate that
existed only as a research hook, and an earlier draft of §29.3 measured the file at −10.37 %/−50.42 %.

**The caveat is the same one §30.4 already recorded, and it is not small:** E42's execution stress removes
**27.09 pp** (moderate, → +172.91 %) or **61.98 pp** (severe, → +138.02 %) from this window, so **under
realistic costs the +200 % target is still missed**, and those stress parameters have never been calibrated
against SODEX's actual fills. The base-accounting pass is a statement about the strategy's arithmetic, not a
promise about the venue.

### 31.4 Two defects the wiring exposed, neither of which a unit test would have caught

1. **The gate read the end of the frame.** The first end-to-end replay gated a decision on 2020-11-18 with
   `as_of = 2023-01-01`, the last bar of the whole window, so every decision inherited the same future value
   and the gate never fired: **35 ETH grid legs where the gated arm has 22**, with `slowvol_gate` false on
   every deployment. `gate_closes_as_of()` now drops anything not closed at the decision, which also drops
   the in-progress bar Binance returns in live trading. Four tests pin it, including one asserting that an
   early decision does not inherit a late spike.
2. **The source decided the gate.** The replay's ETH `klines_1d` was the *resampled 1h* frame, which starts
   2020-01-01; the measured CSV used the market DB's daily candles for **both** markets with perp preferred,
   where perp starts 2019-01-01 and spot 2017-08-17. With a 1500-day trailing window that difference changes
   which days are gated: **13 gated ETH decisions on 2020-2022 with the CSV's source against about 5 with the
   resampled frame**, and the leg count moved 22 → 30. The provider now reads the merged series the CSV used;
   the live guard fetches perp dailies, whose 1500-day window is complete for every decision after 2022-08.
   The two sources differ only for backtests of dates before the window was full, and that is stated in
   `daily_klines_for_gate`'s docstring rather than left to be rediscovered.

### 31.5 What this means for the numbers already published

The gate's effect on 2020-2022 (−20.03 % → −14.98 % drawdown, +30.10 pp of return) was produced through the
CSV hook. The deployable gate implements the same rule from the same source and reproduces the same leg
pair, so those numbers stand **and are now reachable from a configuration file** instead of an environment
variable pointing at an artifact. A run using any *other* daily source would not reproduce them, which is
exactly what the 35-leg run above showed.

## 32. The disk on the server: measured, and bounded where it needed to be

The owner flagged a **50 GB** disk limit and asked for data to be prunable. Measured before changing
anything, because "quant data is big" is an assumption:

| what | size | note |
| --- | --- | --- |
| `data/market.db` | **2.4 GB** | the local market input, gitignored, irreplaceable |
| ... plus two more copies of it | **4.8 GB** | one per worktree and one under `.local-evidence/server-compare/` |
| `output/logs/live_events.jsonl` (main) | **1.0 GB** | grew during a defect, not during normal running |
| `.worktrees/e6-btc-band/output/logs/live_events.jsonl` | **3.6 GB** | the same defect, left running |
| `output/legacy_live_engine_replay_report.json` | 43 MB | replay artifact; live never writes it |
| `output/dataset_cache/*.pkl` | ~0.6 MB total | 10 files, largest 205 KB |
| whole checkout including `.venv` | 13.8 GB | local only |

**Normal live-like growth, measured rather than estimated:** a 31-simulated-day replay wrote **9,461 rows
and 1.2 MB** — **305 rows / 38.5 KB per day, 13.7 MB per year** — and 99 % of those rows are a single event,
`stop_loss_replaced` (the native stop being replaced once per monitoring tick). At that rate 50 GB is
thousands of years of headroom, so the log is not the disk problem in normal operation.

**What fills a disk here is a defect.** The 1.0 GB and 3.6 GB files above are the R1 collision retrying an
unresolvable decision every tick. The application log has rotated at 10 MB x 5 since it was written; the
structured JSONL had **no size limit at all**, and that is the gap that turned a logging bug into a
disk-filling bug.

**Fixed:** the JSONL now rotates like the application log — `live_events.jsonl` plus `.1` .. `.5`, 64 MB per
file, oldest dropped, so the family has a hard **384 MB ceiling**. `max_bytes=0` disables rotation for tests.
Seven tests in `live_trading/tests/test_log_rotation.py` cover the ceiling, the kept-file count, that the
oldest rows are the ones dropped, that the newest event survives a rotation, and that the R1 `kind`-field
guard still fires on the write path.

**Advice that is not code, for the 50 GB server:** keep **one** `data/market.db` and do not copy it per
worktree — this machine is carrying three (7.2 GB) for no benefit; do not run replays there (each report is
tens of MB and they are not live operation); the gate and its history now need **no file at all** (§31); and
the only unbounded writer left, the JSONL, is capped.

## 33. Forward evidence: what dry-run can answer, and how long each question needs

Asked directly — *how long does dry-run need, and can live trading just start?* — and both halves are
measurable from the shipped configuration's own event rates rather than from opinion.

### 33.1 Dry-run cannot answer the execution question at all

`dry_run = true` **places no orders**. It therefore observes nothing about fills, slippage, maker/taker mix,
funding, or order rejections. What it does observe: data freshness and symbol resolution, that decisions are
evaluated at their scheduled times, the gate's behaviour, process stability over wall-clock time, and log
volume. That is **plumbing**, and it is answered in days, not weeks — a one-week dry-run contains an expected
**0.6 legs** (see below), so it usually contains no trade at all.

The execution question — the one E42 says is worth 27–62 pp on the late window — can only be answered by
**minimum-size live orders**, because it is about fills.

### 33.2 How long each statistic needs, from the shipped config's own rates

Rates measured over the two target windows (87 legs / 1,420 fills over 3.00 years, and 135 legs / 2,194
fills over 3.62 years), converted to weeks:

| question | event rate | time to a 95 % chance of observing it | or: resolution reached |
| --- | --- | --- | --- |
| is the plumbing alive | — | hours | — |
| first real fill | 9.1–11.7 / week | **2–3 days** | — |
| systematic execution cost to ±1 bp | 473–606 fills / year | ~100 fills = **9–11 weeks** | ±0.6 pp of return per year (1 bp of a year's turnover is worth 0.62–0.84 pp of initial equity) |
| systematic execution cost to ±0.25 bp | same | ~1,600 fills = **3.4 years** | ±0.15 pp per year |
| any trade at all | 0.56–0.72 legs / week | **4.2–5.4 weeks** | — |
| a grid disaster stop | 0.021–0.071 / week | **10 months (2020-2022 rates) to 2.7 years (2023-2026 rates)** | — |
| a grid-preempted trend exit | 0.13–0.17 / week | 4.5–5.4 months | — |
| a trend exit by its own rules | 0.077–0.079 / week | ~9 months | — |
| the annual return target | — | **≥ 1 year** | annualising 3 months of a strategy that is flat 36–46 % of the time estimates almost nothing |
| the drawdown band | — | **needs a stress regime to occur** | the measured −13 % to −14 % troughs formed over months |

### 33.3 Which forward questions are statistically answerable, and which are not

Using the dispersion of per-leg P&L as a percentage of equity at entry (sd **4.45 pp** on 2020-2022, **3.35 pp**
on 2023-2026), the legs needed to detect a mean shift at 80 % power and 5 % significance are `7.85 (σ/δ)²`:

| to detect | legs needed | at 29–37 legs/year |
| --- | ---: | --- |
| a **1 pp** shift in mean per-leg P&L | 88–155 | **2.4–5.4 years** |
| a **25 %** degradation of the mean | ~1,800 | **48–62 years** |

**So "does the forward mean leg P&L match the backtest?" is not a practical test** — the per-leg statistic is
too noisy at any horizon a person will wait. Forward validation has to be about things with far less
dispersion or a binary outcome: fills and their cost (§33.2), whether venue-side stops exist, whether the
process survives, whether decisions fire on schedule — plus one coarse check, "is the account's equity path
in the same region as the backtest", over a year or more.

### 33.4 Can live trading start directly?

**Technically yes, and the safety scaffolding that was missing is now in place:** real orders need both
`--live` and `runtime.live_confirm = true`; order size is validated against the venue's own `stepSize`,
`quantityPrecision` and `minNotional` and **fails loudly** rather than mis-sizing (`execution_semantics.py`);
at `leverage 1` the new liquidation guard never binds (1/L ≈ 99.5 % against stops of 4–26 %) and the live
distance check runs every tick regardless; and the log is bounded.

**One gap should be closed first, and it is operational rather than strategic.** The trend leg has a
venue-side stop (`wkg-sl-…`, re-asserted by `_ensure_trend_stop`), but **the grid has none**: its disaster
stop is a price trigger evaluated in `_check_grid_risk` on every tick, so grid inventory is protected only
while the process runs. The repository contains **no** systemd unit, cron entry, `nohup` wrapper or
supervisor — nothing that restarts the process — and the engine's own tick is 120 s with a leg open. A dead
process during a grid session means directional inventory with no stop, and that is the largest unhedged
operational risk in a first live run.

**Still unverified against the venue, to be measured rather than assumed:** the real fee tier and maker fill
share (1 bp of turnover = 0.62–0.84 pp of return per year), real funding versus `main`'s constant baseline
funding in replay (only the research branch has signed real funding), and E42's stress parameters, which have
never been calibrated on SODEX fills.

**Minimum size has a floor.** The grid divides its notional across 10 levels, so each resting order is
`capital / 10`; with a 5 USDT venue minimum that puts the smallest faithful run at roughly **50–100 U of
basis** (per-level 5–10 U), not the 400 U the backtests assume — and `capital.initial_total_usd` scales both
the grid notional and the trend leg, so the run stays representative at that size.

## 34. Capital utilisation: the objection is right, and raising `leverage` raises the wrong leg

The owner's objection — *"1x utilisation is not enough"* — is correct on the facts, and more so than a
first pass measured: an earlier version of this section divided by the wrong denominator and reported
0.478x / 0.517x as the over-window figures. Those are the *while-deployed* figures. `_utilisation_frontier.py`
recomputes both correctly, and measuring it turned
up something more useful than the utilisation number itself.

### 34.1 The account is half idle, and that is measurable

Time-weighted planned notional as a fraction of equity, from the shipped configuration's own deployments:

| window | utilisation over the window | while deployed | time in market | flat |
| --- | --- | --- | --- | --- |
| 2020-2022 | **0.269x** | 0.478x | 56.3 % | 43.7 % |
| 2023-2026 | **0.332x** | 0.517x | 64.2 % | 35.8 % |

The shortfall has three named causes: the strategy is flat for a third to a half of all days; the engine's
own 20 %-of-equity stress cap trims the grid whenever volatility rises (grid deployments average 0.63x and
0.56x of equity); and the trend leg is ATR-risk sized, so it enters at 0.36x-0.46x of equity against a 2x
cap. So "1x" is the *headline* ratio, never the average exposure.

### 34.2 Raising `leverage` buys utilisation for the leg that loses money

`leverage` scales the **grid's** notional request (`capital.initial_total_usd x leverage`) while the trend
leg is sized by `risk_per_trade` of equity — so the same dial that raises utilisation also changes *which
leg* gets the capital. Measured, same windows and accounting:

| configuration | grid: utilisation while deployed / P&L | trend: utilisation while deployed / P&L | result |
| --- | --- | --- | --- |
| shipped, `leverage 1`, risk 4 % (2020-2022) | 0.658x / **+13.96 USD** | 0.365x / **+605.31 USD** | +154.8167 % / −14.4114 % |
| old, `leverage 3`, risk 1 % (2020-2022) | **2.893x** / **−117.63 USD** | **0.096x** / +76.13 USD | **−10.3746 % / −50.4247 %** |
| shipped (2023-2026) | 0.546x / +129.33 USD | 0.483x / **+691.11 USD** | +205.1102 % / −13.3684 % |
| old (2023-2026) | 1.900x / +373.65 USD | 0.121x / +145.80 USD | +129.8629 % / −13.8418 % |

**Leverage 3 bought +0.83x of utilisation on 2020-2022 and +0.59x on 2023-2026, and paid −165 pp and
−75 pp of return for it, plus 36 pp of drawdown on the early window.** The mechanism is not subtle: it
quadrupled the grid's deployed utilisation (0.66x → 2.89x) and *cut the trend's to a quarter* (0.365x →
0.096x), and the trend is the return engine — it contributes +605 USD (early) and +691 USD (late) against
the grid's +14 USD and +129 USD. **Raising the multiple put the capital into the leg that loses money on the
early window and starved the leg that makes it.**

### 34.3 What the objection should change

* **The lever for utilisation is the trend's risk, not the multiple.** `risk_per_trade` is 4 % of equity and
  the trend deploys only 0.365x-0.483x of it; raising it is what puts idle equity into the profitable leg.
  Two measurements are running to price that: `leverage 2` and `risk_per_trade 0.06`, each on both windows
  (`.local-evidence/strategy-research/_utilisation_levers.py`), reporting utilisation bought against
  drawdown paid.
* **The grid's utilisation belongs to its stress cap**, not to the config. The cap allowed 1.09x on
  2020-2022 and 0.94x on 2023-2026 even at `leverage 1`; pushing it further is what produced the −50 %.
* **The flat third-to-half is a signal fact, not idle capital.** Using it means a second strategy or more
  than one leg at a time (the pool is K=1 by design), which is a structural experiment and not a config
  change.
* **Two mechanics bound the dial.** `LiveConfig.leverage` floors to an integer, so 1.25x and 1.5x are not
  available today; and in replay the account's initial equity equals `capital.initial_total_usd`, so
  notional/equity can only move in integers. A continuous dial needs a separate notional multiplier — a
  small change, but any utilisation increase is a risk increase and has to be measured like the others.

## 35. The measured utilisation levers: trend risk wins, leverage is dominated

The objection "1x utilisation is not enough" produced two candidate levers, both measured on both windows
from the shipped configuration (`_utilisation_levers.py`, four arms), with the utilisation arithmetic
recomputed correctly afterwards (`_utilisation_frontier.py`):

| configuration | window | return | max DD | utilisation over the window | while deployed | grid / trend split | target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **shipped** `leverage 1`, risk 4 % | A | +154.8167 % | −14.4114 % | **0.269x** | 0.478x | 0.143x / 0.126x | inside the band |
| shipped | B | +205.1102 % | −13.3684 % | **0.332x** | 0.517x | 0.190x / 0.142x | **met** |
| `leverage 2`, risk 4 % | A | +159.6518 % | **−23.3968 %** | 0.419x | 0.746x | 0.293x / 0.126x | DD outside |
| `leverage 2`, risk 4 % | B | +253.4885 % | −14.8995 % | 0.495x | 0.771x | 0.353x / 0.142x | met |
| `leverage 1`, **risk 6 %** | A | **+283.4502 %** | −19.5142 % | 0.311x | 0.553x | 0.123x / **0.189x** | DD outside |
| `leverage 1`, **risk 6 %** | B | **+350.6204 %** | −18.1517 % | 0.372x | 0.578x | 0.158x / **0.213x** | DD outside |
| old `leverage 3`, risk 1 % | A | −10.3746 % | −50.4247 % | 0.709x | 1.307x | 0.679x / 0.030x | fails |

**Leverage 2 confirms §34.2 exactly.** Its utilisation gain lands entirely on the grid (0.143x → 0.293x on
A, 0.190x → 0.353x on B) while the trend leg's is *unchanged to three decimals* (0.126x, 0.142x) — the same
mechanic that made `leverage 3` a disaster, visible one step earlier and without the catastrophe. It buys
+0.150x of utilisation on A for **+4.8 pp of return and +9.0 pp of drawdown** (a −0.5 : 1 exchange), and
+0.163x on B for +48.4 pp and +1.5 pp.

**Trend risk is the right lever, and it is not close.** `risk_per_trade 0.06` moves utilisation only
+0.042x (A) / +0.040x (B) — the gain lands on the trend (0.126x → 0.189x, 0.142x → 0.213x) while the grid's
*falls* (0.143x → 0.123x, 0.190x → 0.158x, because a trend leg occupying the K=1 pool is a grid session not
taken) — and it is worth **+128.6 pp (A) and +145.5 pp (B) of return for +5.1 pp and +4.8 pp of drawdown**,
about **25–30 pp of return per point of drawdown** against leverage-2's ≈0.5 pp on the early window. Per unit
of deployed capital the trend leg earns roughly 4,800 USD of P&L per unit-of-utilisation on 2020-2022
against the grid's 98.

**What that leaves the owner is a band decision, not a utilisation decision.** The shipped configuration
already sits at the top of the owner's 10–15 % band (−14.41 % on the early window, 0.59 pp of headroom), so
*any* utilisation increase breaks it: leverage 2 leaves the band on the early window, and risk 6 % leaves it
on both (−19.51 %, −18.15 %) while returning +283 % / +351 %.

* **Keep the band at 10–15 %:** the shipped configuration is the measured optimum, and its utilisation is
  0.269x/0.332x on average (0.478x/0.517x while deployed). Nothing measured beats it inside the band.
* **Accept ~20 % drawdown:** raise `risk_per_trade` to 6 % and use **+128.6 pp / +145.5 pp** of extra return
  for about 5 pp more drawdown on each window. Do **not** use leverage to get there — leverage 2 is dominated
  by risk 6 % on both windows (lower return *and* higher drawdown on A).
* **Unmeasured intermediate points:** risk 5 % (and leverage 2 with risk 6 %) would fill the frontier between
  the two rows. Given the early window's 0.59 pp of headroom, risk 5 % is unlikely to stay inside 15 % on
  2020-2022, which is the honest expectation to test rather than assume.

**And the frame worth keeping:** utilisation is a poor proxy for capital productivity here. The account is
idle two-thirds to three-quarters of the time-weighted exposure, yet the shipped configuration returns
+155 %/+205 % — because the leg that does run earns a great deal per unit of notional, and the leg that
would soak up more notional (the grid) is the one that loses money on the early window.

## 36. The ablation that refuted the obvious conclusion: the composite beats both of its legs

§34 and §35 left an easy reading — the grid contributes 2.3 % of the early window's P&L, consumes most of the
utilisation, and owns the tail risk, so remove it. The ablation (`_strategy_ablation.py`: all three grids
disabled, everything else from the shipped configuration) says the opposite:

| arm | window | return | max DD | legs | fills |
| --- | --- | --- | --- | ---: | ---: |
| shipped, both legs | 2020-2022 | +154.8167 % | **−14.4114 %** | 87 | 1,420 |
| **trend only** | 2020-2022 | +147.1940 % | **−19.9115 %** | 24 | **47** |
| shipped, both legs | 2023-2026 | +205.1102 % | **−13.3684 %** | 135 | 2,194 |
| **trend only** | 2023-2026 | **+86.6126 %** | **−23.3448 %** | 48 | **96** |

**Removing the grids costs 118.5 pp of late-window return and makes the drawdown WORSE on both windows**
(−19.91 % against −14.41 %, −23.34 % against −13.37 %). So the grid is not a passenger, and the reading in
§34.2 that "the grid contributes almost nothing" was a statement about its *own* P&L, not about its
*contribution to the system*.

**Why it is not a simple "fewer trades" effect.** On the late window the trend-only arm takes *more* trend
legs (48 against 46) and earns far less from them: BTC_trend +188.64 USD against +388.18, ETH_trend +147.82
against +236.84, SOL_trend +9.98 against +78.88. The same leg rules, the same window, materially different
legs — which points at the interaction rather than at either leg:

1. **Pool occupancy.** With grids present, a grid holding K=1 causes trend decisions to be skipped, so the
   *set* of trend legs differs; the ones that survive are not a random subset.
2. **Grid-forced trend exits.** 31 of the late window's trend legs end with `grid_signal_priority` in the
   shipped run; the ablation removes exactly those exits and lets the same trends run to their own rules —
   which turns out to be worse, on both return and drawdown.
3. **Equity feedback.** The trend leg is sized off available margin, so the grid's P&L changes the size of
   every later trend position. On the late window the grid earned money and the trend positions were larger.

**What this changes, and what it does not.** It changes the recommendation: **do not remove the grid**, and do
not judge either leg by its standalone contribution (§34.2's composition table and §35's per-unit
productivity numbers are correct but they are not a decomposition of the system's edge). It does *not* undo
the evidence problems: the composite's advantage lives in an interaction nobody has modelled, which makes it
fragile in a specific way — a change to either leg, to the schedule, or to the sharing rule can move the
result through the interaction rather than through the leg that was changed, and a parameter search over
either leg would be fitting that interaction. The honest summary of §34–§36 is therefore:

* leverage is the wrong way to raise utilisation (§35), and
* the grid is the wrong thing to remove (§36), and
* the thing the strategy actually sells is still **drawdown-compressed directional crypto exposure** —
  CAGR 36.6 % / 36.1 % at −14.4 % / −13.4 %, Calmar 2.54 / 2.70, against BTC's own Calmar of 0.42 / 0.84.

One more thing the ablation makes measurable: the trend-only arm trades **96 fills** over 3.6 years against
the composite's **2,194**, so the fee and slippage line that E42 showed to be decisive belongs almost entirely
to the grid. Any future attempt to fix the cost problem has to fix it in the grid, not in the trend.

## 37. The ETH signal's data path: continuous operation past the frozen cache, and three neighbours

The 2026-09-16 review's four findings were reproduced here before anything was changed
(`_eth_signal_findings.py`), and the two whose magnitude I could check on real data were corrected. All four
are fixed and recorded; this section is the evidence, per finding.

### 37.1 The semantic rank was frozen — the ETH grid would be refused forever

`output/eth_semantic_history.csv` holds **717 sessions ending 2026-08-07**, and `eth_signal` ranked the *last
cached session*, so every decision after that date read the same numbers:

| decision | n_cross_q | ch_slope_q | admission (`n_cross_q >= 0.6`) |
| --- | --- | --- | --- |
| a week after the cache ends | 0.0673 | 0.6731 | **no** |
| a month after | 0.0673 | 0.6731 | **no** |
| three months after | 0.0673 | 0.6731 | **no** |
| a year after | 0.0673 | 0.6731 | **no** |

This is the review's finding, reproduced to four decimals, and it is a **production-breaking** one: backtest
results are fine because the cache covers their windows, and live trading would have refused every ETH grid
deployment while prices updated normally. The fix rebuilds the missing sessions from the hourly frame using
the cached pipeline's own definition (features measured one hour before each session start), and **fails
closed** with `reason: eth_semantic_history_stale` when the gap does not fit the fetched history or the frame
stops before a session. **Nothing is written to disk**, so every stored backtest still reads the same frozen
file, and `run_live.py` prints the cache's lag at startup so the condition is visible rather than inferred
from silence.

### 37.2 The gate needed more prices than one fetch returns

The rule needs `trailing + vol_window + 1` daily prices to produce `trailing` volatility observations, so a
single capped 1500-bar fetch leaves it **90 observations short** (1,409 against 1,499). The review measured
**105 differing decisions in 801 checkpoints** on a synthetic series; on the real ETH series the same defect
produces **4 differences in 927 checkpoints (0.4 %)**, all of them a gate that should have fired and did not:

```
2022-07-14: full=True (obs 1499)  live=False (obs 1408)
2022-09-12: full=True (obs 1499)  live=False (obs 1408)
2022-09-15: full=True (obs 1499)  live=False (obs 1408)
2022-09-21: full=True (obs 1499)  live=False (obs 1408)
```

`required_daily_bars()` states the requirement and `LiveDataGuard.daily_klines_for_gate` now paginates with
`endTime` until it is met, so live and replay compute the rule over the same number of observations. The
replay's own source (the market DB's merged perp+spot daily candles, 3,282 bars) was never short — the defect
was live-only, which is why §31's equivalence check passed: it compared DB to DB.

### 37.3 An enabled but invalid gate config ran the grid ungated

`slowvol_gate_config` collapsed "absent" and "unusable" into the same answer, so a typo in `quantile`
switched the gate **off** and the ETH grid deployed ungated — the opposite of the fail-closed design, and
§31.1's claim that the gate fails closed was wrong for this input. It now returns `(config, error)`: absent
means off (as measured), unusable means `reason: slowvol_gate_config_invalid` and no deployment. **A test of
mine asserted the defect** (`test_a_malformed_section_turns_the_gate_off_rather_than_crashing`) and has been
replaced with one that asserts the refusal, since a test that locks in a defect is worse than no test.

### 37.4 The dashboard read the whole event log per request

`open(JSONL_PATH).readlines()[-200:]` read a **~1 GB** local file into memory for two hundred lines, and the
same pattern was used for the application log. `dashboard.read_tail_lines` seeks to a bounded tail instead.

### 37.5 What the fix changes for the numbers already published — nothing, and that was checked

The rebuild only happens when the cache is behind the decision. Re-running the shipped configuration over
2020-01-01..2023-01-01 on the fixed code reproduces the pre-fix run **exactly**: +154.8167 % / −14.4114 %,
1,420 fills, identical legs and identical events on every field. So every stored result stands, and the fix
removes a live-only failure that no backtest could have shown.

**Two limits are worth stating rather than discovering later.** First, the two live-side fetch changes (gate
pagination, deeper hourly frame) are tested against fakes, not against the venue — this machine does not call
the exchange, so the first live dry-run is where they are exercised. Second, the rebuild covers a gap only as
far back as the fetched hourly history (1,500 bars ≈ 62 days); a longer outage needs a fresh semantic cache,
and the failure is closed and named rather than silent.

## 38. Catastrophic protection for the grid: what the process owned, and what now owns it instead

The review's item was R4: the grid leg has no protection that survives the process. That is correct, and the
repository already contained the reason *why* the obvious fix is refused. This section records the measured
protection inventory, the two failures the review did not separate, and the second process that now covers
them.

### 38.1 The protection inventory, per leg

| leg | venue-side protection | in-process protection | survives a dead process? |
| --- | --- | --- | --- |
| trend | native reduce-only stop, identity `wkg-sl-*`, confirmed standing before the position is considered protected | stop re-confirmation each tick, stop-side checks, emergency flatten | **yes** (the stop is a venue order) |
| grid | none, deliberately | low-frequency risk check → cancel-all → reduce-only flatten → `grid_loss_of_control` latch | **no** |

`docs/EXECUTION_SAFETY.md` §"Grid catastrophic protection limitation" states the refusal and its reason: a
neutral grid changes inventory quantity *and direction* as its orders fill, so a pair of standing stops is not
equivalent — one side can be invalid when placed, can become stale as inventory changes, and a
non-reduce-only standalone stop can open the opposite position. **That refusal is not a defect and this change
does not weaken it.** The document's own closing sentence named the missing artifact:

> A truly independent external watchdog/process is still recommended; it is not provided by the current SoDEX
> API integration or this process.

So the gap was never "no stop exists" — it was that the *only* thing watching a neutral grid was the process
whose death is the emergency.

### 38.2 The two failures the review merged into one, and why the separation matters

"Out-of-process protection" hides two different faults with different safe answers:

* **The process is gone.** Its PID-file lock proves it: the engine creates `output/live_trading.lock` before it
  can mutate anything and removes it on a clean exit, so an acquirable lock plus a tracked leg means nobody is
  managing that position. Acting is safe.
* **The process is alive but stuck.** The lock is still held, so the engine may still write orders. Cancelling
  and flattening *underneath a live process* creates two writers on the same book, and the revived engine would
  then reconcile a position it did not close. Acting is not obviously safe.

The watchdog therefore treats these as different findings: the first protects, the second **alerts** unless an
operator has explicitly asked for action (`--act-when-owner-alive`). Liveness is decided by the lock, and the
heartbeat only measures how long ago the engine finished a tick — the engine rewrites its state every tick
(120 s with a leg open, up to 300 s idle), so the soft threshold is 900 s and the hard threshold 3,600 s.

### 38.3 The decision ladder, as implemented

`live_trading/watchdog.py` is deliberately small and imports nothing from the engine, so it stays loadable —
and testable — against the code it is meant to outlive. Highest matching rule wins:

| condition | action | reason |
| --- | --- | --- |
| state file missing, unparseable, or not an object | alert | `state_unreadable` |
| state file does not say `dry_run: false` (absent counts as unknown) | alert | `state_dry_run_or_unknown` |
| no tracked grid/trend/pending leg | ok | `no_tracked_leg` |
| lock missing, or its PID is positively dead | **protect** | `owner_gone` |
| heartbeat unreadable | alert | `heartbeat_unknown` |
| heartbeat ≥ hard threshold | **protect** only with `--act-when-owner-alive`, else alert | `heartbeat_hard_stale` / `owner_alive_heartbeat_hard_stale` |
| heartbeat ≥ soft threshold | alert | `heartbeat_stale_owner_alive` |
| otherwise | ok | `heartbeat_fresh` |

Three properties are load-bearing and tested (`live_trading/tests/test_grid_watchdog.py`, 54 tests):

* **An unreadable state is never grounds to touch an account.** A dry-run state file is not either: that
  process could not have placed an order, so it is never allowed to justify a flatten.
* **Every action is reduce-only**, and the grid path is the engine's own fallback sequence — cancel and confirm
  the captured identities absent, then flatten and confirm flat. `protection_confirmed` is recorded separately
  from `acted`, so "we tried" is never reported as "the account is flat".
* **Protection always ends in a latch, written twice.** `output/watchdog_latch.json` is read on every entry
  attempt, which also binds an engine that was alive-but-stuck and later revives; the state file's
  `account_safety_latched` flag is read by `load_state` at startup, so a restart cannot silently clear the
  decision. Either one alone leaves a hole: the in-memory flag cannot survive a dead process, and a file the
  engine does not consult would not survive a restart.

A trend leg is treated differently on purpose: if the position is gone *and* a `wkg-sl-*` order is still
visible, the venue owns the downside and the watchdog alerts without touching anything — replacing a stop the
position was built around is not protection. That check is **existence only** (identity prefix, from the same
read the engine's own confirmation uses); it does not re-validate side, quantity or trigger, so a stop that
exists but is wrong is alerted, not acted on, and a trend close is not claimed as protection.

### 38.4 What a live log could not previously say

Two edits make the runtime auditable, and they are separate from the watchdog because they fix a gap the
review's R6 exposed independent of it:

* `heartbeat_utc` (wall clock) and `pid` are written into the state file. `last_eval_utc` could not serve:
  it is the *simulated* decision cursor, and a restart deliberately sets it to `now − 7 days` so a new
  deployment catches the most recent decisions. It answers "which decision is next", never "is this process
  alive".
* `deployment` records the abbreviated Git commit, whether tracked files differ from it, and the SHA-256 of the
  configuration file — logged once at startup (`run_live.py`, and `run_watchdog.py` for its own identity) and
  repeated into state by every save. **The configuration's contents are never logged**, only its file name and
  digest, because that file is secret-bearing. The Git probe runs once per process and degrades to `unknown`
  rather than failing a start; it is skipped entirely when state is not persisted, so the replay harness is
  untouched.

### 38.5 What this does not claim

* **Nothing schedules the watchdog.** It is an entry point, not a service. The repository still contains no
  systemd unit, cron entry or supervisor, and a watchdog that is not running protects nothing — the deployed
  protection is exactly as good as the supervisor the operator puts around both processes. This is the
  remaining half of R4.
* **It has never spoken to the venue.** The ladder, the latch and both protection paths are tested against
  fakes; `cancel_and_confirm_open_orders` and `flatten_position` themselves are pre-existing code paths
  exercised only by the engine's own flows. What *was* exercised end to end is the read-only half: `--status`
  run against a synthetic state file (a tracked grid leg, a dead PID, a two-week-old heartbeat, no lock) and a
  throwaway configuration produced `action: protect`, `reason: owner_gone`, `would_act: true`, `acted: false`
  with a loud error that protection was needed and `--live` was absent, and `--live` against a
  `live_confirm = false` configuration exited 2 **before** an execution layer was constructed — so no
  credential was read and nothing was contacted. This machine holds `live_confirm = false`, so the first live
  dry-run with the watchdog running in `--status` mode is where its real reads are first exercised.
* **It does not protect against a wrong-but-alive engine.** It observes liveness and residual exposure, not
  strategy correctness; a healthy process running a bad position is out of scope by construction.
* **A stuck-and-revived engine is alerted, not disarmed.** With the default policy the watchdog does not act
  while the lock is held. An operator who wants the other tradeoff has to say so explicitly.

## 39. The grid gets a real exchange-side stop, and the reason it needed one is not the reason it was refused

§38 recorded the protection inventory: the trend leg owns a venue-side reduce-only stop that survives the
process, and the grid had nothing but an in-process check. The owner's requirement is explicit — *"程序退出、
电脑断网时，已有网格仓位仍有交易所侧的灾难保护；保护随净仓变化正确更新，并经过确认"* — and it is
correct that §38's replacement (a second local process) cannot satisfy it: a watchdog on the same machine dies
with the machine.

`docs/EXECUTION_SAFETY.md` had refused to synthesize a grid stop. That refusal was right about the **naive**
construction and wrong about the conclusion, and this section separates the two.

### 39.1 What the refusal was actually about

The documented objection was to *a pair of standing stops*: one side can be invalid when placed, can become
stale as inventory moves, and a non-reduce-only standalone stop can open the opposite position. Every clause
of that is about a stop that is **not linked to the live net position** and **not reduce-only**. Neither clause
applies to a single reduce-only stop whose quantity is derived from the net position on every tick. The old
text generalized "a pair of static stops is unsafe" into "no exchange-side grid stop exists that is safe",
which is a stronger claim than the evidence supported.

### 39.2 The construction, and why each property is load-bearing

| property | how | which objection it answers |
| --- | --- | --- |
| reduce-only | `place_stop_loss(..., reduce_only)` on the closing side only | a stop can never open the opposite position |
| position-linked | trigger = `_grid_exposure_stop(leg, net)`, the same boundary the in-process check uses | "invalid when placed" and "quietly in the wrong place" |
| over-covering | quantity = `|net| + one grid level` | a fill between ticks cannot leave part uncovered; downward drift does not churn orders |
| confirmed | replacement must be observed standing (side, trigger within half a tick, reduce-only, quantity covering) | "stale as inventory changes" |
| make-before-break | the superseded stop is cancelled only after the replacement is confirmed | no window with zero protection during a re-arm |
| fail-closed | an unconfirmed arm latches new sessions off and reports `grid_stop_unprotected` every tick | the failure is loud, never assumed away |
| fill detection by `executed_qty`, not by absence | a *cancelled* stop is re-armed; a *filled* one ends the session via `disaster_stop` | a stop that fired must not be treated as a stop that was removed |

The trigger price is the same number `_check_grid_risk` compares the market against, so the venue stop and the
in-process check agree on where the disaster is; the venue order simply fires *intra-bar*, which is the entire
point of putting it there.

### 39.3 The defect this work found: the grid would have cancelled its own protection

`weekend_grid_bot.grid.plan` treats every open order it cannot map to a grid level as an orphan and returns a
cancel intent for it (`grid.py`, `orphan_cancels`). A protective stop sits **outside** the range by
construction, so the first version of this change would have placed a stop every tick and had it cancelled by
the next tick's reconciliation — a protection that is absent half the time, with order churn on top, and
nothing in the venue-stop tests could see it because they exercise the engine's stop code with a fake
execution, not the planner.

The engine now filters protective identities (`wkg-gs-*`, `wkg-sl-*`) out of the order list handed to the
planner, and a regression test spies on the planner's *input* rather than on its output: what the bug was
about is what the engine passed in. The trend leg was never affected because the single-capital pool keeps the
two legs from coexisting, so this is load-bearing for the grid and defence-in-depth for the trend.

### 39.4 What protects the grid now, in order

1. **Venue-side reduce-only disaster stop**, armed within one tick (120 s) of the grid first holding inventory,
   re-armed on direction flips and on growth beyond its cover, kept standing through process death, network
   loss and a powered-off machine.
2. **In-process low-frequency risk check**, unchanged, for the cases the venue order cannot cover (it is a
   stop, not a strategy exit) and for the one-tick window before the first arm.
3. **Out-of-process watchdog** (§38) for a grid whose inventory outlives the process, plus an independent
   live check that reports a *missing* stop (`grid_stop_missing`) while the engine is alive.
4. **Latches** on every unconfirmed protection, blocking the next session until an operator looks.

### 39.5 Limits, stated rather than discovered

* The stop is armed **only when the process is live and the backend is the venue layer**
  (`supports_venue_protection`). Replay therefore behaves exactly as before, which is why the recorded
  backtest numbers stay comparable — but it also means **this stop's behaviour is not measured by any
  backtest**, only by tests against fakes and (once running) by the venue itself.
* The exposure window is **one tick**: a fill that lands immediately after a poll is unprotected until the
  next poll (≤120 s with a leg open). Arming for a flat position is impossible — a reduce-only stop with no
  position protects nothing — so this window is inherent to a polling design and is the price of not
  synthesizing stops for inventory that does not exist yet.
* The stop is re-armed from the **net** position. A grid that is long on one rung and short on another is
  still one net position on a one-way account, which is what makes the construction valid at all.
* Venue semantics are assumed, not proven: reduce-only must be honoured for stop orders, and a quantity that
  exceeds the position must be capped rather than rejected. The `_grid_stop_matches` / `confirm_protective_stop`
  checks assume the former; the first supervised live run is where both are exercised for real.
* A stop that fires is detected **at the next tick**, from order history. A stop that fires and is followed by
  a fresh fill before the next poll can therefore leave a small position with the session already ending; the
  `disaster_stop` path cancels the book and flattens whatever is left.
* The stop is armed **before** the in-process risk check in the same tick, so in the pathological case where
  the market has already moved beyond the disaster boundary the venue order can be placed and trigger
  immediately. That is the intended disaster close (the in-process check stops the same session later in the
  same tick anyway), and the ordering is deliberate: the venue order must exist even if the process dies
  *during* the risk check. If the venue instead rejects an immediately-triggerable stop, the engine latches
  `grid_stop_unprotected` and keeps retrying — loud, not silent.

### 39.6 The no-op check: both windows re-run on the frozen code, identities recorded

A live-only safety net must not move the numbers that justified the strategy. Both shipped-configuration
windows were re-run end to end after the code was frozen, and the recorded values are the *expected* values
on every field, not just the headline:

| window | return | max drawdown | fills | events | errors | legs |
| --- | --- | --- | --- | --- | --- | --- |
| 2020-01-01..2023-01-01 | **+154.8167 %** | **−14.4114 %** | **1,420** | 260 | 0 | BTC grid 32, BTC trend 19, ETH grid 22, ETH trend 8, SOL trend 6 |
| 2023-01-01..2026-08-16 | **+205.1102 %** | **−13.3684 %** | **2,194** | 405 | 0 | BTC grid 55, BTC trend 22, ETH grid 34, ETH trend 11, SOL trend 13 |

Both runs contain **zero** `grid_native_stop_*` events, which is the mechanism rather than a coincidence:
`supports_venue_protection` is false for the replay's `ComparisonMockExecution`, so the stop is never armed
there. The identities of the run, for anyone re-checking it:

| what | value |
| --- | --- |
| code | branch commit `7d1a5ad`; `live_trading/engine.py` sha256 `ebf0f145058e7d86…`, `state.py` `4b8304528ecab989…`, `watchdog.py` `067a6eed12e1d5a2…` (the first 16 hex of each, of the **committed blob bytes** — a CRLF checkout materializes different working-tree bytes for the same blob, which is what `docs/AI_OPERATING_CONTRACT.md` means by not treating line-ending conversion as evidence that a blob changed) |
| configuration | the shipped `live_config.json`, sha256 `7d4d95b5145afd2819d502c3a241cccf5a35b9f9c0fd077e6e0795eb64097813` |
| market data | `data/market.db`, registered noncanonical snapshot `local-market-observed-20260910`, sha256 `b3622420…`, 2,583,236,608 bytes (`docs/LOCAL_MARKET_INPUTS.json`) |
| replay | profile `legacy_mock_compatible`, reports `A-venue-stop.json` / `B-venue-stop.json` (12.1 and 22.9 minutes of wall clock) |

The same frozen configuration also passes the new validator with **zero problems**, checked offline without
connecting to anything — the gate refuses misconfigurations without blocking the configuration the owner
actually runs.

## 40. Failure recovery: the four scenarios the owner named, against the tests that actually hold them

The requirement is *"离线模拟部分成交、回执丢失、撤单失败、持仓中重启；结果必须是正确恢复，或停止新开仓并明确
报警，不能重复开仓或遗留无保护仓位"*. The honest answer is not a new harness: it is an inventory of which
behaviour is already proven, which gaps this change closed, and what none of it proves.

### 40.1 The matrix

| scenario | what could go wrong | proof in the suite | verdict |
| --- | --- | --- | --- |
| partial fill | leg sized from the *first* partial instead of the terminal cumulative quantity; a stop for the wrong quantity | `test_execution_emulator.py::test_market_partial_fill_requires_terminal_cumulative_state`, `test_execution_safety.py::test_actual_partial_fill_drives_leg_and_protective_stop_quantity`, `test_execution_safety_followup.py::test_first_partial_fill_waits_for_terminal_cumulative_quantity`, `::test_partial_fill_then_expired_uses_final_executed_quantity`, `::test_terminal_state_unavailable_never_returns_early_partial_fill`, `test_grid_order_state.py::test_partial_initial_seed_is_completed_on_next_visible_tick` | covered |
| lost acknowledgement | a retry that duplicates the entry or the stop | `test_execution_safety.py::test_lost_signed_post_is_reconciled_by_same_client_identity`, `::test_ambiguous_entry_response_reconciles_without_second_entry`, `::test_ambiguous_stop_response_reconciles_same_stop_identity`, `test_execution_safety_followup.py::test_cancel_ack_lost_is_reconciled_without_resend`, `test_execution_emulator.py` (ambiguous ack for entry, stop, cancel), `test_grid_order_state.py` (ambiguous write freezes grid mutations, identity persisted before returning unknown), `test_grid_seed_identity_r06.py` | covered |
| failed cancel | a cancel assumed to have worked; an orphan order left resting | `test_execution_safety_followup.py::test_cancel_fails_when_original_identity_remains_active`, `::test_ambiguous_stale_stop_cancel_is_confirmed_by_identity_absence`, `test_stop_cancel_identity_fail_closed.py`, `test_grid_watchdog.py::test_an_unconfirmed_cancellation_is_latched_as_unconfirmed`, **new** `test_grid_venue_stop.py::test_an_unconfirmable_cancel_of_a_stale_stop_is_reported` | covered, one gap closed |
| restart holding a position | resume on top of an unmanaged position; a second stop for the same inventory; a stop that fired while down treated as still standing | `test_execution_safety.py::test_restart_position_without_confirmed_stop_flattens_fail_closed`, `test_state_restore_fail_closed.py`, `test_live_engine.py::test_stop_placement_failure_emergency_flattens`, **new** `test_grid_venue_stop.py::test_a_restored_stop_that_is_still_standing_is_adopted_not_duplicated`, `::test_a_restored_stop_that_is_missing_is_re_armed`, `::test_a_restored_stop_that_filled_while_we_were_down_ends_the_session`, `::test_a_non_string_stop_identity_fails_the_restore_closed` | covered, three gaps closed |

### 40.2 What the new tests closed

The venue stop introduced three states that had no test before it existed, because the state could not exist
before: a restored stop that is **still standing** (must be adopted, never duplicated), a restored stop that
**filled while the process was down** (must end the session, never be re-armed), and a stale stop whose
**cancel cannot be confirmed** (must be reported, must not leave two triggers with no explanation). The fourth
addition is §39.3's planner interaction, which is the only one of the four that would have failed silently in
production.

### 40.3 What this does not prove

* **Everything here is offline.** The emulator and the fakes model the *protocol* — IOC terminal states,
  cumulative quantities, ambiguous acknowledgements, identity reconciliation — not venue behaviour under a
  real clock, a real partial fill, or a real rejected stop.
* **No live stop has ever been placed.** `live_confirm = false` on this machine; the first supervised run is
  where §39.5's assumed venue semantics are tested.
* **The matrix is a coverage argument, not a proof of correctness.** A test named for a scenario proves the
  behaviour that test asserts; the absence of a scenario from the table would not have been noticed by the
  suite, which is exactly why the table is written down.

## 41. Pinning the deployment: validation, identity, and the operations that stop it

The owner's fourth requirement is *"能明确说出服务器运行哪个提交、哪些策略开关和仓位参数；配置经过校验；日
志有容量限制；看板显示真实运行状态；有明确的停止与恢复操作"*. Three of the five already existed; this
change closes the other two and records the whole set.

| requirement | where it lives now |
| --- | --- |
| which commit, switches and sizing are running | `deployment.py`: git sha, dirty flag, configuration SHA-256, pid, start time — logged at startup, written into every state save, shown on the dashboard (§38.4) |
| configuration is validated | `config_validation.py`, called by `run_live.py` **before anything connects**; exit code 2 on any problem |
| logs are capacity-bounded | `JSONL_MAX_BYTES = 64 MiB` with 5 backups (384 MiB family), `dashboard.read_tail_lines` seeks a bounded tail (§32, §37.4) |
| the dashboard shows real state | version, wall-clock heartbeat, safety latch and reason, leg, positions, margin |
| explicit stop and recovery | `docs/EXECUTION_SAFETY.md` §"Starting, stopping and recovering": start, stop, `--clear-latch`, `--clear-account-safety-latch`, `--flatten`, each with its prerequisites |

### 41.1 What validation refuses, and why each check is not a preference

Every check is one of: a value the engine reads must be present and usable; a fraction must be inside the
range where the arithmetic means something; a value the engine **branches on** must be inside its documented
set; or a key **no code reads** must not exist. Two of those are measured defects rather than hypotheticals:

* `margin_mode` is read as `1 if raw == "isolated" else 2`, so `"Isolated"` silently means **cross margin**;
* an enabled-but-unusable `slowvol_gate` section used to switch the ETH gate **off** and deploy the grid
  ungated (findings §37.3).

The unknown-key check is the newest and the most opinionated: it exists because the configuration is
authoritative, and a key that no code reads is either a typo for a key that matters or a leftover that makes a
reader believe something is configured. The message says which key and what to do about it, and the allowlist
is in the module rather than in a data file so that adding a key is a deliberate code change.

### 41.2 The gate, as it stands after this work

| owner requirement | status | evidence |
| --- | --- | --- |
| ETH data path | **closed** | §37; acceptance criteria re-checked: rank rebuilds past the frozen cache (fail-closed when the gap does not fit), the gate's warm-up depth is paginated to `required_daily_bars`, an unusable config refuses to deploy, and `test_enough_bars_makes_live_and_replay_identical` asserts the live path and the replay path agree at the same decision point |
| grid out-of-process protection | **closed** | §38 (watchdog) and §39 (venue-side reduce-only stop, armed/re-armed/confirmed, independent live check, latches) |
| failure recovery verified | **closed offline** | §40's matrix; the venue half is unproven by construction |
| deployment version and configuration pinned | **closed** | §41.1, §38.4, and the operations table above |

What remains open is not an engineering gap but the validation itself: **a supervised, small-capital run**.
Its purpose is narrow — place, fill, fee, cancel, protective stop, restart reconciliation on the real venue —
and the two numbers that decide whether it is affordable are the venue's minimum order size and the budget
per failure.

**Size from the venue minimum, not from leverage.** The grid splits its notional across ten levels, so each
level must clear the venue's `minNotional` on its own:

```
capital × leverage / levels  >=  minNotional        (levels = 10 for BTC/ETH)
=>  capital  >=  10 × minNotional / leverage
```

`minNotional` is venue-reported and read from `/markets/symbols` (`execution_semantics.py` validates every
write against it); the repository deliberately hard-codes no value, so the operator reads it once. If it is
the 5 USDT a typical venue publishes, the minimum faithful account is **50 USDT at `leverage 1`** — and
`leverage 3` would "fit" 17 USDT, which is exactly the trade §35 measured as loading the grid leg, the leg
that carries the drawdown. **Raising leverage to satisfy the minimum order is not permitted by the owner and
not supported by the measurements.**

That arithmetic is now a command rather than a note in a document: `python -m live_trading.run_live --symbols`
resolves each symbol, reads the ticker, and prints the venue's `minNotional` / `minQuantity` /
`marketMinQuantity` / `stepSize` / `tickSize` per coin together with the required capital **at the configured
leverage** (exit `0` sufficient, `3` too small, `2` the read failed — a failed read never looks like a pass).
Writing it exposed the half of the constraint the formula above hides: **the binding minimum can be the
quantity, not the notional.** A venue minimum of 0.001 BTC is 60 USDT at 60,000, so ten levels need 600 USDT
even though the notional floor says 50, and which of the two binds differs per coin — which is why the command
reports both, and why this number cannot be settled from the document alone. It also warns when a grid level
would fall below `marketMinQuantity`: the flatten and stop paths use reduce-only **market** orders, so
inventory under that floor could not be closed in one order.

**Budget one failure before starting.** The venue stop caps a grid disaster at the adverse distance it
already fires at, measured at 8.0–12.0 % of the grid notional, and the trend leg risks `risk_per_trade` (4 %)
of equity per stopped trade. At 50 USDT of capital and `leverage 1` that is **≈4–6 USDT for a grid disaster
plus ≈2 USDT for a trend stop-out**, i.e. a single failure ≈12–20 % of capital — because at the smallest size
the venue allows, the fixed costs dominate. A validation budget is therefore best expressed as *"at most N
disasters"* rather than as a drawdown percentage: the numbers above say N = 2–3 is the affordable range for a
50 USDT account, and they should be recomputed from the venue's real `minNotional` before the run starts.

### 41.3 What the supervised run is for, in order

Its purpose is not return. It is the six things a backtest cannot show: a real order being placed, filled,
charged, cancelled, protected, and reconciled after a restart. Each step below has a pass condition, so
"seven days without an error" is never mistaken for "the lifecycle was exercised" — this strategy is low
frequency and a quiet week can simply mean the key paths were never reached.

| # | step | pass condition |
| --- | --- | --- |
| 1 | record the deployed identity before anything else: the startup `deployment` log line (git sha, dirty flag, config sha256) and `git rev-parse HEAD` on the server | they match the validated commit and file; the validator did not refuse to start |
| 2 | read the venue's `/markets/symbols` and record `minNotional` / `minQty` for BTC and ETH | `capital × leverage / levels ≥ minNotional` at the configured leverage — **without raising leverage** |
| 3 | `run_live --dry-run --loop` through at least one full decision cycle | signals evaluate; no `data_not_ready`, no `eth_semantic_history_stale`, no `slowvol_gate_config_invalid` |
| 4 | `run_watchdog --live --loop` beside it | heartbeat fresh, no false `grid_stop_missing` while the engine holds nothing |
| 5 | first real `--live` run at the sized capital | a `grid_start`, the seeded orders visible at the venue, the first fill, then `grid_native_stop_armed` **within one tick** of inventory existing, with the closing side and a covering quantity; the watchdog reports `grid_stop_present` |
| 6 | compare venue fills, fees and funding against the local leg accounting (`runtime.log_leg_pnl`) | every local leg maps to venue order identities; no unexplained order or position |
| 7 | **restart drill**: stop the process (`Ctrl-C`) with the grid holding inventory, confirm the venue still shows the stop, restart | exactly one `wkg-gs-*` order before and after; the engine adopts the same identity instead of arming a second; no duplicate entry |
| 8 | **protection drill**: cancel the venue stop by hand while the engine runs | `grid_stop_unprotected` from the engine and `grid_stop_missing` from the watchdog; the next tick re-arms and the latch is then cleared explicitly |
| 9 | stop for the day | the venue stop is still standing; latches are cleared only after a clean exchange read |

### 41.4 What must be observed before any unsupervised run

The owner's graduation list, with how each item is actually observed — none of it is "it ran for a week":

| criterion | how it is observed |
| --- | --- |
| fills and local state reconcile continuously | every leg's venue identities match; no unexplained order or position; no `error` events in the JSONL; dashboard positions equal the venue's, checked at least once per session |
| real fees, slippage, funding and margin are recorded and used to correct the backtest assumptions | the venue's actually-charged maker/taker mix, the realized slippage on market entries and stops, the funding paid, and the margin held — then the affected window re-run with those numbers. **Not yet done: the config still carries SODEX's published schedule (1 bp / 4 bp) and §25.6's stress result is unverified against the venue** |
| protection failure, process exit and market-data outage are independently detectable, and the recovery path works | each of the three must have been *observed once* in the live environment (steps 7–8 above are the drills), not merely implemented |
| the deployed version is the validated version | the startup `deployment` line and the config sha256 are unchanged between the validation run and the unsupervised run; any change to code, configuration or venue re-opens this gate |

## 42. The independent pre-live audit of `9e185e2`: seven P1 findings, and §41 was premature

An independent audit (2026-09-16/17, delivered as `AUDIT_REPORT.md`, sha256 `4fbee0a2…`, preserved at
`.local-evidence/prelive-audit-20260917/`) audited commit `9e185e2` — the commit §41 called "closed" — and
returned **"does not pass the pre-live safety audit; do not hand it money to run unattended"**. That verdict is
correct, and the correction belongs here first: §41 checked the acceptance criteria I had written, with tests I
had written. It did not probe the failure semantics an adversary probes, and three of the seven P1 findings are
in code this session added (§39's venue stop and §38's watchdog).

**The audit's own reproduction standard is the one that should have been used**: write a deterministic offline
probe that makes the defect *appear*, then fix it. `live_trading/tests/test_prelive_audit_p1.py` does that for
the first batch: each test failed against the audited code before the fix and passes after.

### 42.1 What was verified in the code, and what it costs

| id | mechanism, verified at | why it is a funds risk |
| --- | --- | --- |
| F01 | `sodex_client.place_orders` reconciles an ambiguous write by calling `_reconcile_order_identities` **inside** the `except AmbiguousWriteError` block; if that read raises, a plain `SodexApiError` escapes (`AmbiguousWriteError` is a *subclass* of it, so callers' `except SodexApiError` does not help). `execution._wrap_client_place_orders` then forgot the journal on any non-ambiguous exception, and `engine`'s trend entry cleared `pending_trend_entry` in its generic branch. The same hole exists in `cancel_order`'s confirming read, and `recent_trade_clord_ids` returning `None` was read by `grid.plan` as "the order filled" | a write that may have landed loses its identity, so the next tick can place a substitute for an order that already exists, and a filled entry can be left untracked and unprotected |
| F02 | `engine._reconcile_state_with_exchange` cancelled `wkg-sl-*` for every coin with no tracked leg **before** the loop that notices untracked positions | a missing/corrupt state file plus a real position meant startup removed the last exchange-side protection; the latch only blocks new entries, it does not re-protect |
| F05 | `_stop_grid` kept the leg and latched when the cancel/flatten confirmation failed, but nothing recorded that an exit was in progress, and `_reconcile_grid` did not check the latch | the next tick kept placing grid orders — including the non-reduce-only kind — on a leg already decided to close |

### 42.2 What batch 1 changed

* **F01.** `_request` now marks a signed write's explicit rejection (`definitive_rejection`), and
  `is_definitive_rejection()` is the single predicate for "the identity is provably gone". Both post-send
  reconciliation reads re-raise `AmbiguousWriteError` instead of leaking a plain error. The grid journal is
  forgotten only on a definitive rejection, and the trend entry keeps `pending_trend_entry`, latches, alerts
  and emergency-flattens on anything else. `recent_trade_clord_ids` returning `None` is no longer treated as a
  fill by `grid.plan` — that part is fixed in batch 2 with the normalization work, because the fix belongs
  beside the "unknown trade history freezes mutations" rule. **[Corrected 2026-09-18: batch 2 did not
  fix it. `grid.py` was unchanged, `traded is None` still meant "assume filled", and the forward
  reference was never honoured — see §43.2 (recheck finding R1). A forward reference in this document is a
  plan, not a record.**]
* **F02.** Protective orders (`wkg-sl-*` **and** `wkg-gs-*`) are retained for any coin that still holds
  inventory, with `protection_retained_untracked_position` logged and a notification that says the operator
  must adopt it; only a provably flat coin has stale protection cleaned up.
* **F05.** An exit is now a persisted state on the leg (`exit_pending`, `exit_reason`): a failed attempt
  records it, `_reconcile_grid` returns to `_retry_pending_grid_exit()` and may only cancel and reduce until
  the exit is confirmed, and the flag survives a restart so the new process continues the exit rather than
  resuming the grid.

### 42.3 Still open, in the audit's order

F04 (the venue stop covers `|net| + one level`, which is not the inventory reachable while the machine is off
and its non-reduce-only rungs keep filling), F06 (the watchdog acts without holding the account, so a
supervisor restart can interleave), and the P2 set (F08 ETH cache horizon, F09 stale minute bars, F10 funding
sign/fill semantics, F11 `errors=0` blind spot, F12 sizing that passes without a price). **No live-readiness
claim is in force until the P1 set is closed and re-verified**; §41.3's checklist is a plan, not a permission.

### 42.4 Batch 2: send and confirm now share one order, and a sent stop is never forgotten (F03, F07)

**F03 needed no venue failure at all.** The send boundary rounds prices *against* the trader and quantities
*down* (`normalize_order_payload`), while the trend confirmation compared the venue's order against the raw
float with a half-tick tolerance. The audit's probe: a stop of 97.21 on a 0.05 tick is legally sent as 97.25,
the difference 0.04 exceeds the 0.025 tolerance, and the engine therefore declared a *correct* stop a
protection failure and emergency-flattened a healthy 0.7-unit position. The grid had the mirror-image defect: a
raw cover of 1.267 rounds down to 1.26 at the venue, the confirmation demanded 1.267, and a correct stop was
reported `UNKNOWN` with its identity never stored.

Fixed by making the expectation, not the intent, the thing both sides use:

* `execution_semantics.expected_normalized_order()` returns the price and quantity the venue will hold, by
  running the project's own `normalize_order_payload` on the intended order;
* `quantity_covering()` rounds a protective quantity **up** to the venue step first, so the venue's own
  rounding cannot drop a cover below the position it protects;
* `LiveEngine._protective_expectation()` is the single place both legs ask for that expectation, and both
  `_stop_order_matches` (trend) and `_ensure_grid_stop` (grid) send and confirm *it*;
* `SymbolRules.from_metadata` derives a precision from the tick/step when the venue omits the field instead of
  calling the metadata self-contradictory — an omitted field used to look like a conflict and crash the live
  confirmation path; a precision that genuinely conflicts still raises;
* when the rules are unusable the grid path fails closed with `grid_stop_unprotected:…symbol_rules_unusable`
  rather than sending a stop whose confirmation is unknowable.

**F07 was the persistence half.** The grid stop's identity was assigned only *after* confirmation, so an
unknown write left nothing to reconcile and the next tick minted a new identity; and once a canonical stop was
healthy the function returned early, so a previously failed cancel of a stale stop was never retried. Now the
identity, the normalized trigger and the normalized cover are persisted **before** the write, every identity
whose outcome is unknown is kept in `unresolved_stop_ids` and resolved only by observation (adopted when it is
the stop we want, cancelled when it is not, treated as a fill when the venue reports executed quantity), and
stale protection is cleaned up independently of the canonical's health — with a test that the retry happens on
a *later* tick, which is what the audit's G probe showed was missing.

Both fixes reach the replay path (unlike §39's venue stop: the trend stop is **not** gated on live capability),
so the two windows of record were re-measured rather than assumed — and the first version of the fix failed
that measurement in the most direct way possible: **the replay could no longer place a trend stop at all.**
Every entry ended in `exactly-one protective stop was not stably confirmed` followed by an emergency flatten
and a replay tick error (2020-07-24 in window A, 2023-01-13 in window B), because a deterministic simulator
stores exactly the order it is handed and its coarse mock metadata does not describe the venue's rounding.

The resolution is the same boundary §39 drew, now applied to normalization: **the venue's arithmetic is
applied only where the venue is.** `_protective_expectation` returns the raw intent when the engine is talking
to a simulator and the normalized one when it is talking to the venue, so the backtest keeps measuring the
strategy and the live path gets the venue's semantics — which is also what `AUDIT_REPORT.md` §8 says from the
other side when it notes that the replay result validates neither F01–F07 nor execution semantics.

Re-measured after the gate, on both windows, with the report compared field by field:

| window | return | max drawdown | fills | events | errors | legs | verdict |
| --- | --- | --- | ---: | ---: | ---: | --- | --- |
| 2020-01-01..2023-01-01 | +154.8167 % | −14.4114 % | 1,420 | 260 | 0 | BTC grid 32, BTC trend 19, ETH grid 22, ETH trend 8, SOL trend 6 | **unchanged** |
| 2023-01-01..2026-08-16 | +205.1102 % | −13.3684 % | 2,194 | 405 | 0 | BTC grid 55, BTC trend 22, ETH grid 34, ETH trend 11, SOL trend 13 | **unchanged** |

So F03 and F07 are fixed where they exist (the live path) without moving the numbers that justified the
strategy — and the intermediate failure is recorded rather than hidden, because "make the code more correct
everywhere" is exactly how a backtest stops describing the thing that will trade.

### 42.5 Batch 3: the stop covers what a blackout can reach, and the account has one owner (F04, F06)

**F04 invalidated the §39 design, not just its implementation.** The venue stop covered `|net| + one grid
level`, which bounds what the *next tick* sees. The audit's K probe bounds what a *powered-off machine* allows:
1 unit long, a stop covering 2, three resting buy rungs filling while nobody watches, net 4, the stop closes 2,
and **2 units remain with another non-stop order still live**. Two things follow, and the fix does both:

* **the cover is the reachable inventory** — `|net| + Σ(size of resting non-reduce-only orders on the
  increasing side) + one level`, rounded up to the venue step. Nothing re-places those rungs while the process
  is gone, so one pass over the book is the whole reachable set; reducing-side orders are excluded because they
  cannot deepen the exposure;
* **an unconfirmed stop pulls the increasing side** — `grid_stop_unprotected` cancels the resting orders that
  could deepen the position (`grid_increase_orders_pulled`), or reports `grid_increase_orders_unpulled` when
  even that cancel cannot be confirmed. The leg keeps running under the in-process check (a transient signed
  write must not become a trading decision) but it can no longer grow unattended.

What this does **not** remove, recorded rather than implied: a stop that fires during a total blackout closes
the position, and a rung still resting can re-open one with no stop behind it. The bound on that is the
restart — the fired stop is detected from order history, the session ends through `disaster_stop`, the watchdog
reports a missing stop — but between the fill and the restart, the exposure is whatever the venue did on its
own. A genuinely unattended account still needs the operator, which is why none of this changes the "no
unsupervised live" verdict.

**F06 was a race, not a missing check.** The watchdog decided the owner was gone and then acted, but never
*held* the account, so a supervisor restart could take the trading lock in the gap. Observing a lock is not
owning it. Now:

* the watchdog calls `acquire_account_control()` on the **trading** lock before touching anything: a live owner
  can never be displaced (`account_control_unavailable`, do nothing), a dead owner's lock is reclaimed through
  the shared stale-PID protocol, and while the watchdog holds it a restart fails to acquire and exits. It
  releases the account in a `finally`, which is what lets the engine start again;
* the engine re-checks ownership at **every mutating entry point** (grid reconcile, both stop paths, the exit
  and cancel helpers, both leg starts, and the two grid-stop helpers): if the lock no longer names its own PID
  it latches, reports `account_control_lost` and stops writing, instead of racing whoever took the account.
  `run_live.py` passes the lock it already holds into the engine, so production gets this by construction
  rather than by convention.

Both changes are inert in replay — the cover bound and the pull sit behind `supports_venue_protection`, and the
account guard returns "held" when no lock exists — which was checked by re-running window A rather than
asserted: `+154.8167 % / −14.4114 %` with 1,420 fills, 260 events, 0 errors and identical legs.

### 42.6 Batch 4, the P2 items that mislead a human: sizing without a price, and a dashboard that says LIVE when it does not know (F12, §6.1)

**F12 is the same fail-open shape as F03, one layer up.** `venue_rules` turned an unknown price into a zero
size requirement, so the audit's M probe returned `sufficient: true` for ten levels, 100 USDT, `minNotional` 5
and `minQuantity` 0.001 **with no price** — although at 60,000 that quantity floor means 600 USDT. A quantity
floor is a *size* floor and cannot be evaluated without a price, so the check now reports
`binding: unverifiable` and `sufficient: false`, with the reason in `warnings`, and `run_live --symbols` exits
3 instead of 0. The same rule covers `marketMinQuantity`, because that is the floor the flatten path has to
clear. Nothing about the *verifiable* cases changed: with a price the binding minimum is computed as before
(and the tests pin both directions, so "always fail" is not the fix).

**The dashboard was reassuring exactly when it should not be.** It read a hard-coded `live_state.json` — so a
dry-run engine's page described a *different* file than the engine wrote — degraded a missing or corrupt file
to `{}`, and then rendered `st.dry_run ? 'DRY' : 'LIVE'`, which makes an empty object read as **LIVE** with the
safety latch shown as normal and a formatted timestamp as the only heartbeat signal. Now:

* `Dashboard(state_path=...)` is given the engine's real path, and `run_live.py` passes `engine.state_path`;
* `/api/snapshot` carries a `state_status` block (`OK` / `MISSING` / `UNREADABLE` / `STALE`, the path, the
  heartbeat age in seconds and, for `UNREADABLE`, why);
* the page renders the mode from `st.dry_run` **only when it is a boolean** (`未知` otherwise), shows the state
  status and file name, shows the heartbeat age and marks the row `STALE/UNKNOWN` past
  `STALE_STATE_SECONDS = 900`, replaces leg/position/margin values with `未知` when the state is not `OK`, and
  shows the latch as `未知` rather than `正常` in that case.

That is the same principle as §38's watchdog, applied to the screen instead of the account: a page being
reachable is not evidence that anything is running.

### 42.7 Batch 5: the ETH rebuild had a shelf life, and its warm-up was measured wrong (F08, F11)

**F08 was a clock, not a fault.** `output/eth_semantic_history.csv` is frozen at 2026-08-07, and the rebuild
that extends it evaluates the cached pipeline one hour before each missing session start. Its hourly frame came
from a single capped 1,500-bar fetch (~62 days), so the moment the cache fell further behind than that, the
earliest missing session had no data and `eth_semantic_history_stale` refused the ETH grid **permanently** — a
restart cannot help, because the file on disk is frozen.

Fixed by making the depth a computed quantity instead of a constant:

* `signals.required_semantic_hourly_bars()` returns the bars needed to reach the earliest missing session
  (0 when nothing is missing, so the shallow default survives for the normal case);
* `LiveDataGuard.fetch_klines_paginated()` walks backwards with `endTime` until it has that many, or until the
  venue runs out — the same helper `daily_klines_for_gate` now uses, so the gate and the rebuild share one
  pagination path instead of two;
* the engine computes the depth (`_semantic_hourly_bars()`, per tick, on a memoised cache read) and passes it
  into **both** snapshot paths — `minimal_snapshot_for_event` (the live tick) and `snapshot` (diagnostics) —
  while `historical_data.minimal_snapshot_for_event` accepts and ignores it, because the replay's database
  already holds the full history.

The audit's acceptance criteria are tested: 90/180/365 days past the cache tail each require more than one
capped fetch (≈ `days × 24 + warm-up`) and are rebuildable, a short frame still fails closed, and **keeping
only the window the rank needs preserves the value**. Window A re-run is unchanged: `+154.8167 % / −14.4114 %`
with 1,420 fills.

**Writing that equality test found a second defect in the same change, which is the part worth keeping.**
`ETH_SEMANTIC_MIN_HOURLY_BARS` was 96 — "a 72-hour channel plus a 24-hour drift". It is **143**: the crossing
series is a `rolling(72)` over a series that is itself built from `rolling(72)` channel extremes, so the
earliest index any term needs is `i − 142`. At 96 bars the earliest rebuilt session got a *different* `n_cross`
than a deeper frame produced (5 against 13 in the probe), so the semantic rank would have shifted silently for
exactly the sessions the rebuild exists to add. The windowed-versus-deep equality test is now the guard on that
constant, and it is the test that would have caught the original 96.

**F11 was the reporting half of the same principle as F12.** The replay report's `errors` counts only what
reached its own event stream, while `low_freq_tick` catches failures in the decision, monitor, grid reconcile,
protection and risk phases, logs them and carries on — so a window in which a phase failed on *every* tick
could still print `errors 0`. `StructuredLogger` now counts them at the one funnel every phase uses
(`error_counts` by phase, `error_count`), and the report carries `internal_errors` and
`internal_error_count`. Counting at the funnel matters: a per-call-site list is one refactor away from being
wrong, and the audit's N probe — a risk phase that raises, the tick still returning, the latch staying false —
is now recorded rather than merely survived.

### 42.8 Batch 6: a replay no longer trades on a bar that stopped arriving (F09)

The database's perp minute coverage is neither uniform nor as long as the stored windows claim: ETH 1m stops at
**2026-08-11 12:50 UTC**, SOL 1m at **2026-08-13 03:05**, while the hourly frames run to 2026-08-22 and window B
ends 2026-08-16. `risk_bar()` returned the most recent bar at or before the simulated moment with **no age
bound**, and the replay handed that same bar to `set_bar()` on every subsequent simulated minute — so for the
tail of such a window one frozen bar decided limit fills and accrued funding again and again, while the per-event
snapshot answered `data_status: OK` regardless and decisions kept being evaluated. The audit's O probe: a query
at 2026-08-16 returned a minute bar **107.17 hours** old.

Fixed at three points, each of which can fail on its own:

* `risk_bar(..., max_age_hours=RISK_BAR_MAX_AGE_HOURS = 2)` refuses a bar older than the bound — generous for a
  database with ordinary gaps, tight enough that an ended window cannot keep trading — and
  `max_age_hours=None` restores the old behaviour explicitly, which is how the probe above is reproduced;
* `HistoricalDataProvider.coverage()` reports the age of both intervals and `minimal_snapshot_for_event()`
  derives `data_status` from it, so a decision past coverage is deferred through the existing `data_not_ready`
  path instead of being evaluated on a bar that no longer arrives. A provider with no simulated clock (the
  shadow tools) keeps the historical answer and says why;
* the replay loop sets the provider's clock (`hist.now = replay_now`), skips the feed when a coin has no usable
  bar, and counts the skips: the report carries `stale_bar_skips` per coin, so "this window was shorter than it
  claims" is a number rather than an inference.

The hourly bound is separate (`RISK_HOURLY_MAX_AGE_HOURS = 3`) because the asymmetry is real: at 2026-08-16 the
hourly frame is current while the minute frame is four days old, and only the minute gap makes the decision
unusable.

Both windows are being re-measured rather than assumed, because this change is *supposed* to move them: the
stored window B result covers a tail that was simulated on a frozen bar. Until that measurement lands this
finding is recorded as **INCONCLUSIVE rather than closed** — the mechanism is fixed and tested, but whether the
stored numbers move, and by how much, is exactly the kind of thing that must be measured instead of asserted.
(The run is also measurably slower than previous ones for reasons not yet explained; that is noted here rather
than glossed over, because a replay whose runtime doubled is itself worth understanding. It has since been
explained and fixed: a deferred decision is retried every minute, and the coverage check rebuilt a full-frame
pandas mask on every call — the hourly close times are now a cached array queried with `searchsorted`.)

**And the first measurement attempt found a second defect in that same gate, which is why F09's row stayed
INCONCLUSIVE.** The gate treated a coin whose history has not begun as `missing`, and
`minimal_snapshot_for_event` checks all three coins for a trend decision — so from 2020-01 until SOL's data
starts, *every* decision deferred and was retried every minute: **66,535 `data_not_ready` events**, a 15 MB
event log, hours of runtime, and no trend entries at all while BTC and ETH were fully covered. Two things were
wrong at once: "has it started?" is not "is it fresh?" (a coin that does not exist yet belongs to the signal
layer's existing per-coin `insufficient_data` handling, not to a blanket refusal), and a deferred decision
re-running the whole snapshot every minute is a retry storm. `coverage()` now reports `started`,
`_event_data_status` puts such coins in `not_started` with a note (status still `OK`), and the refusal for data
that *has* ended is unchanged and tested. The storm is bounded by that fix in practice; making the deferral retry
itself cheaper is recorded as the remaining item rather than assumed.

**Measured outcome (2026-09-17, `legacy_absolute` funding so that F09 is isolated from F10).** Both owner
windows were re-run on `main` at `9a35270`, which carries F09 and not F10:

| Window | Stored baseline | With F09 | Δ | Fills | `stale_bar_skips` |
| --- | --- | --- | --- | --- | --- |
| A 2020-01-01..2023-01-01 | +154.8167 % / −14.4114 % | **+154.8153 % / −14.4114 %** | −0.0014 pp / 0.0000 pp | 1420 → 1424 | SOL 128,781 |
| B 2023-01-01..2026-08-16 | +205.1102 % / −13.3684 % | **+205.1102 % / −13.3684 %** | 0.0000 pp / 0.0000 pp | 2194 → 2194 | ETH 5,755, SOL 4,014 |

Window B is not merely close to the stored numbers, it is identical on **every field the audit compared**: the
post-F09 report equals the audit's replicated `B-current.json` in all 17 shared fields (performance, attribution,
events, final positions, final open orders, risk budget), differing only by the fields added since
(`funding_mode`, `internal_errors`, `internal_error_count`, `stale_bar_skips`). That is the honest shape of this
finding: the defect was **latent in the two stored windows, not realised**. The replay's last activity in window B
is 2026-08-09 16:00, before ETH's minute data ends (2026-08-11 12:50); the 9,769 skips counted there are
deferred-decision retries after coverage ended, and no fill or funding accrual in the stored result depended on
the frozen bar.

Window A moves by four fills because of the *other* half of the F09 batch, the `not_started` gate repair: before
it, every trend decision from 2020-01 to 2021-04 deferred while SOL was unlisted, so no trend entry could be
taken in that stretch. The four extra fills cost 0.0014 pp. Nothing else changed: 260 events, 0 errors, 0
internal errors, and identical leg counts (BTC_grid 32, BTC_trend 19, ETH_grid 22, ETH_trend 8, SOL_trend 6).

Runtime is a second, smaller result: on an otherwise idle machine window A took ≈21.5 min and window B ≈23.4 min
(report timestamps against the first run's process start), and the deferral storm that produced 66,535 events and
a 15 MB log is gone — these reports record 260 and 405 events.

### 42.9 Batch 7: funding followed the position's size, not its direction (F10)

`MockClient.accrue_funding` charged `abs(quantity) × rate`, so a long and a short were both charged a positive
rate. The audit's L probe: 10,000 notional at +0.01 %/8 h pays 1 on the long **and** 1 on the short, where the
usual settlement has the short receive it. The default replay path also charged the configured baseline hourly
rate for the whole window instead of the real per-period series, and real funding changes sign — so a fixed
positive rate is not conservative in either direction, it is simply a different cash flow.

Fixed by making the model explicit and directional:

* `MockClient.accrue_funding(rate, directional=...)` uses the **signed** position, so a long pays a positive rate
  and a short receives it (`funding` accumulates as a cost, and a rebate is negative). `directional=False` is kept
  and is exactly the legacy model the stored reports used, which is what makes the two comparable;
* `MockExecution(config, funding_mode=...)` carries the choice, `set_funding_series(coin, series)` supplies the
  real rates, and `_funding_hourly_at()` looks up the rate in force at the simulated moment. The baseline rate
  remains the fallback when no series is available, and an unusable series falls back to it rather than guessing;
  **this bullet was wrong when it was written** — the series holds per-settlement amounts, and charging them as an
  hourly rate over-charged eightfold. §42.12 records what the measurement showed and how the model was corrected;
* `replay_engine` exposes `--funding-mode {directional,legacy_absolute}` (default `directional`), feeds the
  provider's per-coin funding series into the backend, and **records the mode in the report** — an artifact that
  does not say which accounting produced it is not reproducible. Both windows are re-measured in both modes; the
  F09 measurement ran with the legacy model and this one with directional, so the difference between the two
  isolates F10 from F09 rather than mixing them.

The boundaries the audit named that this does **not** fix belong in the same place, because they are the same
kind of claim: the simulator fills a default limit order fully at its stated price when the minute's high/low
touches it (no book, queue, dynamic spread, partial fill, rejection, rate limit, liquidation or ADL); the mock
tick is fixed at 1; `available_margin()` reports total equity rather than free margin; and the venue grid stop
does not exist in a backtest, so F03/F04/F07's protection state machines are exercised by fakes and by the venue
only. The audit's own fairness note applies: the measured trend risk events in the A/B reports stayed below 1×
equity (max ≈ 0.91/0.93), so "the code allows a 2× cap" is not evidence that those reports over-used margin —
but none of this is evidence that the simulated fills were *available* at those prices either.

**Measured outcome (2026-09-17).** Both windows were re-run with `--funding-mode directional` on the settlement
model of §42.12 (`fix/prelive-f10-settlement`, `1937384`), against the same windows with `legacy_absolute` on
`main` at `9a35270` — the same database snapshot, the same configuration (`live_config.json` SHA-256
`7d4d95b5145afd2819d502c3a241cccf5a35b9f9c0fd077e6e0795eb64097813`, unchanged from §39.6), and the same
`--execution-profile legacy_mock_compatible`:

| Window | Model | Return | Max drawdown | Funding cost | Fees | Final equity | Fills |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | `legacy_absolute` | +154.8153 % | −14.4114 % | 34.6174 | 14.1076 | 1019.2610 | 1424 |
| A | `directional` | **+138.9567 %** | **−15.0023 %** | **75.5142** | 13.8124 | 955.8267 | 1424 |
| B | `legacy_absolute` | +205.1102 % | −13.3684 % | 53.6836 | 24.5255 | 1220.4407 | 2194 |
| B | `directional` | **+211.4698 %** | **−13.1198 %** | **36.0164** | 24.6336 | 1245.8794 | 2194 |

Against the stored baselines (which used the legacy model), the corrected accounting moves window A by
**−15.86 pp** of return and −0.59 pp of drawdown, and window B by **+6.36 pp** of return and +0.25 pp of
drawdown. Three things are worth stating plainly:

* **The correction is not uniformly pessimistic, which is the audit's point.** Real funding cost 2.18× the
  baseline rate over 2020-2022 (+40.90 USD on a 400 USD account, 10 % of starting equity) and 0.67× over
  2023-2026 (−17.67 USD: the strategy's short legs *received* funding in that regime). A fixed positive baseline
  rate was not a conservative simplification; it was a wrong cash flow that happened to flatter one window and
  penalise the other.
* **The edge survives it on both windows**: +138.96 % over 2020-2022 with a −15.00 % drawdown, and +211.47 % over
  2023-2026 with a −13.12 % drawdown. Those are the numbers to quote now; the previous pair overstates A.
* **Decisions did not change.** Fills and leg counts are identical in both windows (A: 1424 fills, legs
  BTC_grid 32 / BTC_trend 19 / ETH_grid 22 / ETH_trend 8 / SOL_trend 6; B: 2194 fills, 55 / 22 / 34 / 11 / 13),
  and events/errors are unchanged (260 and 405 events, 0 errors, 0 internal errors). Funding is a cost applied to
  equity, not a trigger; only the cash-flow accounting moved. Fees differ slightly (A: 14.1076 → 13.8124) because
  the equity-dependent risk caps size positions against a lower equity path.

The F09 measurement of §42.8 was run with the legacy model and this one with directional, so the difference
between the two tables isolates F10 from F09 rather than mixing them. The first `directional` attempt (an 8×
funding over-charge, §42.12) returned +3.9132 % / −42.3062 % and is retained only as evidence of that defect.

### 42.10 Batch 8: the byte row measured the checkout, not the repository

The audit's §7 reports one failing check on a fresh clone and names its cause exactly: the documented tracked-byte
total (10,118,447) against a clone's measured 10,194,953, a difference of 76,506 bytes across 531 files that
differed **only** in CRLF versus LF, with zero content difference. It classified the failure as a portability
problem in the check and declined to fix or bypass it. Audit §9 item 5 accepts "换行检查可跨平台通过" — the newline
check passes across platforms — as part of pinning a trustworthy backtest identity, so this was the last open
item of item 5 that does not need an exchange or a new measurement.

Reproduced in this batch before touching anything, in a fresh worktree of `9a35270` (the same construction the
audit used):

```
FAIL inventory_counts: 1 issue(s)
     docs/CURRENT_STATE_INVENTORY.md: 'Tracked regular-file bytes' says 10,312,066
     but the tree has 10,387,807 (excluding the inventory document itself)
```

Both sides of that comparison summed each tracked file's size **on disk** — `scripts/update_inventory.py:main`
(writer) and `scripts/check_doc_truth.py:check_inventory_counts` (checker) — so both agreed with each other and
with the machine they ran on. The row is a claim about tracked content, and git materialises the same blob
differently per checkout: this repository has no `.gitattributes` and inherits `core.autocrlf=true`, so untouched
files are CRLF here and LF in a clone that checks out without conversion. A measurement of the checkout cannot
serve as a checked claim about the repository.

Fixed once, in one place:

* `scripts/update_inventory.py:content_bytes` counts **LF-normalised** content
  (`len(raw) - raw.count(b"\r\n")`), which is the size git stores for a text file and is therefore identical in a
  CRLF checkout, an LF checkout and a fresh clone. That function is the only definition of the row;
* `scripts/check_doc_truth.py` loads that same function by path and uses it, instead of carrying a second copy of
  the formula. Two copies that agreed is what made the defect invisible: the checker confirmed the writer, not the
  repository;
* the inventory document states the convention under §1, and the recorded total is regenerated in the normalising
  form (`10,225,088` at this commit, excluding the document itself).

Verification, not inference: the fresh CRLF worktree that reproduced the failure now passes, and the checked
number is produced by the same code path in both `update_inventory.py --check` and `check_doc_truth.py`. Five
tests pin the invariant rather than the number — same text measures the same as LF or CRLF, a whole checkout
totals the same either way, mixed line endings inside one file normalise, multi-byte characters count as bytes
rather than characters, and neither script may measure the row from on-disk sizes again. The check's own failure
message is unchanged, so a real content drift still reads the same way.

**A second instance of the same shape, found by merging that fix.** `git ls-files` lists a path once per index
stage, so resolving a merge by editing the working tree without `git add` makes every count and the byte total
measure the conflict: three conflicted documents became **945 entries and 11,576,247 bytes** for a 939-entry tree,
and the wrong numbers were written, because writer and checker both read the same index — the same failure mode as
the raw-size formula, one layer down. `unmerged_paths()` (in `update_inventory.py`) now refuses to measure at all
while `git ls-files -u` is non-empty (exit 2, nothing written), and `check_doc_truth.py` gained an
`unmerged_index` check that reports the conflicted paths before anything else, so CI fails loudly instead of
comparing a broken index with itself. Three tests cover the listing, the clean case, and the refusal to write.

The audit's second named item 5 requirement, "内部错误与模型失败计数", is F11's funnel (`error_count` from the
`error` event funnel) plus the model-usage counters the audit itself read in §8; item 5's "同一
config/data/code/environment" identity is §39.6's record, and its directional-fee requirement is F10. What
remains of §9 item 5 after this batch is the environment lock: the audit's interpreter (Python 3.12.10, pandas
2.2.3, numpy 2.4.4) is not the locked live environment (pandas 3.0.5, numpy 2.5.3), and passing tests here is not
a statement about that environment.

### 42.11 Batch 9: the report now states whether its input covered its window

Audit §9 item 5 asks for "完整数据覆盖" (complete data coverage) alongside the code, config, data and environment
identity. F09 fixed the *behaviour* — a replay no longer decides on a minute bar that stopped arriving — and
records `stale_bar_skips`, but a report still said nothing about whether the window it named was covered by the
input at all. F09's own audit probe found a 107.17-hour-old minute bar inside window B; a reader of that report
had no way to see it.

Measured first, read-only, straight from `data/market.db` (perp, in-window rows):

| Window | Symbol | 1m first | 1m last | Gap at window end |
| --- | --- | --- | --- | ---: |
| A (2020-01-01..2023-01-01) | BTCUSDT | 2020-01-01 00:00 | 2023-01-01 00:00 | 0.0 h |
| A | ETHUSDT | 2020-01-01 00:00 | 2023-01-01 00:00 | 0.0 h |
| A | SOLUSDT | 2020-09-14 07:00 | 2023-01-01 00:00 | 0.0 h |
| B (2023-01-01..2026-08-16) | BTCUSDT | 2023-01-01 00:00 | 2026-08-16 00:00 | 0.0 h |
| B | ETHUSDT | 2023-01-01 00:00 | **2026-08-11 12:50** | **107.17 h** |
| B | SOLUSDT | 2023-01-01 00:00 | **2026-08-13 03:05** | **68.92 h** |

So window A's minute input covers its window for all three coins (SOL simply starts later, 2020-09-14, which is
why the trend leg has no SOL entries before 2021-04), and window B's does **not**: the last 4.5 days of ETH and
the last 2.9 days of SOL have no fresh minute bar. BTC is covered to the final minute. Hourly inputs come from
`binance_futures_klines`, whose coverage is `2020-01-01 01:00` to `2026-08-22 23:59` for BTC and ETH and
`2020-09-14 08:00` to the same end for SOL — so it reaches past both window ends and this is a minute-frame gap,
not a total data gap, which is exactly the distinction F09 had to make and the one a report must not blur.

One consequence of measuring rather than assuming, which the coverage block makes visible: the provider asks for
`load_start = start - 240 days` of warm-up, and the hourly table **begins** on 2020-01-01, so window A has no
hourly warm-up at all before its own start (the daily slow-volatility gate is a separate source, the `candles`
table's 1d rows, which does go back further — see `gate_daily`). The stored A result was measured under exactly
this input, so nothing here changes it; it is now stated per report instead of being discoverable only by
querying the database.

`HistoricalDataProvider.window_coverage(coins, start, end)` now computes this from the frames the run actually
loaded, and `replay_engine` records it as the report's `data_coverage` block:

* per symbol: `minute_first`/`minute_last`, `hourly_first`/`hourly_last`, the gaps in hours at the window end,
  `listed_at_window_start`, `covered_at_window_end`;
* per run: `listed_after_window_start`, `data_ends_before_window_end`, `covers_window_end`, and the freshness
  bounds used (`freshness_bounds_hours`), which are the data guard's own `RISK_BAR_MAX_AGE_HOURS` (2.0) and
  `RISK_HOURLY_MAX_AGE_HOURS` (3.0). "Covered" in the artifact therefore means the same thing as "usable" at a
  decision, instead of being a second, differently-defined claim about the same bars;
* a symbol that is not listed when the window starts is reported as `listed_after_window_start`, **not** as a
  truncation — conflating those two is the F09 gate defect that deferred every decision from 2020-01 to
  2021-04, and the artifact would repeat it in prose.

Six tests pin the distinctions: a covered window reports no gaps; a frame ending before the window is reported
with its gap; a coin listed after the window start is not a truncation; a coin with no data at all is uncovered;
and coverage uses the guard's own bounds (a minute frame inside the bound with a stale hourly frame must fail).
`REPLAY_COINS` is now one constant, so the coverage block and the funding wiring cannot disagree about which
symbols a run depends on.

**Demonstrated on real data (2026-09-17).** A 2026-07-01..2026-08-16 replay on the merged code (110 fills,
+3.0719 % / −0.8254 %) records `covers_window_end: false` and `data_ends_before_window_end: ["ETH", "SOL"]`:
BTC minute bars run to 2026-08-16 00:00 (gap 0.0 h), ETH to 2026-08-11 12:51 (gap 107.15 h) and SOL to
2026-08-13 03:06 (gap 68.9 h), while all three hourly frames reach the window end. Its `stale_bar_skips`
(ETH 5,755 / SOL 4,014) are **exactly** window B's counts, which is the consistency check that the block
describes the same minutes the engine skipped rather than a parallel estimate. Report:
`.local-evidence/strategy-research/_f09f10-replay/coverage-demo-2026-07-01..2026-08-16.json`.

Two honest consequences, recorded rather than implied:

* **Window B's stored +205.1102 % was produced under the pre-F09 code, whose last days could have re-decided on
  the same stale 2026-08-11 bar** (fills and funding included). Measured after the fix (§42.8): they did not —
  window B's last activity is 2026-08-09 16:00, before the gap, and the post-F09 report reproduces the audit's
  replicated B report in all 17 shared fields. The defect was latent in these windows, not realised, and the
  coverage block is what makes the difference between "latent" and "invisible" checkable.
* **Reports written from now on carry four more fields than the stored ones** (`funding_mode`,
  `internal_errors`, `internal_error_count`, `stale_bar_skips`, and now `data_coverage`). So the audit's §8
  result — the current code reproducing the historical B report *byte for byte* — holds **behaviourally** and no
  longer **byte-wise**: at `9e185e2` it held byte-wise, and after these batches every field the audit compared is
  still identical (17/17, measured in §42.8) while the file is larger by the added fields. Both halves are worth
  keeping: the first is what "the stored result is reproducible" means, the second is why a byte hash of a report
  is a statement about a schema version as much as about the strategy.

### 42.12 Batch 10: the funding series is per settlement, not per hour

The F10 measurement caught the F10 fix. Running window A in `directional` mode against the same window in
`legacy_absolute` mode returned:

| Model | Return | Max drawdown | Funding cost | Final equity |
| --- | ---: | ---: | ---: | ---: |
| `legacy_absolute` (baseline hourly rate, both sides) | +154.8153 % | −14.4114 % | 34.6174 | 1019.261 |
| `directional`, first version | **+3.9132 %** | **−42.3062 %** | **408.8993** | 415.653 |

A 150-point difference from a funding-accounting change is not a finding, it is a smell. The funding table stores
**per-settlement** rates (`funding.funding_time` / `funding_rate`, 8 hours apart on this venue), and
`_funding_hourly_at` handed that entry straight to `accrue_funding`, which charges `rate / 60` per simulated
minute — so a position was charged the full 8-hour rate **every hour**, eight times what the venue charges. The
legacy path was not affected (it charges the configured baseline *hourly* rate, so its shape was right and only
its rate source was wrong). The evidence is in `_db_coverage_probe`-style inspection of the series spacing plus
the unit probe the new tests now pin: 10,000 notional at +0.01 %/8 h must cost 1 USD, and the first version cost 8.

Fixed by modelling the settlement instead of spreading a mis-scaled rate:

* `MockClient.settle_funding(rate)` charges the **full amount once**, on the signed position's notional at the
  settlement instant. Spreading the entry evenly across the interval was the other candidate and is wrong in both
  directions, because settlement charges whatever is open at the instant: a grid that closed an hour earlier owes
  nothing, and one that opened a minute earlier owes the whole amount — and grids open and close inside an
  interval;
* `MockExecution._settle_funding_events` charges each event the simulated clock has passed, once, tracked per coin
  by event count. Events before the run's first tick belong to the provider's 240-day warm-up and are skipped (the
  position is empty at the start anyway, but the rule makes the first tick's behaviour explicit rather than
  accidental); an event exactly at the first tick is charged;
* `_funding_hourly_at` still exists, now as the **hourly equivalent** (entry ÷ the series' actual median spacing)
  for callers that want a rate, with the spacing measured from the series rather than assumed to be 8 h;
* the `directional` mode with **no** series keeps charging the baseline hourly rate per minute — the fallback is
  unchanged and still tested.

Nine new tests pin the semantics: eight hours of ticks charge one settlement rather than eight, the audit's probe
amount (1 USD on 10,000 notional at +0.01 %/8 h) for both sides, a flat position owes nothing, a position opened
after a settlement is not charged for it, repeated ticks at the same minute do not double-charge, warm-up events
are skipped, an event at the first tick is charged, replacing the series restarts tracking, and the no-series
fallback is still hourly.

**What is recorded as invalid, and why it matters:** the first `directional` window-A run
(`A-directional-BUGGY-8x-overcharge.json`, retained in local evidence) is an artifact of this defect, and its
−150-point delta must not be quoted as a funding finding. The corrected `directional` numbers come from the
re-measurement recorded in §42.8/§42.9. The general lesson is the one this whole batch sequence keeps producing:
the mechanism text and the unit tests agreed with each other and still described the wrong cash flow — the
end-to-end measurement against the stored baseline is what disagreed, which is why the measurement is part of the
fix rather than paperwork after it.

## 43. Independent recheck 2026-09-18 (`RECHECK_REPORT.md`, 13,616 bytes, sha256 `f033c537…`)

The recheck reviewed `8538e40` against the audited `9e185e2`, ran the full suite green, and then reproduced six
states the suite does **not** assert. Its verdict: real, verifiable progress, but the P1 set is not closed. All six
were reproduced here before any change, with the recheck's own probe
(`.local-evidence/recheck/probe.py`, run from `.worktrees/prelive-recheck-20260918`; results kept as
`probe-results.json`), and the probe was re-run unchanged against the fixes with its assertions disabled
(`-O`) so the *state* it observes can be compared, not just its verdict.

### 43.1 Batch 11: the grid stop's own state machine (R2, R3, R5)

Three defects sit in `LiveEngine._ensure_grid_stop`, one per state it did not distinguish. All three are
**regressions or omissions of the F04/F07 work**: arming, adopting and fill-detection were each implemented, and the
transitions between them were not.

| Finding | Probe state | Before | After |
| --- | --- | --- | --- |
| **R2** | stop already filled (`executed_qty` 5), inventory flat, one plain rung resting | grid kept running, stop identity cleared, rung still resting, no disaster record | session ends (`grid_stop` + `grid_native_stop_filled`), book cancelled, `last_grid_stop` recorded |
| **R3** | first confirmation UNKNOWN, stop visible on the next tick | engine cancelled its **own** stop as `unresolved_superseded`, kept the pre-cancel snapshot as canonical, one protective order ever sent, 5 units unprotected | stop adopted under the same identity, no cancel, `total_placements` 1, canonical remembered |
| **R5** | two ticks with an ambiguous placement | 2 placements, 2 identities, 2 unresolved | 1 placement, 1 identity, latched |

**R2** — the flat branch cleared `stop_identity`/`unresolved_stop_ids` and returned *before* the fill history was
read (the history checks were further down the same function). Flat is exactly what a trigger leaves behind, so a
real disaster stop became an ordinary session end: the grid stayed alive, its remaining rungs could re-open the
position, and nothing recorded that protection had fired. The session's own identities are now checked first, with
a **tri-state** `_grid_stop_fill_state` (`FILLED` / `NOT_FILLED` / `UNKNOWN`): a fill ends the session through the
existing `disaster_stop` path; a definitive "no record" clears as before; **an unreadable read latches and keeps
the identity** instead of being read as "not filled" — the same conflation as R1, one layer down. Acceptance
covers both endings the recheck asked for: partial fill with the stop gone ends the session, partial fill with the
stop still standing keeps protection.

**R3** — an identity whose confirmation comes back UNKNOWN is both `stop_identity` and unresolved. Adoption required
`stop_identity is None`, so on the next tick our own stop failed that test and was cancelled as if it were a
foreign leftover; the code then kept using the `by_identity` map captured **before** the cancel and concluded the
(now cancelled) order covered the position. The loop now separates three cases explicitly: *our own canonical whose
confirmation was delayed* (adopt under the same id), *a genuinely foreign or duplicate order* (cancel), and *our
own order that no longer fits the inventory* (leave it standing, free the slot, and let the make-before-break
replacement supersede it only once the replacement is confirmed).

**R5** — every round with an unknown outcome minted a fresh identity. Persisting the ids (F07) stopped them being
forgotten; it did not stop them multiplying. The lifecycle is now explicit and bounded, and both bounds are
persisted so a crash loop cannot reset them:

* an identity **we sent and could not confirm** is *observed*, not replaced: `stop_unresolved_attempts[id]`
  counts observations and a replacement only follows once `STOP_UNRESOLVED_OBSERVATION_BUDGET` (3) is spent;
* an identity **restored from state** that the venue has no record of, or one we had **confirmed standing** that
  then disappeared with no fill record, is replaced at once — the venue gave a definite answer and the inventory
  is unprotected while we deliberate;
* replacements sent with nothing ever confirmed are capped at `STOP_UNRESOLVED_MAX_REPLACEMENTS` (2), and
  `STOP_UNRESOLVED_MAX_IDS` (3) caps the queue; at either cap the engine latches, shouts
  (`grid_stop_unresolved_overflow`) and **sends nothing**, because another signed write makes a duplicate stop
  more likely, not protection more likely;
* a replacement requires a **terminal** record (`CANCELLED`/`EXPIRED`/`REJECTED` with zero executed quantity,
  `_grid_stop_outcome`); an absent history entry is *not* such an answer — that is what makes R5's probe state
  stop producing a second identity;
* any confirmation or adoption sets `stop_unresolved_attempts[id] = 0` and clears the replacement counter.

Fifteen tests in `live_trading/tests/test_recheck_stop_state_machine.py` pin these states, including the ones the
recheck named as acceptance criteria (partial and full fill endings), the delayed-confirmation adoption, the
make-before-break replacement, the observation budget, the replacement cap, the terminal-cancellation fast path,
and a state round trip of both counters (with a restore that fails closed on a non-integer budget).

**Still open from the recheck, and deliberately not claimed here:** R1 (a failed trade-history query still infers
"filled" in the grid planner, and the documentation's §42.2 claim contradicts the code — `weekend_grid_bot/grid.py`
is untouched by this batch), R4 (an exception from the exit helper skips the persisted `exit_pending` flag), and R6
(the stress replay CLI passes `funding_mode` to a factory that does not accept it). All three are fixed and verified in §43.2 below; the recheck's verdict — **not ready for real orders** — still stands, because it also rests on the audit's item 6 (exchange
semantics) and item 7 (prospective evidence), neither of which is a code fix.

### 43.2 Batch 12: an unknown read is not a write, and the exit intent comes first (R1, R4, R6)

**R1 — a failed trade-history query was treated as a fill.** `SodexClient.recent_trade_clord_ids` returns `None`
when the query fails ("caller then falls back to legacy 'assume filled' behavior", as its own docstring said), and
`grid.plan` read that as *this rung filled*: `if str(key).startswith("fill-") or traded is None or key in traded`.
The recheck's two arms show what that buys — history definitively empty: 0 inferred fills, 0 placements; history
query failed: 1 inferred fill and **1 non-reduce-only replacement order** built from an identity nobody had
reconciled. `None` now means what it says: the planner only infers a fill from `traded` containing the identity
(`traded is not None and key in traded`), and anything else — including a definitively empty set — preserves the
identity and occupies its level, which is the F07 rule the original batch-1 note referred to. On top of that the
engine freezes placements for the tick (`grid_placements_frozen`, with the number withheld) while the history is
unreadable, and the existing `mutations_frozen` path keeps seeding frozen too. Cancels stay allowed: removing
exposure is safe with an unknown book. Three legacy planner tests had relied on the old default (`traded` omitted
meant "assume filled"); they now state the venue's evidence explicitly, and a control test holds that a *reported*
fill is still acted on, so the fix is a rule and not a blanket ban.

**R4 — the exit intent was assigned after the work it was supposed to gate.** `_attempt_grid_exit` set
`leg.exit_pending = True` *after* `_cancel_all` and `_flatten` returned, so anything that is not a return value —
the unverifiable-journal `RuntimeError` the recheck drove through the real
`SodexExecutionLayer.cancel_and_confirm_open_orders → get_open_orders_for` path, a state-file I/O error, or the
process dying between the two calls — jumped over the assignment and left the leg in its normal running state. The
next tick then placed a non-reduce-only top-up on a leg that had already decided to close. The intent (and its
reason) is now set and **persisted before the first external call**, so every failure path, including a crash
between the calls, resumes the exit instead of the grid. A test asserts the state was saved before the raising
call and that the leg places nothing afterwards, and a second asserts the flag round-trips through the state
document.

**R6 — the stress CLI could not start.** `main` constructs every backend as
`EXECUTION_FACTORY(cfg, funding_mode=args.funding_mode)`, but the stress branch was still
`lambda cfg: StressComparisonMockExecution(cfg, profile)`, so every non-none `--execution-stress-profile` died with
`TypeError: main.<locals>.<lambda>() got an unexpected keyword argument 'funding_mode'`. The stress factory is now
a named `stress_execution_factory(profile)` whose signature matches the contract, and
`StressComparisonMockExecution` accepts and **forwards** `funding_mode` rather than ignoring it: a stress run on a
different cash-flow model would not be comparable with the plain runs it exists to stress. Verified two ways — five
tests pin the CLI-to-factory contract for both factories, and a probe that runs the real `main` argument path with
the real configuration and a no-I/O data provider now **completes** a one-day stress replay (`synthetic: true`,
`calibrated_to_exchange: false`) instead of raising.

Thirteen new tests plus three updated planner tests; the recheck's own probe arms now report the fixed states: no
inferred fill and no placement for an unreadable history, `exit_pending` true after the raising exit call, and no
`funding_mode` TypeError. The record is corrected rather than rewritten: §42.2's forward reference to batch 2 is
annotated in place as never honoured.
