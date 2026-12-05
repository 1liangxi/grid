# Baseline Measurement — 2026-09-12

This is the first recorded measurement of what the current code actually
produces and what it costs to run. Both were previously unknown: the repository
recorded no replay duration anywhere, and the last performance figures came from
a frozen artifact produced by different code.

Method and reversal record: `.local-evidence/cleanup-analysis/run_baseline_replay.py`.
Machine-readable result: `output/baseline-runs/head-66d1c5c-canonical-window/baseline-record.json`.

## 1. Headline

| | |
| --- | --- |
| Command | `python -m live_trading.replay_engine --start 2026-01-01 --end 2026-08-16 --execution-profile legacy_mock_compatible --market-db data/market.db --dataset-cache-dir <manifest-bound cache>` |
| Code | `66d1c5c` (one commit after the latency fix in §3) |
| **Duration** | **223.15 s (3 min 43 s)** for the full 228-day window |
| Errors | `0` |
| Report | 32,182 bytes, SHA-256 `71faae2773186254e15d4fd2b8010c597e69b2156f2891c4d72a18d3524f9a1b` |
| Inputs | `data/market.db` SHA-256 `a4d8a1f9…aa446e`; manifest-bound `BTCUSDT.pkl` `2a7221ef…` and `SOLUSDT.pkl` `b669330f…`, both byte-exact to the canonical manifest |

The manifest-bound dataset-cache pickles were **located byte-exactly on this
machine**, which the earlier session believed was impossible. Only the
`--dataset-cache-dir` *path* was lost, not the bytes.

> **Read §6 before quoting any number on this page.** This window
> (`2026-01-01 → 2026-08-16`) is 7.5 months of the final test year, chosen
> because it is the frozen canonical artifact's own window and therefore the
> only window in which a like-for-like comparison is possible. It is **not**
> representative of the strategy over its test period:
>
> | Window | Return | Max drawdown |
> | --- | ---: | ---: |
> | This page's window | +12.4492 % | **−19.8855 %** |
> | Full test period, §6 | +118.3509 % | **−14.3152 %** |
>
> The drawdown quoted in this section is a property of **one window**, not of
> the strategy. Stating it without the window is misleading.

## 2. Current code does not reproduce the frozen canonical result

Same window, same profile, same market DB, same bound feature artifacts. Both
runs report `mode=fast_historical_replay` and `errors=0`.

| Metric | Frozen canonical (2026-08-29) | Current `66d1c5c` | Delta |
| --- | ---: | ---: | ---: |
| Events | 53 | **63** | +10 |
| Grid starts / stops | 15 / 14 | **17 / 17** | +2 / +3 |
| Trend starts / stops | 3 / 3 | **4 / 4** | +1 / +1 |
| Fills | 604 | **426** | −178 |
| Initial equity | 400.0000 | 400.0000 | 0 |
| Final equity | 445.0761 | **449.7967** | +4.7206 |
| Return | +11.2690 % | **+12.4492 %** | +1.1802 |
| Max drawdown | −13.5158 % | **−19.8855 %** | −6.3697 |
| Realized PnL | 60.8002 | 64.2010 | +3.4008 |
| Fees | 8.9431 | 6.6914 | −2.2517 |
| Funding | 6.7810 | 7.7130 | +0.9320 |
| Turnover | 74,963.8960 | 51,380.1232 | −23,583.7728 |
| Errors | 0 | 0 | — |

**This is now `VERIFIED`, not merely reported.** These figures match, to every
recorded digit, the independent measurement in
`docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` §6, which was produced by a
different session with a different working setup. Two independent runs agreeing
exactly is strong evidence that the divergence is reproducible, not a harness
artefact of one session.

**It is NOT evidence that the divergence comes from the code.** An earlier
reading of this section attributed the delta to strategy-semantics commits made
on 2026-08-30/31. That attribution was **tested and refuted** — see
`docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md`. The pre-transform tree and
current code produce **identical** output on this window; the difference lies in
inputs the canonical manifest does not bind, most plausibly `ETHUSDT.pkl`.

### What this means, and what it does not

- The canonical artifact remains valid **evidence of the 2026-08-29 run**. Its
  bytes are unchanged and still verify against their recorded hashes.
- It must **not** be quoted as a description of what the current system does.
  In particular the drawdown is materially worse now (−19.89 % vs −13.52 %).
- The delta is **not attributed** by this measurement. The unhashed derived
  inputs, the ETH-grid silent-degradation path described in the session record,
  and the ~105 merged pull requests since are all candidate causes. Establishing
  which one is a separate, bounded task.

## 3. Replay cost: why the first attempt was abandoned, and the fix

The first full-window attempt on unmodified `main` was stopped after 18 minutes
with **no output and a 0.5 % CPU duty cycle**. That was not slowness, it was
stalling. `cProfile` over a single simulated day:

| | |
| --- | --- |
| Total, 1 day | 379.4 s |
| Of which `time.sleep` | **359.5 s (94.8 %)** |
| Calls | **1440 × exactly 0.25 s** |
| Sole call site | `engine.py:979` `_confirm_exact_stop_set` ← `_check_risk` ← `low_freq_tick` |

That is roughly 0.5 s of sleep per engine tick. Across 228 days it projects to
about **23 hours of sleeping**. The backoff exists so a real exchange can
acknowledge a signed write; the replay execution backend is a deterministic
in-process simulator with no propagation latency to model, so blocking on it
bought nothing.

Fix applied in `66d1c5c` (from branch `fix/replay-latency-20260912`, which held
it uncommitted and unmerged):

| Window | Before | After |
| --- | ---: | ---: |
| 1 day (2026-01-21 → 22) | 379.4 s | **17.9 s** |
| Full 228 days | ~23 h projected, abandoned | **223.15 s** |

Same one-day output either way (2 events, 1 `trend_start`, 0 errors, return
−0.1483 %). Live semantics are unchanged: `__init__` sets the hook to the real
`time.sleep`, and `_pause` falls back to `time.sleep`, so production behaviour
is byte-identical. Observation counting — the part that decides whether a stop
is confirmed — is untouched.

## 4. Consequence: regression is now testable

Before this, a replay took ~23 hours, so nothing could depend on one. At 3 min
43 s it is practical to run a replay as a regression gate.

A concrete, cheap next step that this measurement enables:

> Add a test that runs the canonical window and asserts that its metrics match a
> recorded baseline, so that a future strategy, allocator, or execution change
> cannot silently move the numbers again.

The baseline to assert against is the §2 table. Decide deliberately whether the
assertion should pin the current values (`63` events, `449.7967` final equity) or
treat any change as requiring explicit re-baselining.

## 5. Exactly which data the run read

The command, verbatim, as recorded in `baseline-record.json`:

```
python -m live_trading.replay_engine
  --start 2026-01-01 --end 2026-08-16
  --execution-profile legacy_mock_compatible
  --report-path  output/baseline-runs/head-66d1c5c-canonical-window/report.json
  --market-db    data/market.db
  --model-dir    output/baseline-runs/head-66d1c5c-canonical-window/models
  --provenance-trace output/baseline-runs/head-66d1c5c-canonical-window/model-usage.json
  --dataset-cache-dir output/baseline-cache-canonical
```

### Inputs actually consumed

| Input | Identity | Reproducible? |
| --- | --- | --- |
| `data/market.db` | 2,583,212,032 B, SHA-256 `a4d8a1f9…aa446e` (frozen Phase 2 canonical) | Local authoritative input, `PROTECT_LOCAL` |
| `dataset-cache/BTCUSDT.pkl` | 132,334 B, `2a7221ef…114970` | **Yes — rebuilt byte-exactly** (see below) |
| `dataset-cache/SOLUSDT.pkl` | 131,610 B, `b669330f…c4527b0` | **Yes — rebuilt byte-exactly** |
| `dataset-cache/ETHUSDT.pkl` | 131,610 B, `63a51a63…00288644` | Deterministic in practice; **not manifest-bound** |
| `output/eth_semantic_history.csv` | 717 rows, 7 columns, `d5cbe676…680d7932` | Tracked in Git |
| `live_config.json` | 3,757 B, `aa0ddf35…9a161a015` | Secret-bearing, untracked, `PROTECT_LOCAL` |
| Python / libs | 3.12.10, pandas 2.2.3, numpy 2.4.4, sklearn 1.9.0, scipy 1.18.0, joblib 1.5.3 | Matches the canonical `dependencies.lock` |

### The dataset cache is reconstructible, not opaque state

This was tested rather than assumed. A 3-day replay was run with
`--dataset-cache-dir` pointing at an **empty** directory. The harness refilled it
with freshly built pickles, and both manifest-bound artifacts came out
**byte-identical to their recorded canonical hashes**:

| Artifact | Rebuilt from `market.db` alone | Canonical binding |
| --- | --- | --- |
| `BTCUSDT.pkl` | `2a7221ef…114970` | `MATCH` |
| `SOLUSDT.pkl` | `b669330f…c4527b0` | `MATCH` |

So the derived feature frames are a pure function of `data/market.db`, not
unreproducible state. All three pickles were also byte-identical across every
local cache directory checked at the time — a temporary scratch cache created for
that test, `output/baseline-cache-canonical`, and `output/dataset_cache` — so
there were no competing versions on this machine. (The scratch cache was removed
during the 2026-09-13 cleanup; `output/baseline-cache-canonical` is retained as
the snapshot this measurement used.)

### The ETH grid reads an unbound input

`output/eth_semantic_history.csv` ships **without** a `start` column, so
`live_trading/signals.py:156` falls through to `load_cached("ETHUSDT")` and
takes the timestamps from the pickle (`signals.py:161-166`; both have exactly
717 rows, which is the alignment check at line 165).

Consequence: the ETH grid depends on `ETHUSDT.pkl`, which the canonical manifest
**does not bind**. That is a genuine provenance gap in the canonical evidence,
independent of this baseline — the manifest hashes the database, the config and
the dependency lock, but not this input.

### What the identity of the run is

- Code: `66d1c5c` — the report was produced before `0ff332f`, which changed
  documentation only.
- `repo_dirty` is `true` in the record because documentation was uncommitted at
  run time. **No code was modified**: `git diff` over `live_trading/` was empty
  during the run.
- Verified after the fact: the report is still on disk and its SHA-256 still
  matches the recorded `71faae27…524f9a1b`.

### Honest limitations

- `--dataset-cache-dir` pointed at a snapshot
  (`output/baseline-cache-canonical/`), not the canonical run's original shared
  cache directory, which no longer exists. Since the bound artifacts are
  byte-identical to their canonical hashes and are reproducible from
  `market.db`, the practical difference is in provenance bookkeeping only.
- `ETHUSDT.pkl` has no manifest binding to compare against, so its status is
  "deterministic in practice on this machine", not "verified canonical".
- The run is **not** a reproduction of the canonical result and is **not** a
  forward-performance claim. It measures current code on a historical window
  that has been used for development throughout.
- `data/market.db` bytes match the frozen Phase 2 identity, but the session
  record notes the database's *history* differs. The guard can verify bytes, not
  provenance.

## 6. Full validation period — 2023-01-01 → 2026-08-16

Section 2 measures the canonical artifact's own window, which is **7.5 months of
the final test year**. That is a narrow slice of the research protocol's test
surface. The full period was therefore also run.

| | |
| --- | --- |
| Code | `d0e7a06` (documentation-only commits after `66d1c5c`) |
| Window | `2023-01-01` → `2026-08-16` (3.6 years) |
| Duration | **1,359.1 s (22.7 min)** |
| Errors | `0` |
| Final equity | **873.4035** |
| Return | **+118.3509 %** |
| Max drawdown | **−14.3152 %** |
| Fills | 2,368 |
| Realized PnL | 559.2401 |
| Fees / funding | 40.9969 / 44.8396 |

Grid legs closed 97, trend legs 47.

### Decomposition by year

Grid and trend figures are summed `contribution_usd` from closed legs, so they
are additive currency amounts, not percentages on the same base.

| Year | Grid | Trend | Total | Legs (g/t) | Recorded return |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2023 | 43.83 | 31.46 | 75.29 | 24 / 14 | +14.51 % |
| 2024 | 135.52 | 46.01 | 181.52 | 30 / 15 | +49.91 % |
| 2025 | 116.90 | 26.22 | 143.12 | 25 / 14 | +17.25 % |
| 2026 (to 08-16) | 36.98 | 36.50 | 73.48 | 18 / 4 | +5.58 % |

The "recorded" column is the development-period table from
`docs/RESEARCH_HANDOFF_20260906.md`, which is labelled
`IDENTITY_ONLY_NOT_AUDITABLE`: its report/manifest location is not recorded, so
**it cannot be independently verified**. The comparison below is presented as an
observation, not as a validation of either side.

| Year | This run (return on opening equity) | Recorded | Difference |
| --- | ---: | ---: | ---: |
| 2023 | +18.82 % | +14.51 % | +4.31 |
| 2024 | +37.69 % | +49.91 % | −12.22 |
| 2025 | +31.12 % | +17.25 % | +13.87 |
| 2026 partial | +16.00 % | +5.58 % | +10.42 |

Compounding the recorded yearly figures gives `+112.5167 %`, matching the
handoff's own headline, so the two are internally consistent. This run's
compounded result is `+118.3509 %` — **the same order, but not the same yearly
path**, with differences of up to 14 percentage points that partly offset.

Max drawdown differs materially: `−14.3152 %` here versus `−10.5228 %` recorded.

### Where the money comes from

Closed-grid-leg outcomes over the whole period:

| Stop reason | Count | Total |
| --- | ---: | ---: |
| `session_end` | 78 | **+554.97** |
| `early_stop` | 13 | −68.71 |
| `disaster_stop` | 6 | **−153.04** |

The strategy earns its return from grids completing their session. Six disaster
stops give back roughly a quarter of it, and one of those six is the `−46.48`
ETH stop inside the canonical window.

### Correction to the headline in section 1

Section 1's framing was too broad. The `−19.8855 %` drawdown quoted there is a
property of **one 7.5-month window**, not of the strategy over its test period,
where the figure is `−14.3152 %`. Ranking the windows:

| Window | Return | Max drawdown |
| --- | ---: | ---: |
| Canonical window (2026-01-01 → 08-16) | +12.4492 % | −19.8855 % |
| Full period (2023-01-01 → 2026-08-16) | +118.3509 % | **−14.3152 %** |

Anyone quoting a drawdown for this strategy must state the window. The
canonical window is the worst of the two and is not representative.

### What this does and does not establish

- It **does not** validate `docs/RESEARCH_HANDOFF_20260906.md`. That record
  remains not independently auditable. The totals are close; the yearly paths
  are not identical.
- It **does not** change section 2's conclusion: current code does not reproduce
  the frozen canonical artifact's 2026 numbers, and that divergence is verified.
  Section 5 identifies the BTC width semantics as one proven contributor.
- It **is** still `DEVELOPMENT_REUSE`, not out-of-sample, and still a
  mock-execution replay. See `docs/REPLAY_DATA_PROVENANCE_20260912.md`.
- Reversal / rerun: `.local-evidence/cleanup-analysis/run_baseline_replay.py`
  `--label full-validation-2023-2026 --start 2023-01-01 --end 2026-08-16`.
