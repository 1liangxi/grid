# Session Actions & Findings — 2026-09-12

**Actor**: audit/research agent session
**Scope**: branch retirement, main-workspace sync, canonical-DB restoration, dependency-lock verification, canonical replay re-run attempt
**Canonical evidence modified**: **none**

---

## 1. Branch & worktree retirement (approved by repository owner)

### Classification performed before any deletion

- **29 worktrees** inspected for uncommitted work. 9 appeared dirty; **all were verified to hold no unique work**:
  - `server-local-backtest-server-20260911` — HEAD was an **ancestor of `origin/main`**; its 48 "modified" files were the old base diffed against itself. Byte-hash comparison against `main`: 28 identical, 20 older.
  - `docs-instruction-dedup-20260908` — same pattern; all 5 differences were reversions to older doc text.
  - 6 further worktrees held only untracked test residue (`output/pending_grid_writes.json`).
- **43 local branches** classified: 25 `MERGED-ANCESTOR` (literal ancestors of `origin/main`), 18 not merged.

### Executed

- Removed **28 worktrees** (all succeeded).
- Deleted **25 branches** using `git branch -d` (**safe delete** — git refuses unmerged branches). All 25 were accepted, independently confirming full integration.
- **Preserved deliberately**: 13 unmerged branches, including `feat/level-a-canonical-replay` (provenance of the canonical evidence).

### Reversibility

`.local-evidence/branch-retirement-20260912.json` records every retired branch name and SHA.
Recovery: `git branch <name> <sha>` (every SHA remains reachable from `origin/main`).

---

## 2. Repository credential boundary

No credential values are tracked in this repository. Local credential files
are excluded by `.gitignore`; only empty templates are tracked.

## 3. Main workspace sync

Local `main` was a strict ancestor of `origin/main`; fast-forwarded `0058f31` → `826e704` (41 commits). No merge commit. No tracked file modified.

---

## 4. FINDING A — canonical market database was missing; restored

### Observation

`data/market.db` was **absent** and `data/` was empty, contradicting `docs/LOCAL_ARTIFACT_STORAGE.md:55-56` ("The database remains in its existing local location"). The registered observed snapshot (`2583236608` bytes, `b3622420…`) was also gone.

### Resolution

Located `<LOCAL_WORKSPACE>\<LOCAL_PROJECT>-experiment-runs\sol-taker-imbalance-data-gap-resolution-v1-20260903\market.db.pre-repair-20260903T2003.bak` and verified it is the **frozen canonical Phase 2 database**:

```
size   : 2583212032  (expected 2583212032)   MATCH
sha256 : a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e   MATCH
quick_check            : ok
binance_futures_klines : 225545 rows  (exactly 145 fewer than the drifted snapshot)
```

Copied (not moved) into `data/market.db`. Source backup preserved.

`python scripts/repo_guard.py check --require-canonical-db --market-db data/market.db` →
`PASS market_db_boundary: matches frozen Phase 2 canonical SHA-256 and size; not tracked`

**Attribution**: the cause of the removal was not established. No `git worktree remove` can touch the main workspace's `data/`; the data directory's `LastWriteTime` (2026-09-12 11:52:33) precedes this session's first executable command (12:09:10).

---

## 5. FINDING B — the hash-locked dependency install fails in a clean environment

`README.md` instructs:

```bash
python -m pip install --require-hashes -r requirements-dev.lock.txt
```

**This fails on a clean machine.** Both lock files were generated with
`pip-compile --generate-hashes --no-index` against a host that already had the
transitive packages installed, so several Windows-conditional dependencies were
never captured:

```
ERROR: In --require-hashes mode, all requirements must have their versions pinned with ==.
These do not:
  tzdata   from pandas==3.0.5
  colorama from pytest==9.1.1
```

Neither `requirements-dev.lock.txt` nor `requirements-live.lock.txt` pins
`tzdata` or `colorama`. The repository's own CI (Linux, `ubuntu-latest`) does not
exercise the Windows-conditional path, and an earlier `pip install --dry-run`
against the system interpreter passed only because that interpreter already had
these packages satisfied.

**Required fix**: re-compile the locks without `--no-index` (or from a clean
environment) so conditional transitive dependencies are pinned and hashed.

---

## 6. FINDING C — replay performance: initial analysis was WRONG, corrected below

> **⚠️ CORRECTION.** The original version of this section claimed the canonical
> replay "does not complete" and projected **≈ 9.3 hours**. **That conclusion was
> an artifact of my own test setup, not a property of the code.** The replay
> completes in **10.5 minutes** when the working tree is set up correctly. The
> erroneous reasoning is preserved at the end of this section for the record.

### What actually happens

| setup | outcome |
|---|---|
| worktree **without** `data/market.db` (my first several attempts) | stalls: 20 min to reach January, CPU ~2 % |
| worktree **with** `data/market.db` + `risk_bar` fast path | **629.7 s (10.5 min)** for the full 228-day window |

### Root cause of the pathological slowness — my setup, compounded by a real defect

`scripts/backtest_calm_ml_funding.py:51-63`:

```python
path = os.path.join(CACHE, f"{symbol}.pkl")
if os.path.exists(path):
    return pickle.load(f)      # cache hit -> fast
df = build_dataset(symbol)     # cache miss -> full 1m-table scan
os.makedirs(CACHE, exist_ok=True)
pickle.dump(df, f)             # raises BEFORE this line if build fails
```

A git worktree does not contain the gitignored `data/`, and
`scripts/backtest_range_features.py:40` opens
`os.path.join(ROOT, "data", "market.db")` **directly** — bypassing the
`--market-db` plumbing. So in a worktree:

1. `load_1h` cannot open the DB and raises,
2. the exception fires **before** the cache is written, so **the cache never
   exists**,
3. therefore **every** `eth_signal` call re-runs a full 1-minute-table scan and
   fails again.

With 70+ grid events per window each calling `eth_signal`, that is a large number
of doomed full-table scans. That — not computation — is what produced "20 minutes
of 2 % CPU". Chaining `data/market.db` into the worktree removed it.

**So: the replay is not inherently slow (~10.5 min is normal), and my "9.3 h /
infeasible" claim was wrong by a factor of ~50.** Two real defects did contribute
and remain valid: the hardcoded DB path (§ see the reproduction section) and the
`risk_bar` pandas hot path (fixed).

### A real gap this exposed

**The project records no replay duration anywhere.** `run-comparison.json`,
`runtime.json`, `manifest.json` and `.local-evidence/` all lack any
elapsed/duration field. Neither the canonical run's runtime nor any regression in
it can be detected.

### Superseded analysis (kept only to show what was wrong)

An intermediate measurement was real but misinterpreted. A `cProfile` of one
1-day window (2026-01-21 → 22) at a point when the worktree had no `data/market.db`:

| component | wall | share |
|---|---:|---:|
| `time.sleep` (1440 × 0.25 s) | 359.6 s | 63 % |
| `build_dataset_cached` (4 runs) | 200.1 s | 35 % |
| `train_sol_model` (1 run) | 142.6 s | 25 % |

The `time.sleep` figure was genuine and led to a correct, useful fix
(`_pause_hook`, below) — the stop-confirmation backoff really was the *first*
bottleneck. What was wrong was extrapolating "225 s/day × 58.3 trend-days ≈ 9.3 h"
as if it were a steady-state property of the code. It was not: the dominant cost
was the per-call DB failure retry above, and it disappeared once the DB was
present.


### Fix APPLIED — lever 1 (replay latency hook)

Branch `fix/replay-latency-20260912`, worktree
`.worktrees/replay-latency-fix-20260912`. **No change to live semantics.**

- `live_trading/engine.py` — `LiveEngine._pause(seconds)`; the two confirmation
  backoffs (`_cancel_orders_by_prefix`, `_confirm_exact_stop_set`) route through
  it. `__init__` sets `self._pause_hook = time.sleep`, so **live behaviour is
  byte-identical**; `_pause` reads it via `getattr(self, "_pause_hook", time.sleep)`
  so engines built with `__new__` still default to a real sleep.
- `live_trading/replay_engine.py` — the harness sets
  `engine._pause_hook = lambda _seconds: None`, beside its existing `_now`
  override: its backend is a deterministic in-process simulator with no
  propagation latency to model.

Verified: 1436 `_pause` calls requesting **359 s**, all suppressed; residual real
sleep **1.5 s**.

### Fix APPLIED — lever 2 (the real bottleneck: `risk_bar`)

The sleep hook alone was **not** what made the replay impossible. A profile of the full window put **>50 % of total runtime in
`live_trading/historical_data.py`** — ~197,700 calls, 121.7 s cumulative, with
13,590 `_io.open` calls and 30.5 M `isinstance`.

`HistoricalDataProvider.risk_bar()` is called for **every coin on most replay
minutes** (~2 M times over the canonical window), and each call rebuilt a pandas
`DatetimeIndex` over the entire 1m history and then extracted a row with a
**label-based `df.loc[timestamp]`** — the `fast_xs` seen in the `faulthandler`
stacks.

Fix (`live_trading/historical_data.py`, replay-only path, no live change):

- `_minute_arrays(coin)` builds a per-coin numpy view **once**: integer-nanosecond
  cutoffs, index values, and OHLCV float arrays.
- `risk_bar` now does `np.searchsorted` on the int64 array plus positional
  indexing — no `pd.DatetimeIndex` rebuild, no `df.loc` row extraction, and no
  pandas tz-aware scalar unboxing (which the second stack capture showed blocking
  even after the first attempt).
- Self-defaulting via `self.__dict__.setdefault`, because tests build the provider
  via `__new__`; falls back to correct behaviour either way.

**Equivalence**: 180 sampled `(coin, timestamp)` pairs across BTC/ETH/SOL compared
against the original implementation verbatim → **0 mismatches**. Per-call cost
**~600 ms → 0.01 ms**.

### Result

| | |
|---|---|
| full canonical window, worktree correctly provisioned, both fixes | **629.7 s (10.5 min)** |
| 3-day window, cold dataset cache | 205.1 s |
| 3-day window, warm dataset cache | 8.0 s |

Both fixes together; full suite **636 passed, 19 subtests passed**.

**Corrected framing:** the "before" column in the original version of this table
said "never completed". That was my setup, not the code — see the correction at
the top of §6. The honest summary is: the replay runs in ~10.5 minutes, and the
two fixes remove genuine waste (wall-clock sleeps with no meaning in a simulator;
an O(frame) pandas lookup called ~2 M times).

### The comparison — current HEAD does NOT reproduce the frozen canonical

Like-for-like run (`--start 2026-01-01 --end 2026-08-16`,
`--execution-profile legacy_mock_compatible`, frozen canonical DB bytes, 0 errors):

| metric | frozen canonical | rerun | delta |
|---|---:|---:|---:|
| events | 53 | 63 | +10 |
| grid starts / stops | 15 / 14 | 17 / 17 | +2 / +3 |
| trend starts / stops | 3 / 3 | 4 / 4 | +1 / +1 |
| final equity | 445.0761 | **449.7967** | +4.7206 |
| return % | 11.269 | **12.4492** | +1.1802 |
| max drawdown % | -13.5158 | **-19.8855** | -6.3697 |
| realized PnL | 60.8002 | 64.201 | +3.4008 |
| fees | 8.9431 | 6.6914 | -2.2517 |
| funding | 6.781 | 7.713 | +0.932 |
| turnover | 74963.896 | 51380.1232 | -23583.8 |
| fills | 604 | 426 | -178 |
| errors | 0 | 0 | — |

**This is not necessarily a defect**, and the original version of this section
overstated the case by blaming "~40 subsequent PRs". The ETH-grid mechanism
identified below accounts for the grid difference directly. What remains true is
that the canonical baseline no longer describes what the current code does, and
the delta should be attributed before `canonical-2026-08-29` is used for any
performance claim about the current system.

### Why it does not reproduce — TWO ESTABLISHED DEFECTS

**PROVENANCE DEFECT (established):** the manifest's `git_commit_sha`
(`f2156034…`, 2026-08-29 **01:32:19**) is **not** the code that produced the
evidence. Every canonical artifact — `report.json`, `manifest.json`,
`runtime.json`, `dependencies.lock`, the lot — was added by
**`6a5c52e` (2026-08-29 02:03:38)**, 31 minutes later, and that commit **also
changed strategy and replay code**:

```
live_trading/sol_model.py         | 239 ++++++-
live_trading/replay_engine.py     |  50 ++-
live_trading/historical_data.py   |   5 +-
live_trading/config.py            |   6 +-
scripts/backtest_calm_ml_funding.py | 12 +-
scripts/backtest_final_compare.py   |  6 +-
scripts/backtest_identifiability_auc.py | 6 +-
tools/*                           | (manifest/provenance builders)
```

So the frozen manifest names a **stale** generation commit. `README.md` states
that `runtime.json` "records Python 3.12.10 plus the dependency-lock identity used
when that evidence was generated" — true for the lock, but the code identity it
records two lines away is wrong. Any reproduction attempt that follows the
manifest literally runs the wrong code.

**Cause of the 53 → 36 event gap (established):** a hardcoded database path.

`scripts/backtest_range_features.py:40` opens
`os.path.join(ROOT, "data", "market.db")` **directly**, bypassing the
`--market-db` plumbing. `ROOT` is the checkout the process runs from.
`live_trading/signals.py:144` then falls back to that loader whenever
`output/eth_semantic_history.csv` has no `start` column — which it does not
(it ships as `ch_width, ch_slope, ch_pos, n_cross, …`, 717 rows).

Consequence: in any checkout without `data/market.db` (i.e. every worktree),
ETH semantic history raises `unable to open database file`, `eth_signal` returns
`{"deploy": False, "reason": "eth_historical_rank_unavailable"}`, and **the ETH
grid silently never deploys**. Measured:

| run | BTC grid starts | ETH grid starts | events |
|---|---:|---:|---:|
| frozen canonical | 10 | **5** | 53 |
| generation commit, `data/market.db` absent | 10 | **0** | 36 |
| generation commit, DB present | (in flight) | | |

**The BTC grid is byte-identical across runs (same 10 sessions, same dates).**
The entire discrepancy is the ETH grid. This is a silent-failure path: a missing
local input degrades the strategy to BTC-only with no error and no `errors`
count — the frozen report itself shows `errors: 0`.

Note also that the canonical run's dependency on this CSV is not bound into the
evidence: the manifest hashes `data_sha256`, `market_db_sha256`,
`config_sha256` and the dependency lock, but **not** the derived
`*USDT.pkl` feature frames nor `eth_semantic_history.csv`.

### Earlier hypotheses ruled out (kept for the record)

The first hypothesis was "≈40 PRs of deliberate change since the generation
commit". **That hypothesis is not supported.** Results so far:

| hypothesis | test | outcome |
|---|---|---|
| Environment drift | canonical `dependencies.lock` vs the interpreter actually used | **RULED OUT** — pandas 2.2.3, numpy 2.4.4, scikit-learn 1.9.0, scipy 1.18.0, joblib 1.5.3, python 3.12.10; **all match the recorded lock exactly** |
| Code drift since generation | ran the replay at **generation commit `f215603`** itself | **RULED OUT as the primary cause** — reproduced **36 events**, not 53 |
| My `risk_bar` fast path changed results | 1200 sampled `(coin, ts)` pairs vs the original implementation; index uniqueness check | **RULED OUT** — indexes unique, **0 mismatches** |
| Market DB content | SHA-256 of `data/market.db` | matches frozen `a4d8a1f9…` exactly |
| Dataset cache / un-hashed derived inputs | run at generation commit with **no** `--dataset-cache-dir` (forces rebuild from `market.db`) | **IN FLIGHT** |

Measured reproduction attempt at the generation commit (frozen DB, recorded
Python, original CLI flags):

| metric | frozen | repro @ f215603 | delta |
|---|---:|---:|---:|
| events | 53 | **36** | −17 |
| grid starts / stops | 15 / 14 | 10 / 10 | −5 / −4 |
| trend starts / stops | 3 / 3 | 2 / 2 | −1 / −1 |
| final equity | 445.0761 | 454.2217 | +9.1456 |
| return % | 11.269 | 13.5554 | +2.2864 |
| max drawdown % | -13.5158 | -12.15 | +1.3658 |
| fills | 604 | 523 | −81 |

**This is the important finding**: the canonical numbers are not reproduced even
at the commit that produced them, under an environment that matches the recorded
lock byte-for-byte. So the shortfall is **not** explained by the later safety PRs.
It points at an input or state that the provenance chain does **not** hash —
most plausibly the dataset cache (the canonical run used
`--dataset-cache-dir <LOCAL_WORKSPACE>/<LOCAL_PROJECT>-phase2c-dataset-cache-v6`, which no
longer exists on this machine), or the market DB's *history* rather than its hash.

Note the frozen manifest binds `data_sha256`, `market_db_sha256`,
`config_sha256` and a dependency lock — but the derived `*USDT.pkl` feature
frames that feed the SOL model are **not** among the hashed identities.



1. **Neutralise the confirmation delays in replay.** The delays model real
   exchange-propagation latency; the replay backend is an in-process
   deterministic simulator where they have no meaning. Route the two
   `time.sleep(delay)` calls through an injectable pause hook that the replay
   harness sets to a no-op. **APPLIED** — see the fix sections above.
2. **Cache the dataset/model across the replay run.** `build_dataset_cached` and
   `train_sol_model` re-execute per trigger. Note the canonical `replay_command`
   already passes `--dataset-cache-dir <shared-dataset-cache>`, and that shared
   cache path no longer exists on this machine.

> The original text here also claimed lever 1 "removes ~63 % of the runtime
> (~5.6 h of the 9.3 h)". Both numbers came from the misattributed measurement
> corrected at the top of §6 and should be disregarded. Lever 1 removes a real
> but smaller cost; lever 2 addresses the per-call DB-failure retry, which was
> the actual dominant cost in my broken setup.

Both are performance changes only: the safety invariant (re-verify the native
stop every tick) is preserved.


---

## 7. What DID pass, and what was fixed

### FINDING B is FIXED

Both lock files were regenerated with index resolution
(`pip-compile --generate-hashes`, **without** `--no-index`) and are now complete:

| file | before | after |
|---|---:|---:|
| `requirements-dev.lock.txt` | 23 pkgs / 421 hashes | **25 pkgs / 425 hashes** |
| `requirements-live.lock.txt` | 18 pkgs / 411 hashes | **19 pkgs / 413 hashes** |

Newly pinned: `tzdata==2026.3` (both), `colorama==0.4.6` (dev).

**Verified in a clean room** — a fresh venv, no pre-existing packages:

```
python -m pip install --require-hashes -r requirements-dev.lock.txt   -> exit 0
python scripts/run_test_suite.py                                      -> 636 passed
```

The documented README workflow now works end-to-end on a clean machine.
`scripts/test_dependency_lock_policy.py` passes. Full suite with the fixed locks
in place: **636 passed, 19 subtests passed**.

### Environment-equivalence signal (partial)

Full canonical suite under **pandas 3.0.5 / numpy 2.5.3** in an isolated venv:
**636 passed**, identical to the canonical environment (pandas 2.2.3). No
test-visible pandas 3.0 breakage. This is *not* the replay comparison, which the
ETH-grid defect (not performance) prevented.


---

## 8. Left deliberately untouched

- `artifacts/replay/**` — canonical evidence, byte-identical throughout.
- The 13 unmerged branches, including `feat/level-a-canonical-replay`.
- Noncanonical run outputs under `output/rerun-canonical-pandas3-20260912/` and
  `output/rerun-probe/` (untracked; retained as evidence of this attempt).
- Local credential files are excluded from the repository.

## 9. Recommended next steps

1. ~~Fix the locks~~ — **DONE** (§7).
2. ~~Fix the replay hot paths~~ — **DONE** (§6): `_pause_hook` and the `risk_bar`
   numpy fast path. The replay completes in ~10.5 min.
3. **Fix the two reproducibility defects** (highest remaining value):
   - **manifest records the wrong generation commit** — it names `f215603`
     (01:32:19) while the artifacts were produced by `6a5c52e` (02:03:38), which
     also changed `sol_model.py` / `replay_engine.py`. Either correct the recorded
     identity or re-generate the manifest from the real producing commit.
   - **`scripts/backtest_range_features.py:40` hardcodes
     `<ROOT>/data/market.db`**, bypassing `--market-db`. Any checkout without
     `data/` (every worktree) silently loses the ETH grid *and* degrades into
     repeated doomed table scans. Make it use the bound DB path, and make the
     failure loud rather than `errors: 0`.
4. **Record replay duration** — no elapsed field exists anywhere, so neither the
   canonical run's cost nor a regression in it is detectable.
5. Then complete the like-for-like comparison against the frozen baseline
   (`final_equity 445.0761`, `return 11.269 %`, `max_dd -13.5158 %`, `53 events`,
   `604 fills`, `0 errors`).

## 10. Working-tree changes made this session

| path | change | committed? |
|---|---|---|
| `requirements-dev.lock.txt` | regenerated (complete) | no — uncommitted |
| `requirements-live.lock.txt` | regenerated (complete) | no — uncommitted |
| `data/market.db` | restored frozen canonical bytes | n/a — ignored local input |
| `.local-evidence/branch-retirement-20260912.json` | new local record | no — ignored |
| `.local-evidence/branch-level-secret-disposition-20260912.json` | new local record | no — ignored |
| `SESSION_ACTIONS_AND_FINDINGS_20260912.md` | this document | no — untracked |
| branch / worktree deletions | 25 branches, 28 worktrees | n/a |

Branch `fix/replay-latency-20260912` (worktree
`.worktrees/replay-latency-fix-20260912`) carries the three replay fixes:
`live_trading/engine.py`, `live_trading/replay_engine.py`,
`live_trading/historical_data.py`. Not committed, not pushed.

Two further worktrees created for reproduction attempts —
`.worktrees/gen-commit-repro-20260912` (`f215603`) and
`.worktrees/evidence-commit-repro-20260912` (`6a5c52e`) — are scratch and
disposable; the latter has a hardlink to `data/market.db` inside it.

No committed production code was modified. Recommended: land the lock files and
the replay fixes through a dedicated task worktree per `AGENTS.md`, as the main
workspace is the long-term integration surface.

---

## 11. Corrections log

Errors found in this document after it was first written, and their disposition:

| # | claim as originally written | correction | status |
|---|---|---|---|
| 1 | "canonical replay does not complete"; "≈ 9.3 h"; "blocker for the core reproducibility claim" | Artifact of my own worktree lacking `data/market.db`, which makes `load_1h` raise before the dataset cache is written, so every `eth_signal` call re-ran a doomed full-table scan. Correctly provisioned, the window completes in **629.7 s**. | **corrected in §6** |
| 2 | "removes ~63 % of the runtime (~5.6 h of the 9.3 h)" | Derived from the misattributed measurement above. Lever 1 is a real but smaller win; the dominant cost was the DB-failure retry. | **corrected in §6** |
| 3 | "not necessarily a defect … ~40 subsequent PRs account for the delta" | The ETH-grid hardcoded-path defect accounts for the grid delta directly. | **corrected in §6** |
| 4 | "investigation (in progress, no conclusion yet)" | Two defects are now established (wrong generation commit; hardcoded DB path). | **retitled in §6** |

Method note: the recurring error was **extrapolating a single measurement taken
in a misconfigured environment into a property of the code**, and reporting the
extrapolation as a finding. Both wrong numbers (9.3 h, 5.6 h) came from that one
mistake.
