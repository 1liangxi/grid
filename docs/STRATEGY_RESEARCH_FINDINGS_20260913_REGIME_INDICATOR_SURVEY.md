# Strategy Research Findings 2026-09-13 — Regime-Indicator Survey for "Trend → Trend, Range → Grid"

**Verdict: the obvious way to implement the owner's requirement is mechanically
inert, and three further regime indicators were tested and failed for identifiable
reasons.** The only causal signals that survive are per-coin: a *fast* volatility
sub-band for BTC, and a *slow expanding percentile* for ETH, and the latter is not
cheaply implementable.

The owner's stated objective is: **run the trend strategy in trends and the range
(grid) strategy in ranges**, with drawdown as low as possible and return as high as
possible. This page records what was tried as the regime switch, and why each
candidate worked or did not — so the same four dead ends are not re-walked.

---

## 1. The obvious implementation is inert — and the reason matters

The natural design is: *if the trend signal is active, do not run the grid.* The
ledger already records that this fails
(`btc-grid-d20d5-conflict-gate-never-triggers`, REFUTED), and the **reason** is what
matters rather than the verdict:

> At **all 33** pre-2023 BTC grid deployment timestamps, the authoritative D20/D5
> trend signal read **`hold`**. The gate skipped **zero** episodes.

The mechanism: a Donchian-breakout detector fires at the *start* of a directional
move and then goes quiet. A grid deployed part-way into a trend sees `hold`, not
`long`/`short`. So the trend detector cannot serve as the regime indicator — it is
blind to exactly the episodes the grid needs to avoid.

## 2. Three further regime indicators, all tested, all failed for a stated reason

All are computed at each grid leg's own decision instant, using only past data.

| indicator | BTC | ETH | why it fails |
| --- | --- | --- | --- |
| **slow-vol, expanding percentile** (90d vol vs its own history) | every tercile **lost** in 2020-2022: low −71.07, mid −56.07, high −23.55; the same *low* tercile made **+157.94** in 2023-2026 | **works**: top tercile = loss pool (−76.30, 3 of 5 disasters); suppressing it takes 2020-2022 from +0.60 to **+76.90** with 2023-2026 unchanged | for BTC the era shift is real *in the mean* but does not discriminate individual deployments — the two windows differ for reasons this measure does not capture |
| **vol-expansion ratio** (`r30_180 > 1`, parameter-free) | AUC **0.473** vs "leg lost money" | AUC **0.571** | no information, and the naive gate has the **wrong sign**: it would remove +196.81 (BTC) and +139.62 (ETH) of *profitable* legs |
| **absolute trailing-90d volatility** | AUC **0.489** | AUC **0.616**, `daily_rng90` **0.643**, `absret90` **0.641** | for BTC the era means are far apart (vol90 0.691 vs 0.468) yet within-era dispersion swamps the between-era difference, so an absolute threshold buys +6.55 at best while dropping 23 of 86 legs; for ETH the AUC is real but every threshold tested *loses* money (thr 0.70: high +42.67 / low +69.83 against +112.50 actual) |

## 3. What does survive

| coin | usable causal signal | status |
| --- | --- | --- |
| BTC | the entry's **own `rng72` sub-band**: `0.04-0.05` holds 8 of 12 disasters and −153.56 USD; `0.05-0.06` is the only sub-band positive in **both** windows (+80.66 / +99.45) | E6, frozen and running — **code change**, because the config key is inert |
| ETH | slow vol as an **expanding percentile**, top tercile suppressed | measured first-order (+76.90 on 2020-2022, zero cost later, disasters 5 → 2) but **not cheaply implementable**: it needs `vol90` against a multi-year expanding history while the signal path only receives a ~208-day window (`fetch_closed_klines` limit 5000) |

Note the asymmetry: **BTC's usable signal is fast** (a 72-hour measure) and **ETH's
is slow**. There is no single regime variable that serves both coins, which is why
a one-line "regime switch" did not materialise.

## 4. What this implies for the owner's requirement

"In trends do trend, in ranges do grid" is **not implementable by switching on the
trend detector**, and not by a slow or absolute volatility regime either. What the
evidence supports is narrower and per-coin:

- **BTC**: deploy the grid only in the upper part of its admitted volatility band,
  which is where ranges with enough movement to fill orders live. This is a
  *conditioning* of the grid, not an explicit trend/range switch.
- **ETH**: suppress deployments in the high slow-volatility regime, which requires
  carrying long-horizon state into `eth_signal`.

Both are recorded as `DEVELOPMENT_REUSE`; neither is out-of-sample, and the
sub-band and tercile boundaries were chosen on this same history over multiple
cells, so multiplicity is real.

## 5. Evidence and reversal

`.local-evidence/range-mining/`: `slow_regime.py` (§2 row 1), `vol_expansion.py`
(§2 row 2), `abs_regime.py` (§2 row 3), `pnl_by_rng72.py` (§3 BTC).
E6: `.local-evidence/strategy-research/E6-btc-band/FREEZE.md` and the worktree
`.worktrees/e6-btc-band` (branch `research/e6-btc-band`).

```bash
python .local-evidence/range-mining/slow_regime.py
python .local-evidence/range-mining/vol_expansion.py
python .local-evidence/range-mining/abs_regime.py
```
