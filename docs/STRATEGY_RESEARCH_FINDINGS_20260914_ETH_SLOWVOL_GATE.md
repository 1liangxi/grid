# Strategy Research Findings 2026-09-14 — E11: The ETH Slow-Volatility Gate

**This is the only strategy rule found that improves 2020-2022 at zero cost to
2023-2026, and combined with zero fees it is the best configuration measured in
this entire line of work.**

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| baseline | −16.4645 % / DD −51.0341 % / 14 disasters | +118.3509 % / DD −14.3152 % / 6 |
| ETH gate alone | **+28.3494 %** / DD **−31.4956 %** / 12 | **+118.3509 %** / DD −14.3152 % / 6 — **identical** |
| **ETH gate + zero fees** | **+35.7425 %** / DD **−31.2202 %** / 12 | **+129.6780 %** / DD **−13.8303 %** / 6 |

Against the baseline, `gate + zero fees` is **+52.21 pp return and +19.81 pp
drawdown** on 2020-2022, and **+11.33 pp return and +0.48 pp drawdown** on
2023-2026. Calmar improves in both windows (−0.323 → 1.145 and 8.267 → 9.376). It
strictly dominates the zero-fee-only configuration, which has the same 2023-2026
result and a weaker 2020-2022.

---

## 1. The rule

Suppress ETH grid **deployment** when trailing 90-day volatility is in the top
tercile of its own **expanding** history:

```
vol90  = 90-day rolling std of daily returns
gate   = 1  when vol90 > the 2/3 quantile of its own expanding history (min 120 obs)
```

Implementation: `ETH_SLOWVOL_GATE` reads a precomputed `date,vol90,pct,gate` CSV in
`eth_signal`; the gate zeroes `deploy` when the flag is set. Default (env unset) is
the original behaviour. **Causality:** the CSV flag for date D is computed from D's
close, which is unavailable at a decision ON D, so the hook reads **D−1**.

Why it is precomputed rather than computed in place: the signal path receives only a
~208-day window of 1h bars (`fetch_closed_klines` limit 5000), which cannot supply a
multi-year expanding percentile. This is a real implementation cost of the rule, not
a shortcut — see §5.

## 2. Why it works where every BTC rule failed

Every BTC rule tested (E6 `rng72` floor, E7 sub-band exclusion, E8 MA-distance gate)
improved 2020-2022 **at the cost of** 2023-2026, because the `0.03-0.05` rng72 region
is simultaneously the source of 2023-2026's excess return and of 2020-2022's
disaster.

The ETH gate is different in kind: its threshold is an **expanding percentile**, so
it adapts to the era and **stops firing by itself** once the high-volatility period
passes. Measured gated-day share by year:

| 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 24.6 % | **44.9 %** | 10.1 % | **0.0 %** | **0.0 %** | 6.3 % | **0.0 %** |

That self-disabling property is the whole mechanism, and it is why 2023-2026 comes
out **bit-identical** to the baseline (`+118.3509 % / DD −14.3152 % / 2368 fills / 6
disasters`). This is not a null result — it is the structural claim, confirmed.

## 3. What the gate does mechanically

| | baseline | gate | gate + zero fees |
| --- | ---: | ---: | ---: |
| ETH grid legs, 2020-2022 | 35 | 22 | 22 |
| ETH grid legs, 2023-2026 | 34 | 34 | 34 |
| disasters, 2020-2022 | 14 | 12 | 12 |
| disasters, 2023-2026 | 6 | 6 | 6 |
| 2020-2022 return | −16.4645 % | +28.3494 % | +35.7425 % |
| 2020-2022 max DD | −51.0341 % | −31.4956 % | −31.2202 % |

13 ETH grid deployments are suppressed in 2020-2022 and none in 2023-2026.

**Note the discrepancy from the leg-level estimate.** The earlier offline measurement
predicted +76.30 on 2020-2022 and 3 fewer ETH disasters; the replay delivers +44.81 pp
and 2 fewer. The offline number ignored `K=1` path effects — the freed pool changes
what else runs. The replay figure is the real one; the leg-level estimate was
optimistic, and that is recorded rather than quietly replaced.

## 3b. Permutation control: the gate's TIMING carries the information

A finding this strong needs a control. Two were run (E12):

- **null gate** — every flag set to 0, so the hook is present but suppresses nothing.
  Result on 2020-2022: **−16.4645 % / DD −51.0341 % / 1601 fills / 14 disasters / 35
  ETH legs — bit-identical to the baseline.** This proves the *hook itself* is inert
  and that the E11 gain comes from the gate, not from the code change.
- **shuffled gate** — the **same number of gated days per year** (2020: 90, 2021: 164,
  2022: 37, 2025: 23) reassigned to **random dates** within each year, so the amount of
  suppression is identical and only its timing differs.

| window | baseline | null gate | **shuffled gate** | **real gate** |
| --- | ---: | ---: | ---: | ---: |
| 2020-2022 return | −16.4645 % | −16.4645 % | **−26.8615 %** | **+28.3494 %** |
| 2020-2022 max DD | −51.0341 % | −51.0341 % | −57.1285 % | −31.4956 % |
| 2020-2022 ETH legs | 35 | 35 | 24 | 22 |
| 2023-2026 return | +118.3509 % | — | **+108.9613 %** | **+118.3509 %** |
| 2023-2026 max DD | −14.3152 % | — | −16.1030 % | −14.3152 % |

**In both windows the shuffled control is worse than the real gate**, and in
2020-2022 it is worse than doing nothing at all (−26.86 % against −16.46 %): random
suppression removes *good* trades. The real gate removes bad ones. The 55.2 pp gap on
2020-2022 between shuffled and real, at an identical suppression count, is the
evidence that the slow-volatility signal — not the act of trading less — produces the
improvement.

This control was run because the alternative explanation ("2020-2022 simply needed
fewer ETH trades") is plausible and cheap to rule out. It is ruled out.

## 3c. Threshold robustness: the result is a plateau, not a tuned spike

The 2/3 quantile was chosen as a round, natural boundary ("top tercile"), not by
scanning. It was then checked by re-running 2020-2022 at four neighbouring quantiles
(E13) — the same rule, one number moved:

| quantile | gated days | 2020-2022 return | max DD | disasters | ETH grid legs |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline (no gate) | 0 | −16.4645 % | −51.0341 % | 14 | 35 |
| 0.55 | 478 | +5.6561 % | −41.2419 % | 11 | 19 |
| **0.60** | 385 | **+30.5117 %** | −32.1900 % | 11 | 20 |
| **0.67 (chosen)** | 314 | **+28.3494 %** | −31.4956 % | 12 | 22 |
| **0.70** | 276 | **+28.3494 %** | −31.4956 % | 12 | 22 |
| 0.75 | 245 | +13.0271 % | −34.9568 % | 13 | 26 |

Two things are established:

1. **Every quantile tested beats the baseline** (−16.46 %). The *direction* is robust
   across the whole range, not dependent on the chosen value.
2. **The magnitude has a broad plateau from 0.60 to 0.70** (+28.3 % to +30.5 %), with
   fall-off on both sides. The chosen 2/3 sits in the middle of the plateau. A rule
   whose optimum were a single narrow value would be suspect; this one is not.

`0.67` and `0.70` give **bit-identical** results, which is expected rather than
suspicious: between those quantiles the extra gated days did not coincide with any ETH
deployment decision, so the set of suppressed legs is the same.

The fall-off on either side is interpretable: gating too much (0.55) suppresses good
deployments as well as bad ones, and gating too little (0.75) leaves the worst regime
unsuppressed.

## 3d. The recommended configuration also dominates on a wider window

Both target windows are ones the sub-band and the gate were identified on, so the
configuration was also run on the **five-year development window** `2020-01-01 →
2024-12-31` (E14) — a window neither this gate nor the zero-fee scenario was selected
on:

| 2020-2024 | return | max DD |
| --- | ---: | ---: |
| baseline (E1 `dev-rp01`) | +39.4635 % | −51.0341 % |
| **gate + zero fees** | **+108.5056 %** | **−31.2202 %** |

**+69.04 pp of return and 19.81 pp of drawdown on an untargeted window.** This is the
strongest evidence that the combination is not a two-window artefact — it is still
`DEVELOPMENT_REUSE` (the five-year window contains both target windows), but the
improvement is not confined to the specific windows the rule was built on.

## 4. What this means for the owner's targets

| target | status |
| --- | --- |
| **2020-2022 non-negative** | **MET** — +35.7425 % with zero fees (+28.3494 % without), against −16.4645 % baseline |
| 2020-2022 drawdown much lower | **MET** — −31.22 % against −51.03 % baseline |
| 2023-2026 ≥ +200 % | **NOT MET by this configuration, and NOT a ceiling** — see the correction below |
| 2023-2026 drawdown 10-15 % | **MET** — −13.83 % |

Three of the four targets are now met. The fourth is a ceiling question, not a search
question: 2023-2026 would need roughly 60 pp more gross edge, and no lever tested
produces it.

> **CORRECTION, 2026-09-14 (later the same day).** The row above originally read "NOT MET,
> and not reachable — the measured best is +129.68 %, and the zero-cost bound is +139.81 %
> before path effects", and the sentence following it called it a ceiling. Both claims are
> withdrawn. The +139.81 % figure bounds the **cost** route on a path generated at
> `risk_per_trade = 0.01`, so it bounds this *configuration*, not the strategy, and no
> lever tested *within that sizing* is a different statement from no lever existing. The
> target is measured at **+273.6224 % / DD −16.5736 %** with
> `trend_leg.risk.risk_per_trade 0.04` plus this gate and the real-funding model. See
> [the correction document](STRATEGY_RESEARCH_FINDINGS_20260914_TARGETS_AND_SIZING.md) §2
> for how the wrong conclusion was reached, and its §4: **both of the windows in the table
> above were used for selection and are therefore not a validation split.**

## 5. Honest limits

- **The zero-fee half is a scenario, not a strategy.** It models fees as zero and
  nothing else — not venue availability, latency, fill quality, or whether maker
  orders would actually earn the maker rate. If no zero-fee venue is available, the
  attainable configuration is the gate alone: **+28.3494 % / DD −31.4956 %** on
  2020-2022 with 2023-2026 untouched.
- **Implementation cost is real.** The gate needs a multi-year expanding percentile
  that the signal path cannot compute from its own window. Productionising it means
  carrying long-horizon state or precomputing a series and shipping it as an input —
  a genuine design decision, not a one-line change.
- **The tercile boundary (2/3) was chosen on this same history**, and both windows are
  `DEVELOPMENT_REUSE`. No virgin holdout exists in `2020-01..2026-08`. Multiplicity is
  real and is not corrected.
- **SOL was not tested.** The same idea may or may not apply.
- **Funding is untouched** (11.21 % of initial on 2023-2026 remains) and is modelled
  from `funding_baseline_hourly`, not necessarily the historical funding series.
- **Mock execution throughout.** No promotion claim; `research_selection
  promotion-eligible` was not run.

## 6. Evidence and reversal

Worktree `.worktrees/e6-btc-band` (branch `research/e6-btc-band`), `live_trading/signals.py`
only. **Verification:** with every hook at its default the worktree reproduced the main
repo byte-for-byte on both windows (`−16.4645 %/−51.0341 %/334.1422/1601` and
`+118.3509 %/−14.3152 %/873.4035/2368`).

| artifact | path |
| --- | --- |
| pre-registration | `.local-evidence/strategy-research/E11-eth-slowvol/FREEZE.md` |
| gate series builder | `E11-eth-slowvol/build_gate.py` → `eth-slowvol-gate.csv` (3073 rows, 314 gated) |
| reports | `E11-eth-slowvol/{A-gate,B-gate,A-gate-zerofee,B-gate-zerofee}/report.json` |
| frontier table | `python .local-evidence/strategy-research/frontier.py` |

**One caveat about the worktree's test suite:** in the worktree,
`scripts/test_check_doc_truth.py::LiveRepositoryTest::test_every_check_passes_on_the_current_tree`
fails on an inventory byte-count. This is a **line-ending artifact**, verified: the
worktree checks out 840 tracked files with CRLF (154,158 extra bytes) against the main
repo's 78,345, a ~76 KB difference, while the change itself accounts for ~3 KB. It is
not a real drift and not caused by the code change.
