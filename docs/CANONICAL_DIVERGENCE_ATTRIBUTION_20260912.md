# Canonical Divergence Attribution — 2026-09-12

> **CONCLUSION REACHED 2026-09-13.** The cause is identified:
> `artifacts/replay/canonical-2026-08-29/` cannot be reproduced because the ETH
> dataset cache it consumed no longer exists on this machine, is not bound by
> the manifest, and its replacement cannot produce the canonical ETH session
> dates. See **[Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md)**.
> This document remains as the record of the A/B experiment that ruled out the
> code.

This document records an A/B experiment that **refutes the explanation offered
earlier in this session** for why current code does not reproduce the frozen
canonical replay. The earlier explanation is retracted below.

## 1. What was claimed, and why it was wrong

**Claimed earlier:** the canonical artifact's numbers diverge from current code
because three commits (`443080b`, `bdf44d1`, `f0e4289`, dated 2026-08-30/31)
changed strategy semantics *after* the artifact was produced. Specifically, the
pre-fix code passed the research **half**-width where the execution **total**
width was expected, halving the BTC grid spacing — and the observed fill count
(604 canonical vs 426 current) matched "a denser grid trades more".

**Tested:** the pre-transform tree `791f4ff` (the last commit before any of the
three) was run on the canonical window `2026-01-01 → 2026-08-16` with
**byte-identical inputs**, then compared against both the frozen artifact and
current code.

**Result: the claim is false.** The pre-transform tree and current code agree on
**every** metric. The semantic changes of 2026-08-30/31 made **no difference at
all** to the replay output.

## 2. The measurement

| Metric | Frozen canonical | E2 pre-transform `791f4ff` | E0 current |
| --- | ---: | ---: | ---: |
| Events | 53 | **63** | **63** |
| Grid starts / stops | 15 / 14 | **17 / 17** | **17 / 17** |
| Trend starts / stops | 3 / 3 | **4 / 4** | **4 / 4** |
| Fills | 604 | **426** | **426** |
| Final equity | 445.0761 | **449.7967** | **449.7967** |
| Return | +11.2690 % | **+12.4492 %** | **+12.4492 %** |
| Max drawdown | −13.5158 % | **−19.8855 %** | **−19.8855 %** |
| Realized PnL | 60.8002 | **64.2010** | **64.2010** |
| Fees | 8.9431 | **6.6914** | **6.6914** |
| Funding | 6.7810 | **7.7130** | **7.7130** |
| Turnover | 74,963.8960 | **51,380.1232** | **51,380.1232** |

**E0 vs E2: delta `+0.0000` on every single metric.**

### The grid starts moved the wrong way for the hypothesis

The claimed mechanism was "the pre-fix grid was half as wide, therefore denser,
therefore more fills". The per-coin counts contradict it:

| Run | BTC grid starts | ETH grid starts |
| --- | ---: | ---: |
| Frozen canonical | 10 | 5 |
| E2 pre-transform | **14** | **3** |
| E0 current | **14** | **3** |

BTC grids *increased* from 10 to 14 and ETH grids *decreased* from 5 to 3. A
width change that makes the BTC grid wider cannot explain more BTC grid starts.
The observed shift is a **composition change between coins**, not a spacing
change within BTC.

## 3. What is actually established

**Established by this experiment:**

- The three semantics commits are **not** the cause. Current code and
  pre-transform code are replay-identical on this window.
- The canonical divergence is therefore **not** explained by later strategy
  changes. It lives in something the canonical run had that this reproduction
  does not.
- The `604 → 426` fill difference is real and reproducible, but it is a
  consequence of the changed coin composition, not of grid spacing.

**Candidate causes, none established:**

| Candidate | Status |
| --- | --- |
| A different `ETHUSDT.pkl` | **Most plausible.** The ETH path reads `output/eth_semantic_history.csv`, which ships without a `start` column, so it falls back to `load_cached("ETHUSDT")` and takes timestamps from the pickle (`live_trading/signals.py:156,161-166`, with a `len(sem) == len(base)` guard). The canonical manifest **does not bind** `ETHUSDT.pkl`, so the bytes that run used are unknown. A different ETH pickle changes ETH session alignment and therefore the whole BTC/ETH composition. |
| A different `BTCUSDT.pkl` / `SOLUSDT.pkl` | Unlikely: both are manifest-bound, and the bytes found on this machine match those bindings exactly. They are also reproducible byte-for-byte from `data/market.db`. |
| A different `data/market.db` | The frozen identity matches byte-for-byte. But `docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` records that the database's *history* differed at one point, and the guard verifies bytes, not provenance. |
| The canonical run used the lost shared cache path | Recorded as `--dataset-cache-dir <shared-dataset-cache>`; that directory no longer exists, so its contents cannot be inspected. |
| The manifest records the wrong producing commit | `docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` §6 documents this. Not tested here. |

## 4. Why this matters more than the original claim

The retracted explanation was comfortable: "the audits fixed the semantics, so
the numbers got honest." That story is **not supported**. The real situation is
harder:

> The canonical artifact was generated from inputs the repository does not fully
> bind. Re-running its own command, on its own window, with its own frozen
> database and its own bound feature artifacts, at a commit whose strategy
> semantics are replay-identical to today's, produces different numbers.

That is a **provenance** failure, not a strategy regression. The manifest binds
the database, the config, the dependency lock, and seven scripts — but not the
ETH dataset cache, which the strategy demonstrably consumes.

So the honest answer to "why do the numbers keep moving?" is: **because the
evidence chain has an unbound input, and no amount of auditing the code will fix
that.** Auditing the code was never going to resolve it — which is exactly why
three rounds of audits did not.

## 5. Reproducing this experiment

```
# worktrees, byte-verified inputs
git worktree add --detach .worktrees/ab-prefix-both 791f4ff
git worktree add --detach .worktrees/ab-prefix-eth  f0e4289
python .local-evidence/cleanup-analysis/provision_worktree.py .worktrees/ab-prefix-both

# the A/B trees predate the replay latency fix, so a full period would take
# ~28 h. This injects ONLY the pause hook (no semantic file is copied):
python .local-evidence/cleanup-analysis/patch_worktree_pause_hook.py \
    .worktrees/ab-prefix-both

# run from inside the worktree
python <main>/.local-evidence/cleanup-analysis/run_baseline_replay.py \
    --label ab-E2-canonical-window --start 2026-01-01 --end 2026-08-16 \
    --dataset-cache-dir output/baseline-cache-canonical
```

Input provisioning verifies every hash after linking, so a worktree cannot
silently run against unexpected data. The pause-hook injections were validated
for behaviour neutrality: the patched pre-transform tree produces the identical
one-day result to current code.

## 6. Full-period cross-check — COMPLETE, and it confirms the refutation

All three trees were replayed over `2023-01-01 → 2026-08-16`. They are identical
on **every** metric and every year:

| Metric | E2 pre-transform | E1 + BTC width | E0 current |
| --- | ---: | ---: | ---: |
| Final equity | 873.4035 | 873.4035 | 873.4035 |
| Return | +118.3509 % | +118.3509 % | +118.3509 % |
| Max drawdown | −14.3152 % | −14.3152 % | −14.3152 % |
| Fills | 2,368 | 2,368 | 2,368 |
| Grid / trend legs | 97 / 47 | 97 / 47 | 97 / 47 |
| 2023 / 2024 / 2025 / 2026 PnL | 75.29 / 181.52 / 143.12 / 73.48 | identical | identical |

Every step delta is `+0.0000`. The expectation stated when this section was
first written held: the three semantics commits of 2026-08-30/31 have **no
effect on replay output**, on either window.

This closes the question. The divergence is not caused by later code changes,
and the search must continue in the **inputs**, with `ETHUSDT.pkl` the leading
candidate as set out in §3.

Artifacts: `output/baseline-runs/ab-E0-current/`,
`output/baseline-runs/ab-E1-prefix-eth/`,
`output/baseline-runs/ab-E2-prefix-both/`,
`output/baseline-runs/ab-E2-canonical-window/`.

## 7. What this cost, and why the A/B was affordable

The A/B trees predate the replay latency fix (`66d1c5c`), so an honest full-period
run on them would have taken roughly **28 hours each** — and that 28 hours would
have been almost entirely `time.sleep`, not computation (94.8 % of a one-day run
was sleep; see `docs/BASELINE_MEASUREMENT_20260912.md` §3). Injecting only the
pause hook, with no semantic file copied, brought each run to ~33 minutes under
three-way CPU contention and left the strategy semantics under test untouched.

That is worth recording as a general point: **the cost of answering this
question was dominated by a bug, not by the experiment.** With the sleep bug in
place the A/B was effectively unaffordable; with it fixed, three full-period
replays finished in about half an hour.

## 8. Where the remaining runtime actually goes

With the sleep bug removed the full period takes ~23 minutes of real work, so it
is fair to ask what that buys. A 3-month window (`2024-01-01 → 2024-04-01`,
51,700 engine ticks) was profiled:

| | |
| --- | --- |
| Total | **102.9 s** |
| `time.sleep` | **0.0 s** (was 94.8 % before the fix) |
| All of it now CPU | ~100 % duty cycle |

Breakdown of the genuine cost:

| Component | Cumulative | Share |
| --- | ---: | ---: |
| Risk paths (`_check_risk` → `_check_grid_risk` / `_check_trend_risk` / `_ensure_trend_stop`) | 49.1 s | 48 % |
| — of which `risk_bar` / `risk_series` (`historical_data.py`) | 6.1 s | 6 % |
| Event logging (`replay_log_event` → `logger.event`) | **19.4 s** | **19 %** |
| `_evaluate_due_events` | 28.1 s | 27 % |
| — of which `btc_signal` → `_prior_cn_week_er` | 14.6 s | 14 % |
| `_io.open` — 36,999 calls | **10.9 s** | **11 %** |
| `iterrows` over ~90,000 rows | 10.7 s | 10 % |

So roughly **a fifth of the runtime is writing log events, and about a tenth is
just opening files** — 37,000 `open` calls in three months. The strategy maths
is not the bottleneck; I/O and per-row pandas iteration are.

This is offered as an observation, not a recommendation. Optimising it would
change no strategy semantics, but it is also not needed to answer any current
question, and the repository's operating rules prefer the minimum work that
answers the question actually being asked.
