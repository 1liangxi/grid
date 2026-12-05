# Deletion Candidates — 2026-09-12

> **PARTIALLY EXECUTED 2026-09-13.** Three approvals have been carried out: the
> scratch-worktree and temporary-output cleanup, the Group B replay-probe
> removal, and Group A — where **8 of the 10 directories were removed and 2 need
> an Administrator shell**. See
> [Executed on 2026-09-13](#executed-on-2026-09-13) at the end of this document.
> Group E below is **still not executed** and still awaits approval.

**Status of the rest: NOT EXECUTED. Nothing else on this page has been deleted.**
Groups A and B are marked in place. The two Group A directories that remain are
blocked by a filesystem permission state, not by a decision — see that section.

This list is the second half of the cleanup pass described in
`docs/CLEANUP_PASS_20260912.md`. That pass was authorised to organise and
archive by moving. Deletion requires separate, explicit approval per
`docs/AI_OPERATING_CONTRACT.md` §3:

> Only `SAFE_DELETE_CANDIDATE` plus explicit user approval and an exact literal
> path may become a deletion operation.

`IGNORED != DELETE`, `UNTRACKED != DELETE`, `GENERATED != DELETE`, and a
temporary-looking name is not evidence. Each row below therefore carries the
evidence that makes it a candidate, and the reason it is still a candidate
rather than a completed action.

Approve by quoting the group id and the exact paths you want removed.

---

## Group A — empty pytest scratch directories (local, ignored)

**Risk: none.** Ten directories, every one containing zero files.

```
output/.pytest-tmp-current-session
output/.pytest-tmp-fresh
output/.pytest-tmp-fresh2
output/.pytest-tmp-fresh3
output/.pytest-tmp-recovery
output/.pytest-tmp-retest
output/.pytest-tmp-review
output/.pytest-tmp-review-current
output/.pytest-tmp-review2
output/.pytest-tmp-verify
```

Evidence: each measured at `files=0`. All are matched by `.gitignore`
`.pytest-tmp-*/` and none is tracked.

**EXECUTED 2026-09-13: 8 of 10 removed.** These two could not be:

```
output/.pytest-tmp-fresh3            NOT REMOVED
output/.pytest-tmp-review-current    NOT REMOVED
```

**Why, measured rather than guessed.** Both directories deny access at the
directory itself, and the denial applies to more operations than first reported:

| Operation | Result on those two |
| --- | --- |
| `iterdir` / `os.listdir` / `os.scandir` | `PermissionError` WinError 5 |
| `os.rmdir` (no enumeration needed) | `PermissionError` WinError 5 |
| `shutil.rmtree` | `PermissionError` WinError 5 |
| `icacls <path>` to *read* the ACL | Access is denied |
| `Path.rglob("*")` | **succeeds and returns nothing** |

That last row is the one worth keeping: a tool built on `rglob` reports an empty
directory where a tool built on `scandir` reports an error. The first version of
the deletion script used `rglob` and printed `files=0, enumerable=True` for
directories it could not read — it was corrected to strict enumeration before
anything was deleted, and the manifest records those two as `enumerable: false`
with an unknown file count rather than a zero.

**What was not attempted, and then was.** Removing these needs an ownership reset —
`takeown /f <path>` followed by `icacls <path> /reset` — so it was reported as a
blocker and the owner approved it as a separate, exactly-scoped step. It was then
attempted and **failed, for a reason outside this session's control**:

```
takeown /f <path> /a        exit 1  "The current logged on user does not have
                                     administrative privileges."
icacls  <path> /reset       exit 5  "Access is denied."
```

The session has no administrative privileges, so ownership cannot be taken and the
ACL cannot be reset. No workaround was attempted — `runas`, a scheduled task, or a
service each widen the scope beyond the approved literal-path deletion, and
`docs/AI_OPERATING_CONTRACT.md` §4 says to stop and report when the platform
blocks an operation rather than widen it.

**To finish this, run these in an elevated (Administrator) shell from the repository
root:**

```powershell
takeown /f output\.pytest-tmp-fresh3 /a
icacls  output\.pytest-tmp-fresh3 /reset
rmdir   output\.pytest-tmp-fresh3
takeown /f output\.pytest-tmp-review-current /a
icacls  output\.pytest-tmp-review-current /reset
rmdir   output\.pytest-tmp-review-current
```

**One thing that remains genuinely unknown: whether these two directories are
empty.** The earlier `files=0` reading came from an `rglob` that returns nothing
for a denied directory, so it was never evidence; `os.rmdir` failing with
`WinError 5` rather than "directory not empty" means the emptiness was never
established one way or the other. The deletion script's diagnostic — `takeown`
exits 0 but the directory survives, implying content inside — could not be applied
either, because `takeown` failed for a privilege reason before touching anything.
Treat their contents as unmeasured.

**Second reason to finish it.** An agent doing an unrelated onboarding task could
not complete a repository-wide search because a glob raised `os error 5` on these
two paths; it had to restrict its scan to `docs/` and `scripts/`. So they are not
inert leftovers — they obstruct tooling, and only an elevated step removes them.

Outcome and per-path state: `.local-evidence/cleanup-analysis/deleted-pytest-scratch-20260913.json`.

---

## Group B — noncanonical replay probe output (local, untracked)

**Risk: low, but these are evidence of an unfinished investigation.**

**EXECUTED 2026-09-13.** The owner approved deleting the four `rerun-probe*`
directories and the empty `rerun-probe2/`, and it was done. Remaining:

```
output/rerun-canonical-pandas3-20260912/  10 files  3.01 MB   KEPT
```

Deleted, by exact literal path, under the §4 requirements:

| Path | Files | Size |
| --- | ---: | ---: |
| `output/rerun-probe/` | 8 | 1.51 MB |
| `output/rerun-probe2/` | 0 (empty) | 0.00 MB |
| `output/rerun-probe3/` | 6 | 0.76 MB |
| `output/rerun-probe4/` | 6 | 0.76 MB |
| `output/rerun-probe5/` | 6 | 0.76 MB |
| **Total** | **26** | **3.78 MB** |

Recorded before deletion, because these directories are **untracked and not
gitignored** — there is no git history to restore them from, so the deletion is
permanent: every file was hashed (SHA-256) into
`.local-evidence/cleanup-analysis/deleted-rerun-probes-20260913.json`, and the
literal-path allowlist, the dependency scan and the deletion itself are in
`.local-evidence/cleanup-analysis/delete_rerun_probes.py` (dry-run by default).

**Honest limitation:** the manifest is local evidence, not tracked, so a fresh
clone cannot verify these hashes and the content itself is gone. Anyone needing
the deleted probes back must reproduce them; the probe definitions are in the
2026-09-12 session record, not in this table.

`rerun-canonical-pandas3-20260912/` is the more valuable group and was kept: it
is the pandas 3.0.5 run whose outcome the session document relies on. The four
`rerun-probe*` directories were intermediate probes with no recorded conclusion,
which is why they were the ones approved for removal.

---

## Group C — retired reproduction worktrees (local, ~4.96 GB)

```
.worktrees/evidence-commit-repro-20260912   HEAD 6a5c52e (detached)  2478.1 MB
.worktrees/gen-commit-repro-20260912        HEAD f215603 (detached)  2483.2 MB
```

Evidence: both are scratch worktrees created for the reproduction attempt.
`docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` §10 states they "are scratch and
disposable". Neither is on a branch, and both need no `git branch` recovery: the
commits they hold (`6a5c52e`, `f215603`) are reachable from `origin/main` and
`origin/feat/level-a-canonical-replay` respectively, so nothing becomes
unreachable. Most of the size is a hardlink to `data/market.db`.

Blocking question: none technical. Confirm you are done with the reproduction
attempt before removing, because recreating them means re-provisioning
`data/market.db` again.

Command that would be used, per worktree and per the repository rule against
wildcards:

```
git worktree remove .worktrees/evidence-commit-repro-20260912
git worktree remove .worktrees/gen-commit-repro-20260912
```

**Not** a candidate: `.worktrees/replay-latency-fix-20260912`. It holds
**7 uncommitted paths** carrying the `_pause_hook` and `risk_bar` performance
fixes, on a branch that is `0` commits ahead of `main`. That work exists only in
that working tree. Verified 2026-09-12.

---

## Group D — worktree following the cleanup branch (local)

```
.worktrees/docs-truth-map-20260912   HEAD 826e704 [codex/docs-truth-map-20260912]  8.9 MB
```

Evidence: its branch is fully merged into `main` and carries no commits beyond
it. It became the working area for this cleanup pass and is no longer needed.

Blocking question: confirm this cleanup pass is finished and committed.

---

## Group E — one tracked empty file

```
analysis/dashboard_stdout.log   0 bytes
```

Evidence: the **only** zero-byte tracked file in the repository, and the only
survivor of the eight zero-byte logs that `docs/REPOSITORY_CLEANUP_AUDIT.md`
classified `DELETE_CANDIDATE` on 2026-08-29. It is a captured stdout stream with
no content.

Blocking question: is a tracked empty log file intentional? It is referenced by
nothing. The 30 other tracked `output/*.log` and `*.err` files are **not**
candidates — they have content and were kept as research records.

---

## Group F — uncollected Git objects (local, ~41 MB)

```
loose objects:  count 2597, size 41.22 MiB
packs:          6, size 903.77 KiB
prune-packable: 12
garbage:        2  (.git/objects/50/tmp_obj_ejpRyc, .git/objects/8e/tmp_obj_epdvej, 4.58 KiB)
```

Evidence: `git count-objects -vH`, 2026-09-12. The repository was never
garbage-collected, so ~41 MB of loose objects sit beside a 0.9 MB pack.

Blocking question: `git gc` is explicitly listed as a destructive operation in
`docs/AI_OPERATING_CONTRACT.md` §4 and is **not** covered by the approval for
this pass. It is also low-value: 41 MB, no correctness benefit, and a small
theoretical risk of disturbing `prune-packable` state.

Recommendation: **defer.** Not worth the risk on an evidence-bearing repository.

---

## Group G — the three unmapped gitlinks (now identified, still not removable)

Full evidence in `docs/PROVENANCE_INVESTIGATIONS_20260912.md` §1. Summary of
what was established after this list was first written:

| Gitlink | SHA | What it is | Upstream | Upstream licence |
| --- | --- | --- | --- | --- |
| `repo_classic_grid` | `f3954d21…` | TypeScript grid bot (Extended / RISEx / Decibel / N1 / Phoenix) | `github.com/beibei030/classic-grid` | MIT |
| `tmp_bls` | `ac358c9c…` | QuantConnect LEAN `BLSEconomicSurveys` data source | `github.com/QuantConnect/Lean.DataSource.BLS` | **none declared** |
| `tmp_cpi_schedule` | `ad97494a…` | JS pipeline: BLS CPI schedules → CSV → R2 | `github.com/aerokam/cpi-schedule` | **none** |

Three facts changed the disposition:

1. **Their commit objects do not exist in this repository's object database.**
   `git cat-file -t <sha>` fails for all three, so this repository cannot
   restore their content from its own history. Recoverability depends entirely
   on those public upstreams staying available.
2. **The directories are populated in the main workspace**, each a shallow
   clone with its own `.git` whose `HEAD` equals the recorded SHA and whose tree
   is clean. They are empty only inside linked worktrees — which is why the
   earlier audit called them empty.
3. **Removing any of them fails `scripts/repo_guard.py`**, which lists all three
   in `EXPECTED_GITLINKS` and requires mode `160000`. Removal is therefore a
   separately reviewed task that updates the guard, never a cleanup side effect.

| Gitlink | Disposition | Reason |
| --- | --- | --- |
| `repo_classic_grid` | `NEEDS_USER_INPUT` | Re-obtainable byte-exactly from a public MIT upstream, but `docs/SYSTEM_OVERVIEW.md` and `WEEKEND_GRID_REPORT.md` treat it as the documented strategy-reference implementation. Only the owner can say whether that reference is still wanted. |
| `tmp_bls` | `KEEP_UNKNOWN` | Redundancy unproven, and the upstream declares no licence, so re-obtaining it may not be legally equivalent. |
| `tmp_cpi_schedule` | `KEEP_UNKNOWN` | Same shape; unlicensed upstream, and CPI release timing plausibly relates to macro scheduling work. |

**No action taken.** Separately worth knowing: because the gitlink objects are
absent locally, a fresh `git clone` of this repository yields three empty
directories with no in-repository way to populate them.

## Explicitly NOT deletion candidates

Listed so that a future pass does not "discover" them:

| Surface | Why it stays |
| --- | --- |
| `artifacts/replay/**` (13 files) | Canonical evidence, byte-verified this pass |
| `data/market.db` (2.58 GB) | Local authoritative input; SHA-256 and size verified |
| `output/replay_run_1.json`, `output/replay_run_2.json` | Byte-identical copies of the historical accepted report, referenced by its manifest |
| `output/live_engine_replay_report.json` | Tracked runtime-path exception; protected from restore/delete/overwrite |
| `output/eth_semantic_history.csv` | Tracked and read by `live_trading/signals.py` at runtime |
| `output/live_models/` (196 files, 75.8 MB) | `KEEP_LOCAL` — expensive to regenerate |
| `output/dataset_cache/` (10 files) | `KEEP_LOCAL` — derived cache; the two manifest-bound pickles `BTCUSDT.pkl` and `SOLUSDT.pkl` were located byte-exactly in this pass |
| `output/baseline-cache-canonical/` | Snapshot of the two manifest-bound canonical pickles, taken so the replay baseline could run without mutating the live cache |
| `output/tmp-scripts/` (43 files) | Prior audit called it a candidate; it is ignored scratch and its provenance is unresolved, so it stays |
| `docs/sodex/**` (7 files) | Vendored upstream API reference used by the SODEX client |
| `repo_grid_fleet/` (129 files) | Ownership, licence and version now resolved (MIT; pinned to upstream `7e7668b2`, see `NOTICE`), but it is vendored third-party reference material with no inbound dependency from this repository's code, so it remains not removable without a decision |
| `repo_classic_grid`, `tmp_bls`, `tmp_cpi_schedule` | See Group G — identified but not removable |
| `scripts/grid_engine_variants.py`, `scripts/grid_reactive.py` | Appeared unreferenced in an intermediate analysis; they are imported by 33 and 11 current-surface scripts respectively, including the manifest-bound `backtest_calm_ml.py` |
| 18 local branches | All carry unique content relative to `main`; of the 14 `origin/phase3/*` branches, 12 are already merged into `main` and 2 are `UNVERIFIED` research (see `docs/DECISIONS.md` E4) |
| Local credential files | Excluded from the repository by `.gitignore`; only empty templates are tracked. |
| `.local-evidence/**` | Local evidence storage, `PROTECT_LOCAL` |

---

## Executed on 2026-09-13

Approved by the user ("clean it up"), scoped to scratch worktrees and temporary
run output. Script: `.local-evidence/cleanup-analysis/cleanup_scratch.py`
(supports `--plan`). Every removal is listed here.

### Worktrees removed — `.worktrees/` is now empty

| Worktree | Why it was safe |
| --- | --- |
| `ab-prefix-both`, `ab-prefix-eth`, `ab-gen-f215603` | A/B experiment trees. Experiment concluded; the conclusion is recorded in `docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md`, and all three commits remain reachable from `origin`. |
| `evidence-commit-repro-20260912`, `gen-commit-repro-20260912` | Old reproduction trees. Their commits `6a5c52e` and `f215603` are reachable from `origin/main` and `origin/feat/level-a-canonical-replay`, so nothing became unreachable. |
| `replay-latency-fix-20260912` | **Verified before removal:** all three modified files (`engine.py`, `historical_data.py`, `replay_engine.py`) are now byte-identical to `main`, because the fix landed in `66d1c5c`. It previously held the only copy of that work. |
| `docs-truth-map-20260912` | A superseded attempt at this same reorganisation, holding 119 uncommitted paths. **Content preserved first** — see below. |

Preserved at `.local-evidence/preserved-docs-truth-map-20260912/`:
`DOCUMENT_STATUS.md` (the abandoned status document verbatim),
`abandoned-attempt.diff` (its full 216 KB diff against HEAD), and a README
explaining what was superseded and why. Notably, that attempt included
machine-readable registries — a document registry and a *script* registry — plus
a coverage test, a stronger completeness design than the landed approach. The
document half of that idea was subsequently implemented as
`docs/document_status.json` + `tools/build_document_status.py --check`; the
script half remains unimplemented, and is recorded as such in
`docs/DOCUMENTATION_TRUTH_MAP.md` §G.

### Temporary output directories

Eight listed for removal; **all eight were already absent** (removed earlier
during the investigation): `probe-1day`, `probe-1day-fixed`,
`probe-3day-emptycache`, `probe-period-profile`, `test-empty-cache`,
`perf-check`, `perf-check2`, `rate-check`.

### Group B replay probes (second approval)

Approved separately and executed on 2026-09-13: 26 files / 3.78 MB across
`output/rerun-probe/`, `output/rerun-probe2/`, `output/rerun-probe3/`,
`output/rerun-probe4/` and `output/rerun-probe5/`. See the Group B section above
for the per-path table, the manifest, and the limitation that the hashes arelocal evidence only.

`output/rerun-canonical-pandas3-20260912/` was **kept**, as recommended: it is
the pandas 3.0.5 run the session record depends on.

### Group A pytest scratch directories (third approval)

Approved and executed on 2026-09-13: **8 of the 10 removed, 2 blocked.**

```
removed:  .pytest-tmp-current-session  .pytest-tmp-fresh    .pytest-tmp-fresh2
          .pytest-tmp-recovery         .pytest-tmp-retest   .pytest-tmp-review
          .pytest-tmp-review2          .pytest-tmp-verify
blocked:  .pytest-tmp-fresh3           .pytest-tmp-review-current
```

All ten were gitignored, so nothing tracked changed. The two blocked directories
deny listing, removal and ACL inspection at the directory itself. The owner then
approved the elevated step, which was attempted and failed because **this session
has no administrative privileges** (`takeown` exit 1, `icacls` exit 5). An
Administrator shell finishes it; the exact commands and the reason are in the
Group A section. Their contents are **unmeasured** — the earlier "0 files" came
from an `rglob` that returns nothing for a denied directory.

### Evidence preserved before removal

`.local-evidence/cleanup-analysis/baseline_evidence_archive.json` captures, for
all seven run directories, the exact command, commit, window, duration, input
hashes, report hash, and the headline metrics — so the documents that cite those
numbers stay traceable even if the run directories are later removed.

### Retained

`output/baseline-runs/` (7 run directories, **713 MB**) was **kept**, not
deleted. The documents cite those numbers and the full reports are the primary
evidence. If space is wanted later, the three full-period A/B runs are
metric-identical and two of them could go — but that is a separate decision, and
nothing here recommends it yet.

**Decision recorded 2026-09-13: keep it.** The owner was offered the thinning
option (including a "report the identical groups first" variant) and chose to
leave all 713 MB in place. The trades this considers are named here so the
question is not silently reopened: disk space against the primary evidence for
numbers several documents quote. Do not thin it without a new decision.

### Verified after cleanup

- `git worktree list` shows only the main workspace.
- `python scripts/repo_guard.py preflight` → all `PASS`.
- `data/market.db` identity still matches the frozen Phase 2 SHA-256 and size.
