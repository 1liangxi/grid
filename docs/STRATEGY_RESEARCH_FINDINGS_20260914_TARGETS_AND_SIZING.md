# Targets, sizing, and a withdrawn conclusion — 2026-09-14

**Status:** current for the measurements in §3 and §5. §4's split experiment was
registered on 2026-09-14 and its results are recorded separately when they land.

**What this document is for.** Three things changed in this session that contradict
statements already committed to this repository, and each is corrected here rather than
left standing in an older document:

1. the conclusion that the owner's `2023-2026 >= +200 %` return target is **unreachable**
   is **withdrawn** — it is measured at **+273.62 %**;
2. the `+139.81 %` "zero-cost ceiling" is a bound on the **cost** route at frozen
   position sizing, not a bound on the strategy, and it was propagated without that
   scope;
3. the two target windows are **not** a validation split: both were used for selection,
   so the numbers below describe windows the configuration was fitted to.

---

## 1. Why the target windows still appear in this document

They are the owner's objective function — the targets are stated as "2020-2022 negative
with a large drawdown" and "2023-2026 at least +200 % with drawdown in 10-15 %". Reporting
in those units is correct. Using them to *choose* a configuration is not, and §4
describes the split that now governs selection.

---

## 2. The correction, and how the wrong conclusion was reached

`cost-elimination-cannot-reach-the-owner-targets` measured that adding fees and funding
back to the 2023-2026 baseline caps the return at **+139.81 %**, about 60 pp short of
+200 %. That measurement is correct and stands. Its scope is **the frozen configuration's
position sizing**, because it adds costs back to a path that was generated at
`risk_per_trade = 0.01` and does not revisit sizing.

The error was in the step after it. The session record stated the target was *not
reachable*, and the supporting line for the sizing route was:

> "Sizing: E1 refuted -- identical 184-leg path and 2795 fills at every risk level, and
> the tail moved from grid to trend rather than shrinking."

The first clause is not evidence about P&L. An identical leg path and an identical fill
**count** are exactly what a position-sizing change must produce, because sizing does not
change which signals fire. E1's own stored reports show return rising from **+39.4635 %**
to **+277.1346 %** and Calmar from **0.773** to **8.147** across its four candidates. E1's
ledger row records this correctly and at length; the compressed sentence that travelled
into later summaries did not.

E1's real objections are different, and they are kept: the improvement is monotone to the
top of the frozen family, the trend leg's own drawdown grows from −14.33 to −81.69 USD,
and the tail moves from the grid to the trend rather than shrinking. Those are reasons to
be careful. They are not a reason to call the target unreachable.

---

## 3. Verified numbers on the two target windows

Every row is a stored replay report. `errors 0` and `lifecycle_violations 0` throughout;
`initial_equity 400`; funding is E15's real-funding model unless marked flat.

| configuration | 2020-2022 | DD | 2023-2026 | DD | T1 | T2 | T3 | T4 |
| --- | ---: | ---: | ---: | ---: | :-: | :-: | :-: | :-: |
| baseline (flat funding) | −16.4645 % | −51.0341 % | +118.3509 % | −14.3152 % | n | n | n | Y |
| baseline, real funding | −18.8406 % | −52.5635 % | +121.5564 % | −14.2540 % | n | n | n | Y |
| ETH gate | +28.3494 % | −31.4956 % | +118.3509 % | −14.3152 % | Y | Y | n | Y |
| ETH gate + zero fees (real) | +31.5843 % | −31.2696 % | +132.8929 % | −13.7704 % | Y | Y | n | Y |
| trend risk 0.04 (flat, no gate) | +81.4175 % | −34.0164 % | **+269.3449 %** | −16.4550 % | Y | Y | **Y** | n |
| **trend risk 0.04 + gate + real funding** | **+132.6601 %** | **−31.5449 %** | **+273.6224 %** | **−16.5736 %** | **Y** | **Y** | **Y** | n |
| trend risk 0.03 + gate + real funding | +92.8023 % | −31.5449 % | *pending* | *pending* | Y | Y | ? | ? |

Targets: **T1** 2020-2022 return ≥ 0 · **T2** 2020-2022 drawdown far below the baseline's
−51.03 % · **T3** 2023-2026 return ≥ +200 % · **T4** 2023-2026 drawdown in 10-15 %.

**Three of four are met.** T4 is missed by **1.57 pp** (−16.5736 % against a 15 % bound).

### 3a. Where the improvement comes from

2020-2022: the trend leg stops being a rounding error. Trend contributions go
BTC +61.65 → +326.08, ETH +11.01 → +82.89, SOL +13.29 → +87.39; the grid side barely moves
because its path is unchanged (grid attribution is identical to four significant figures
between risk 0.03 and 0.04 — BTC_grid −146.57 vs −145.45, ETH_grid +176.57 vs +176.55,
SOL_grid +3.18 both, 1428 fills both).

2023-2026 at risk 0.04 with the gate and real funding: BTC_grid +283.57, BTC_trend +396.66,
ETH_grid +115.67, ETH_trend +265.71, SOL_grid −52.86, SOL_trend +85.74.

**The 2020-2022 drawdown is a grid event, not a trend event.** Risk 0.03 and 0.04 produce
the *identical* max drawdown (−31.5449 %) while returns differ by 39.86 pp. That is why
tightening trend risk does not buy drawdown in that window, and it is the reason the
remaining T2/T4 work is grid-side (an exit mechanism, or the grid stress cap) rather than
trend-side.

### 3b. Per-year shape

Leg contributions by the year the leg closed, all seven years of available data:

| arm | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| baseline | −43.1 | −103.4 | +77.6 | +78.3 | +181.5 | +143.1 | +73.5 |
| ETH gate + zero fees (real) | −41.8 | +8.0 | +154.8 | +92.3 | +191.8 | +161.5 | +91.5 |
| trend risk 0.04 | +71.2 | +12.3 | +216.8 | +199.5 | +369.1 | +267.0 | +267.2 |

At trend risk 0.04 **no year is negative**. The baseline loses in 2020 and 2021 and the
recommended gate configuration still loses in 2020; the trend leg earns in 2020 precisely
because it can be short. This is the concrete form of the owner's "trend strategy in
trends, range strategy in ranges": the frozen configuration already contains both legs,
but sizes the trend leg at roughly 1/16th of the grid leg
(`risk_per_trade 0.01` gives mean effective leverage 0.115 against a permitted 2.0, and
`capped` is false in all 47 of 2023-2026's trend risk-budget events), so the book behaves
like a grid-only strategy with a hedge it never uses.

---

## 4. The validation problem, and what replaces the old split

**Both target windows are contaminated as validation surfaces.** Three leaks, each
specific:

1. `risk_per_trade = 0.04` was selected by maximum return on `2020-01-01..2024-12-31`
   (E1's development window), which contains all of 2020-2022 and 2023-2024;
2. the ETH gate was found by scanning 2020-2022 grid legs;
3. **"must not reduce 2023-2026" was applied as an acceptance criterion to every
   candidate rule** — and a criterion applied to all candidates is a selection criterion,
   which quietly turns 2023-2026 into a selection surface rather than a holdout.

The repository has **no virgin holdout left in 2020-01..2026-08**. `market.db` perp and
funding data both start 2020-01-01, so earlier data would have to come from a second
venue; forward observation is not running.

**E21 changes the split** (`.local-evidence/strategy-research/E21-split/FREEZE.md`,
registered before any run):

| role | window | use |
| --- | --- | --- |
| Train | `2020-01-01 .. 2023-12-31` | all four candidates run; the arm is chosen here |
| Validate | `2024-01-01 .. 2026-08-16` | the winner and a pre-declared runner-up, once |

Train spans both regimes by construction (2020 crash, 2021 bull, 2022 bear, 2023
recovery), which is the owner's stated preference rather than the 2020-2022 / 2023-2026
split. Candidates are E1's already-frozen family `{0.01, 0.02, 0.03, 0.04}` with the gate
and real funding held on for every arm, so no new parameter enters the search. The
selection rule is **maximum Calmar on train** — deliberately not E1's rule, which
constrained drawdown by a bound no candidate met and then degenerated into selecting
maximum leverage. `select.py` refuses to run if any validate report exists, so "chosen on
train" is enforced by ordering rather than intended.

**Honest class: `CROSS_WINDOW_ROBUSTNESS`, not `VERIFIED_HISTORICAL_OOS`.** The choice is
made on data that excludes validate, but the *family* was proposed using data that
includes 2024, and E1's declared holdout `2025-01..2026-08` is recorded by the ledger as
spent. This is stronger than what was reported before and weaker than out-of-sample, and
it is stated here so nobody has to infer it.

### 4a. RESULT: the train ranking transferred — both frozen criteria passed

Run to completion on 2026-09-14. Train and validate are the only windows the choice was made and
tested on; the owner's target windows appear nowhere in it.

**TRAIN `2020-01-01..2024-01-01`** — the only surface the choice was made on:

| arm | return | max DD | Calmar | fills | disasters |
| --- | ---: | ---: | ---: | ---: | ---: |
| rp01 (`risk_per_trade` 0.01) | +42.6707 % | −32.1257 % | 1.328 | 1845 | 12 |
| rp02 | +91.4524 % | −31.5449 % | 2.899 | 1845 | 12 |
| rp03 | +147.2248 % | −31.5449 % | 4.667 | 1845 | 12 |
| **rp04** | **+214.8472 %** | −31.5449 % | **6.811** | 1845 | 12 |

Frozen before any validate replay existed: **winner `rp04`, runner-up `rp03`**, ranking
`04 > 03 > 02 > 01`, monotone in Calmar. `select.py` refuses to run if a validate report exists,
so the ordering is enforced rather than intended.

**VALIDATE `2024-01-01..2026-08-16`** — evaluated once:

| arm | return | max DD | Calmar | fills | disasters | CAGR |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **rp04 (winner)** | **+173.5239 %** | −19.8018 % | **8.763** | 1844 | 6 | **+46.78 %/yr** |
| rp03 (runner-up) | +143.9554 % | −18.5444 % | 7.763 | 1844 | 6 | +40.51 %/yr |

- **Primary: PASS.** The winner is positive and beats the runner-up out of sample on **both**
  return (+29.57 pp) and Calmar (8.763 against 7.763), the same order as on train.
- **Secondary: PASS.** Validate drawdown −19.80 % against the worst train drawdown of −32.13 %.
- **Calmar transferred and improved**: winner 6.811 → 8.763, runner-up 4.667 → 7.763. The ranking
  is what transferred; the levels are window-specific and should not be read across.

**The mechanism is exactly as designed.** On validate, `rp03` and `rp04` have *identical* grid
paths — BTC_grid +236.02 vs +235.52, ETH_grid +105.88 in both, SOL_grid −58.05 in both, and the
same leg counts (41 / 18 / 24 / 10 / 7 / 6) — and differ only in the trend legs: BTC_trend +169.25
vs +237.00, ETH_trend +112.75 vs +159.87, SOL_trend +9.98 vs +13.88. The extra cost is real and
bounded (fees +2.64, funding +7.32) and is more than covered. So the out-of-sample gain is the
trend leg doing its job at a size that matters, not an artefact of a different trade path.

**What this does NOT say.** The validate drawdown of **−19.80 % is outside the owner's 10-15 %
band**, and this window is not the owner's 2023-2026 window: it starts in 2024 and ends
2026-08-16, so it excludes 2023 and is not comparable with the +273.62 % / DD −16.57 % measured
on the full 2023-2026 window with the ETH gate on. `SOL_grid` remains the only negative leg at
−58.05, consistent with every other measurement of it. And the ceiling on the evidence class is
still `CROSS_WINDOW_ROBUSTNESS` for the reason given above — the *choice* is validated against
data it was not made on, but the *family* was proposed using data that includes part of it.

---

## 5. The BTC slow-volatility gate: free, and still not worth having

The ETH gate works because an expanding percentile measured against all prior history
self-disables once a high-volatility era is behind it. That is a property of the
construction, so the same gate was built for BTC (`E16-slowvol-generality/`).

It has exactly the predicted shape: 205 gated days, **all** inside `2020-03-12 ..
2021-08-09`, overlapping 31 of 209 BTC grid open-days in 2020-2022 and **0 of 432** in
2023-2026 — and the 2023-2026 replay is **bit-identical** to the ETH-gate-only arm on
return, drawdown, fills, disasters, BTC grid leg count and BTC grid contribution
(+118.3509 % / −14.3152 % / 2368 / 6 / 55 / +274.572).

It is refuted anyway: **2020-2022 falls from +28.3494 % to +23.5952 % (−4.7542 pp)** even
though disasters fell 12 → 11. The prediction written into the freeze beforehand was
+5.9 pp, so the miss is −10.65 pp.

**Mechanism.** The gate removed 8 BTC grid legs (32 → 24) including one disaster, and BTC
grid's own contribution got *worse* (−147.06 → −155.35) because the surviving legs have
different anchors; every other strategy's contribution also fell slightly (BTC_trend
−3.56, ETH_grid −6.10) with unchanged leg counts, because the K=1 allocator sequences
differently. Legs 89 → 81, fills 1428 → 1219.

### 5a. The generalisable lesson

**A leg's contribution is not removable.** Suppressing a set of trades cannot be valued by
summing the contributions those trades made, because deleting a leg changes the anchors,
the equity path and therefore which legs follow. This has now been measured twice with the
prediction recorded in advance both times: E11 predicted +76.90 and measured +28.35; E16
predicted +5.9 pp and measured −4.75 pp. Leg-level sums remain legitimate for *choosing
which experiments to run* — both experiments were correctly prioritised that way — and
must not be reported as results.

**Free is not the same as useful.** The BTC gate cost the 2023-2026 window exactly nothing
and was still not worth having. Self-disabling is necessary for a rule that must not
damage a later window; it is not sufficient.

---

## 6. Owner decisions outstanding

1. **Is a zero-fee venue actually available?** The zero-fee arm is worth +8.22 pp on
   2023-2026 and +3.23 pp on 2020-2022 (real funding, risk 0.01, gate on). It is a venue
   question, not a strategy question, and nothing here tests whether the strategy's maker
   orders would actually earn the maker rate.
2. **Drawdown band or return target — the two are in tension.** The measured frontier
   offers `risk 0.04` at **+273.62 % / −16.57 %** and `risk 0.03` (2023-2026 pending) at a
   lower return with a drawdown that may land inside 10-15 %. Nothing measured reaches
   +200 % inside the band; the closest measured point misses it by 1.57 pp.
3. **Productionising the ETH gate** requires multi-year expanding-percentile state that
   the signal path's ~208-day window cannot supply, so it needs the long-horizon state
   carried into `eth_signal` (or a maintained gate series) before it can run live. It is
   research-hook-only today.
4. **`SOL_grid` remains the only negative leg** at −52.86 in 2023-2026, and it is a real
   loss, not a funding artefact (the real-funding correction moves it +0.38). The
   per-coin disable ablation improves 2023-2026 and slightly worsens 2020-2022, so it is
   a window-conditional call and is not recommended.

---

## 7. Evidence classes in this document

| claim | class |
| --- | --- |
| §3 target-window numbers | `DEVELOPMENT_REUSE` — both windows were used for selection |
| §3b per-year shape | `DEVELOPMENT_REUSE`, descriptive |
| §5 BTC gate result | `DEVELOPMENT_REUSE` on both windows; the bit-identity is exact |
| §4 split design | registered; results carry the class the split earns, at most `CROSS_WINDOW_ROBUSTNESS` |

No claim in this document is `VERIFIED_HISTORICAL_OOS`, and none is `PROSPECTIVE_OOS`.
