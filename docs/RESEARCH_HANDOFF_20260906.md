# Strategy Research Handoff — 2026-09-06

This is the authoritative current research and production-state handoff. It
supersedes the current-status interpretation of `RESEARCH_HANDOFF_20260903.md`;
the older document remains historical evidence and is not deleted.

## Current decision

- Production baseline is unchanged.
- New alpha research is paused.
- The current next action is to maintain the baseline and accumulate
  prospective regime evidence.
- No active strategy experiment is queued.
- PR #28 remains open and must not be merged without explicit approval.

Evidence labels in this document follow the research protocol. The inspected
2023-01-01 through 2026-08-16 history is `DEVELOPMENT_REUSE`, not untouched OOS.

## Current production baseline

- BTC Grid: B0.
- ETH Grid: causal C9.
- BTC Trend: bilateral D20/D5.
- ETH Trend: bilateral D20/D5.
- SOL Trend: bilateral D20/D5.
- SOL Grid: excluded.
- Allocator: `K=1`, Grid over Trend, Grid preempts Trend.

No production strategy, allocator, execution, capital, leverage, or parameter
change has been authorized.

## Integrated development baseline — identity record

`AUDITABILITY_STATUS = IDENTITY_ONLY_NOT_AUDITABLE`

The repository retains the following `DEVELOPMENT_REUSE` metrics and SHA-256
identities from the 2026-09-06 handoff, but the authoritative report and manifest
location are not recorded in the repository evidence index. Therefore these
figures are **not independently parseable, byte-verifiable, or reproducible from
the repository record**. They must not be presented as an auditable authoritative
performance artifact until the exact report/manifest location is recovered and
verified. This limitation does not change the handoff's authority over production
enablement/current research status.

The recorded integrated development window is `2023-01-01 ->
2026-08-16`, with initial capital `400.0`:

| Metric | Value |
|---|---:|
| Final capital | `850.0670` |
| Cumulative return | `+112.5167%` |
| Annualized return | `+23.1362%` |
| Maximum drawdown | `-10.5228%` |
| Grid entries | `89` |
| Trend entries | `46` |
| Preemptions | `31` |
| Fees | `33.2888` |
| Funding | `40.0230` |

Authoritative report SHA-256:

`f91a26867ff53724af5a2f50cf44c84c3c5ed18234398a90c0d0c38a307f01bb`

Execution identity SHA-256:

`f3ed212b9c020d15cd39ad773102418ce7ecc375824e7db1ecabf80d30b9d129`

## Production-parity paper-live result — recorded identity claim

This section inherits `IDENTITY_ONLY_NOT_AUDITABLE` from the integrated baseline
above because the underlying report/manifest location is unresolved in the
repository record. The historical handoff recorded that the corrected Phase B
paper-live run reproduced the same financial and event result:

- final capital: `850.0670`;
- return: `+112.5167%`;
- maximum drawdown: `-10.5228%`;
- Grid entries: `89`;
- Trend entries: `46`;
- preemptions: `31`;
- fees: `33.2888`;
- funding: `40.0230`.

`LIVE_SIMULATION_FIDELITY = MEDIUM`. The run reused chronological strategy,
allocator, state, canonical fill, fee, and funding semantics. It does not claim
perfect historical exchange realism: order-book depth, queue position, partial
fills, latency, outages, exchange-side rejects, ADL, historical margin tiers,
and real liquidation behavior were not available or modeled.

## Authoritative data provenance

The resolved per-symbol source identity is:

- BTC: `data/market.db`, read only;
- ETH: canonical recovered `ETHUSDT.pkl` semantic data plus `data/market.db`
  for the resolved execution/indicator/funding surfaces;
- SOL: `data/market.db`, read only.

Canonical ETH cache:

`<LOCAL_WORKSPACE>\<LOCAL_PROJECT>-experiment-runs\integrated-portfolio-risk-attribution-v1\dataset-cache\ETHUSDT.pkl`

SHA-256:

`63a51a638cc16bb1dcd124cad1c3fa58f9d1fee8a4f79c1ae4b6cd8900288644`

The prior `709.8968` replay was caused by an incorrect invocation that omitted
the canonical ETH dataset-cache binding and allowed ETH reconstruction from
`market.db`. It is not an alternate valid baseline. Correct source binding
restored exact `850.0670` report parity.

## Historical performance structure

These are inspected development results, not new validation:

| Year | Return | Grid contribution | Trend contribution | Entries |
|---|---:|---:|---:|---:|
| 2023 | `+14.5136%` | `+26.30` | `+30.60` | `38` |
| 2024 | `+49.9140%` | `+176.54` | `+53.25` | `37` |
| 2025 | `+17.2540%` | `+83.82` | `+26.78` | `39` |
| 2026 partial | `+5.5752%` | `+16.75` | `+36.03` | `21` |

The approximate native contribution per entry was `1.50`, `6.21`, `2.84`, and
`2.51` respectively. 2024 was not driven by more entries. Its Grid share of
all-sample Grid contribution was `58.19%`, while its top five months supplied
`87.67%` of 2024 contribution. It is therefore classified
`OUTLIER_CONCENTRATED`, not as evidence of a stable exploitable regime rule.

## Market-regime attribution

Task: `CURRENT_BASELINE_MARKET_REGIME_ATTRIBUTION_V1`.

Research label: `DEVELOPMENT_REUSE_MARKET_REGIME_ATTRIBUTION`.

Frozen attribution protocol SHA-256:

`e4ac8180a514d30734f03bb9ef519a349ca236e176d851b9feea15e8801f05bc`

Monthly Spearman associations were:

| Association | Spearman |
|---|---:|
| Grid vs volatility | `+0.294` |
| Grid vs range | `+0.305` |
| Grid vs directional efficiency | `-0.052` |
| Grid vs choppiness | `-0.043` |
| Trend vs volatility | `+0.127` |
| Trend vs range | `+0.091` |
| Trend vs directional efficiency | `+0.565` |
| Trend vs choppiness | `+0.002` |

Grid/Trend monthly contribution correlation was `-0.139` Pearson and `-0.134`
Spearman, indicating descriptive complementarity but not a production rule.

Conclusion:

`REGIME_DEPENDENCE_EVIDENCE = MODERATE`

`REGIME_AWARE_OPTIMIZATION_HYPOTHESIS_WARRANTED = NO`

No regime gate, threshold, strategy weighting, allocator change, or parameter
change was authorized.

## Prospective regime protocol

Task: `CURRENT_BASELINE_PROSPECTIVE_REGIME_EVIDENCE_PROTOCOL_V1`.

The protocol was frozen at `2026-09-06T01:46:36Z` with SHA-256:

`3192904251f538c8d51fac56b4f19f8e925486f3aae7715ddce896bd188ecdd8`

It freezes exactly two descriptive hypotheses:

1. `H1_TREND_DIRECTIONAL_EFFICIENCY_HYPOTHESIS` — higher causal directional
   efficiency is associated with stronger unchanged-production Trend
   contribution.
2. `H2_GRID_ACTIVITY_HYPOTHESIS` — higher causal realized volatility/range may
   be associated with stronger unchanged-production Grid contribution.

The primary unit is `CALENDAR_MONTH`. The minimum prospective sample is 12
complete months; 24 is preferred. Regime gating, regime sizing, Grid
eligibility changes, Trend eligibility changes, and allocator changes are all
disabled.

Because the protocol froze during September 2026, September is not a complete
prospective month. The first fully prospective month is `2026-10`; the earliest
12-complete-month reconsideration point is after `2027-09` completes.

Historical backfill is prohibited. No regime optimization has been approved.

## New-alpha research status

`NEW_ALPHA_RESEARCH_STATUS = PAUSED`

Latest reassessment: `STRATEGY_RESEARCH_UNIVERSE_REASSESSMENT_V2`.

The frozen quality gate was `37 / 45`. No candidate passed:

| Candidate | Score |
|---|---:|
| BTC_MINER_PROTOCOL_REVENUE_PRESSURE | `36` |
| OFFICIAL_STABLECOIN_ISSUANCE_REDEMPTION_PRESSURE | `34` |
| UNISWAP_V3_LIQUIDITY_COMPENSATION_INVENTORY_PRESSURE | `33` |

Therefore:

- `MARGINAL_VALUE_OF_FURTHER_ALPHA_SEARCH = LOW`;
- `RESEARCH_CONTINUATION_WARRANTED = NO`;
- preferred action: `PAUSE_NEW_ALPHA_RESEARCH_AND_ACCUMULATE_PROSPECTIVE_EVIDENCE`.

Do not lower the gate because the miner family scored `36/45`.

## Closed and abandoned research lines

The following lines are closed for automatic rescue or descendant tuning from
the same inspected history:

- BTC B0 lock/inventory descendants;
- BTC Grid D20/D5 conflict gate;
- BTC Trend Donchian retuning and TSMOM;
- SOL long-only Trend;
- allocator K=2, no-preemption, post-hoc exceptions, and portfolio risk-budget
  tuning;
- ETH/BTC price-ratio mean reversion;
- BTC/ETH funding-spread carry, funding crowding, buildup/reversal, and
  funding-price divergence descendants;
- BTC/ETH/SOL cross-sectional momentum;
- ETH exchange-supply pressure relative value;
- SOL taker-imbalance continuation;
- BTC-to-SOL lead-lag continuation;
- SOL high-volume residual reversal, wick rejection, and realized-skewness
  reversal;
- SOL Binance pre-2023 OI (`DATA FAIL`, not economically evaluated);
- BTC spot/perp basis convergence;
- BTC dated-futures/perpetual expiry convergence;
- Deribit BTC public-liquidation reversal;
- Binance/Bybit BTC cross-venue dislocation convergence;
- Deribit BTC options VRP (`ABANDONED / FIRST-PARTY DATA INFEASIBLE`);
- CFTC CME BTC Asset Manager positioning;
- ETH EIP-1559 net supply pressure;
- Aave V2 WETH underlying liquidation continuation pressure.

### Important closed-family notes

**Deribit BTC options VRP:** direct option IV was feasible, but strict first-party
historical index sampling for realized variance was infeasible: `0/24` months
had a complete <=60-second index grid. Do not rescue with longer freshness,
1h/daily RV, perpetual price, third-party index data, or another tenor/schedule.

**CFTC CME BTC Asset Manager positioning:** 101 events, 50 long / 51 short,
median signed price return `-1.0296%`, total net `-1.5503`, with both 2021 and
2022 negative. The line is closed.

**ETH EIP-1559:** full causal net-supply construction failed because post-Merge
validator issuance required unavailable consensus-layer accounting. Burn-only is
demand-confounded. No research is warranted under the current scope.

**Aave V2 WETH liquidation pressure:** 115 final signals, median signed price
return `-0.4839%`, total net `-0.6327`, with both 2021 and 2022 negative;
support failed. The line is closed.

## Portfolio-gap status

The resolved conclusion remains:

`NO_CLEAR_ACTIONABLE_STRUCTURAL_GAP_IN_CURRENT_BASELINE`

The inspected portfolio was active/exposed approximately `64.24%` of the time
and flat approximately `35.76%`; approximately `84.98%` of flat time was true
no-signal time. Only six episodes were true coverage gaps, and they failed the
materiality/repeatability test. Coverage-alpha research is not currently
warranted.

## Current next action

`MAINTAIN_CURRENT_BASELINE_AND_ACCUMULATE_PROSPECTIVE_EVIDENCE`

Do not start another research task, backfill the prospective protocol, merge PR
#28, or alter production without a new explicit bounded decision.
