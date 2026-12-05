# Strategy Research Findings 2026-09-14 — Regime, Frontier, and What Actually Moves the Numbers

**Headline:** after eight real-replay configurations, exactly **one** dominates the
current strategy on both axes in both windows: **removing trading fees**. Every
*strategy* rule tested — restricting the BTC `rng72` band, excluding its loss
sub-band, and gating on distance from the moving average — **trades 2020-2022
against 2023-2026**. The disaster count falls under all of them, but the return
always moves the other way.

The owner's objective is "return as high as possible, drawdown as low as possible,
trend strategy in trends and range strategy in ranges". This page records what was
tested, what worked, what did not, and why — with every number from a real replay.

---

## 1. The frontier (all figures are real replays, 400 USD base)

### 2020-2022 — baseline −16.4645 % / DD −51.0341 % / 14 disasters

| configuration | return % | max DD % | Calmar | disasters | fills |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | −16.4645 | −51.0341 | −0.323 | 14 | 1601 |
| `rng72_min=0.04` (E6) | −16.5989 | −51.7055 | −0.321 | 13 | 1411 |
| **`rng72_min=0.05` (E6)** | **+65.0825** | −31.0191 | 2.098 | 6 | 1204 |
| exclude `0.04-0.05` (E7) | +30.0892 | −35.4862 | 0.848 | 7 | 1312 |
| `dist_ma50<=0.05` (E8) | +9.1601 | −35.2920 | 0.260 | 7 | 1317 |
| `dist_ma50<=0.08` (E8) | +2.9747 | −35.9586 | 0.083 | 9 | 1332 |
| zero fees (E9) | −10.2123 | −49.5580 | −0.206 | 14 | 1601 |
| **`rng72_min=0.05` + zero fees (E10)** | **+70.9622** | **−29.9465** | **2.370** | 6 | 1204 |

### 2023-2026 — baseline +118.3509 % / DD −14.3152 % / 6 disasters

| configuration | return % | max DD % | Calmar | disasters | fills |
| --- | ---: | ---: | ---: | ---: | ---: |
| baseline | +118.3509 | −14.3152 | 8.267 | 6 | 2368 |
| `rng72_min=0.04` (E6) | +102.0880 | −13.5667 | 7.525 | 5 | 1808 |
| `rng72_min=0.05` (E6) | +64.6168 | −17.8866 | 3.613 | 5 | 1410 |
| exclude `0.04-0.05` (E7) | +87.4676 | −17.5859 | 4.974 | 6 | 1866 |
| `dist_ma50<=0.05` (E8) | +71.9176 | −14.7214 | 4.885 | 6 | 1870 |
| `dist_ma50<=0.08` (E8) | +92.0611 | −14.0796 | 6.539 | 6 | 2031 |
| **zero fees (E9)** | **+129.6780** | **−13.8303** | **9.376** | 6 | 2368 |
| `rng72_min=0.05` + zero fees (E10) | +71.7839 | −16.1680 | 4.440 | 5 | 1410 |

### Dominance against the baseline

| configuration | 2020-2022 Δreturn / ΔDD | 2023-2026 Δreturn / ΔDD | verdict |
| --- | --- | --- | --- |
| `rng72_min=0.04` | −0.13 / −0.67 | −16.26 / +0.75 | partial |
| `rng72_min=0.05` | **+81.55 / +20.02** | −53.73 / −3.57 | partial |
| exclude `0.04-0.05` | +46.55 / +15.55 | −30.88 / −3.27 | partial |
| `dist_ma50<=0.05` | +25.62 / +15.74 | −46.43 / −0.41 | partial |
| `dist_ma50<=0.08` | +19.44 / +15.08 | −26.29 / +0.24 | partial |
| **zero fees** | **+6.25 / +1.48** | **+11.33 / +0.48** | **DOMINATES** |
| `rng72_min=0.05` + zero fees | +87.43 / +21.09 | −46.57 / −1.85 | partial |

**Read this as a frontier, not a winner.** The owner chooses a point:

- **highest 2023-2026**: zero fees, **+129.68 %** at DD **−13.83 %** — and it also
  improves 2020-2022, the only configuration that improves both.
- **highest 2020-2022**: `rng72_min=0.05` + zero fees, **+70.96 %** at DD **−29.95 %**
  — against a baseline of −16.46 % at −51.03 %. Costs 46.57 pp of 2023-2026.
- **most consistent**: `rng72_min=0.05` alone gives +65.08 % and +64.62 % — the two
  windows become almost identical, eliminating the regime divergence entirely.

## 2. Why every strategy rule trades one window for the other

Per-bucket leg P&L, joined to the **actual `rng72`** each entry signal produced:

| rng72 bucket | legs | total | 2020-2022 | 2023-2026 |
| --- | ---: | ---: | ---: | ---: |
| `0.03-0.04` | 25 | +75.75 | −15.50 | +91.25 |
| `0.04-0.05` | 31 | **−153.56** | **−215.84** | +62.28 |
| `0.05-0.06` | 29 | +180.10 | +80.66 | +99.45 |

**The `0.03-0.05` region is simultaneously the source of 2023-2026's excess return
and of 2020-2022's disaster.** Every bucket is profitable in 2023-2026; in 2020-2022
only `0.05-0.06` is. A floor at `0.05` keeps the one sub-band that works in both
eras — which is why it equalises the windows, and why it cannot preserve the
2023-2026 total.

Under `K=1` the mechanism is visible in the attribution: with `rng72_min=0.05`,
2020-2022's BTC grid goes from **31 legs / −150.7** to **13 legs / +115.6**, and the
freed pool lets BTC trend run from +61.6 to +100.3.

## 3. Conditioning on the regime was tested and cannot work

If anything could tell "`0.04-0.05` in 2020-2022" (catastrophic) from "`0.04-0.05`
in 2023-2026" (profitable), the trade-off would dissolve. Five candidate regime
indicators were tested; **all five fail, each for a stated reason**:

| indicator | result | why |
| --- | --- | --- |
| **the trend detector itself** | inert | at **all 33** pre-2023 BTC grid deployments the D20/D5 signal read `hold` — a breakout detector fires at the *start* of a move then goes quiet, so a grid deployed part-way into a trend sees no signal |
| slow-vol expanding percentile | BTC: every tercile lost in 2020-2022 while the same low tercile made +157.94 later | the era shift is real in the mean but does not discriminate individual deployments |
| vol-expansion ratio (parameter-free) | AUC 0.473 BTC / 0.571 ETH, **wrong sign** | would remove +196.81 of profitable BTC legs |
| absolute trailing-90d volatility | BTC AUC **0.489** despite era means 0.691 vs 0.468 | within-era dispersion swamps the between-era difference |
| `pw_er`, the rule's own second clause | in-band AUC **0.5664**, **0.5281** after removing the window mean | the two eras have near-identical distributions: 0.2104 vs 0.1821 mean, p25/p75 0.080/0.318 vs 0.099/0.312 |

**"Trend strategy in trends, range strategy in ranges" is therefore not
implementable by switching on any of these.** That is recorded as `REFUTED`, not
left open.

## 4. What does work: avoiding disasters rather than classifying regimes

A different question produced the one signal that holds in **both** windows: not
*"is this a range?"* but *"is this entry about to become a disaster?"* Comparing the
12 BTC grid disaster legs with the 74 normal legs at decision time:

| feature | AUC all | AUC 2020-2022 | AUC 2023-2026 | window-adjusted |
| --- | ---: | ---: | ---: | ---: |
| **`dist_ma50`** | 0.7275 | 0.7121 | **0.8526** | **0.7309** |
| **`dist_ma200`** | 0.6723 | 0.6768 | **0.9744** | **0.7387** |
| `kurt20` (inverted) | 0.6622 | 0.7273 | 0.6282 | 0.6881 |
| `ret5` | 0.6712 | 0.6919 | 0.5962 | 0.6599 |
| `pw_er` | 0.5180 | 0.6212 | 0.2692 | 0.5146 **FLIPS** |
| `er10` | 0.5259 | 0.6970 | 0.1474 | 0.5270 **FLIPS** |

**Mechanism:** disasters are entered with price materially further above its moving
averages — 2020-2022 `dist_ma50` **+8.9 %** (disaster) vs **+1.0 %** (normal);
2023-2026 **+12.1 %** vs **+3.1 %**. A range strategy entering where price is
already extended is entering where the range is most likely to resolve away from
the band. The live rule has **no such condition**.

**Why this is not a re-run of the refuted detector rows:** those refuted filters
aimed at *range detection*; this aims at *disaster avoidance*, and it is the first
variable measured to separate in both windows. The efficiency-ratio family the
earlier work relied on (`pw_er`, `er10`) **flips sign**, which is a concrete reason
those attempts failed — a finding that explains the earlier refutations rather than
contradicting them.

E8 confirmed the gate cuts disasters (A: 14→7, B: 6→6 at `0.05`; B: 6→6 at `0.08`)
but it costs return. The disaster count is the one thing every rule improves.

## 5. Correction: the zero-cost ceiling was optimistic

The earlier arithmetic bound added fees and funding back to the baseline report and
concluded the zero-cost ceiling was −5.94 % (2020-2022) and +139.81 % (2023-2026).
**The measured zero-fee replay gives −10.21 % and +129.68 %.** Removing fees changes
the compounding path, so "add the costs back" is only a first-order bound; the real
figures are ~4-10 pp worse. Recorded because the earlier bound is quoted elsewhere.

**Even so, the conclusion is unchanged and now measured: free trading does not make
2020-2022 positive, and does not reach +200 % on 2023-2026.**

## 6. Honest limits

- **Every window is `DEVELOPMENT_REUSE`.** No virgin holdout exists in
  `2020-01..2026-08`. The sub-band, the exclusion band and the MA thresholds were
  all chosen on this same history over multiple cells, so multiplicity is real.
  `0.05-0.06` rests on 29 legs; `dist_ma50` on 12 disasters.
- **A strategy-level out-of-sample test before 2020 is impossible** as a data fact:
  perp 1m and funding both start 2020-01-01 and DVOL starts 2021-06-01. Only spot
  daily reaches 2017-08-17, which supports discriminator tests (done: E5) but not a
  replay.
- **The zero-fee result is a scenario, not a strategy.** It models fees as zero and
  nothing else — not venue availability, latency, fill quality, or whether maker
  orders would actually earn the maker rate. It is the price of that option, and the
  owner must decide whether a zero-fee venue is actually available.
- **Funding is untouched** (11.21 % of initial on 2023-2026 remains) and is modelled
  from `funding_baseline_hourly`, not necessarily the historical funding series.
- **Mock execution throughout.** No promotion claim; `research_selection
  promotion-eligible` was not run.
- **The regime indicator survey is a negative result** and should stop the next
  attempt at a one-line regime switch rather than invite a sixth variation.

## 7. Recommendation

1. **If a zero-fee venue is genuinely available**, adopt it: it is the only measured
   change that improves both windows on both axes, and it needs no strategy
   change. Verify the venue assumption first — the whole result rests on it.
2. **If the owner's priority is the 2020-2022 window**, take `rng72_min=0.05`
   (+65.08 % vs −16.46 %, DD −31.02 % vs −51.03 %), optionally with zero fees
   (+70.96 % / −29.95 %), and accept roughly −54 pp on 2023-2026.
3. **The `+200 %` target on 2023-2026 is not reachable** by any lever tested: the
   measured best is +129.68 %, and the zero-cost bound is +139.81 % even before path
   effects. It needs new information, not another parameter.
4. **Do not re-test** the `rng72` floor, the sub-band exclusion, the MA gate, the
   five regime indicators, or the cost bound. All are measured and recorded.

## 8. Evidence and reversal

Worktree `.worktrees/e6-btc-band` (branch `research/e6-btc-band`) modifies only
`live_trading/signals.py`, adding three env-gated hooks at the BTC admission rule
whose defaults are exactly the original constants. **Verified:** with defaults, both
windows reproduced the main repo byte-for-byte (−16.4645 %/−51.0341 %/334.1422/1601
and +118.3509 %/−14.3152 %/873.4035/2368).

| experiment | pre-registration | reports |
| --- | --- | --- |
| E6 rng72 floor | `E6-btc-band/FREEZE.md` | `E6-btc-band/{verify-A,verify-B,A-rng04,B-rng04,A-rng05,B-rng05}/` |
| E7 exclusion band | `E7-hole-band/FREEZE.md` | `E7-hole-band/{A-2020-2022,B-2023-2026}/` |
| E8 MA distance gate | `E8-ma-gate/FREEZE.md` | `E8-ma-gate/{A-ma05,B-ma05,A-ma08,B-ma08}/` |
| E9 zero fees | `E9-zero-fee/FREEZE.md` | `E9-zero-fee/{A-2020-2022,B-2023-2026}/` |
| E10 combination | (follows from E6+E9) | `E10-combo/{A-2020-2022,B-2023-2026}/` |

All under `.local-evidence/strategy-research/`. Frontier table:
`python .local-evidence/strategy-research/frontier.py`.
