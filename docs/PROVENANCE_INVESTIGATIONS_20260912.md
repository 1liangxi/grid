# Provenance Investigations — 2026-09-12

Follow-up to `docs/CLEANUP_PASS_20260912.md`. That pass reorganised the
repository but left three surfaces unresolved on purpose. This document records
the investigation of those surfaces, plus one correction to an earlier claim in
this session.

Read-only: nothing here moved, deleted, or staged anything.

## 1. The three unmapped gitlinks — now identified

`repo_classic_grid`, `tmp_bls` and `tmp_cpi_schedule` were classified `UNKNOWN`
with no `.gitmodules` mapping. They are now identified:

| Gitlink | Recorded SHA | What it is | Upstream (public) | Upstream licence |
| --- | --- | --- | --- | --- |
| `repo_classic_grid` | `f3954d21…` | TypeScript grid bot; adapters for Extended / RISEx / Decibel / N1 / Phoenix | `github.com/beibei030/classic-grid` | MIT |
| `tmp_bls` | `ac358c9c…` | QuantConnect LEAN data source `BLSEconomicSurveys` (CPI/CES/PPI/JOLTS with release timestamps) | `github.com/QuantConnect/Lean.DataSource.BLS` | **none declared** |
| `tmp_cpi_schedule` | `ad97494a…` | JS pipeline: BLS CPI release schedules → CSV → Cloudflare R2 | `github.com/aerokam/cpi-schedule` | **none** (package.json says ISC) |

### Proven facts

- **None of the three commit objects exists in this repository's object
  database.** `git cat-file -t <sha>` fails for all three. This repository
  cannot restore their content from its own history.
- In the **main workspace** all three directories are **populated** with their
  own `.git` directories, each a shallow clone whose `HEAD` equals the recorded
  gitlink SHA exactly, each with a clean working tree.
- In **linked worktrees** the same three paths exist but are **empty**. This is
  why the earlier audit described them as empty; its claim reproduces in a
  worktree, not in the main workspace.
- There is no `.gitmodules` anywhere, and no `.git/modules`. These were placed
  by hand, not created by `git submodule update`.
- All three were introduced by `e80c45f` (2026-08-28, "security: sanitized BTC
  grid trading snapshot"), the sole root commit of all refs.

### Consequence for removal

`scripts/repo_guard.py` lists all three in `EXPECTED_GITLINKS` and requires mode
`160000`. Removing any gitlink therefore **fails the repository guard** unless
that guard is updated in the same, separately reviewed change. Removal is not a
cleanup side effect.

### Disposition — superseded 2026-09-13

The owner confirmed on 2026-09-13 that these are reference material from earlier
work, unrelated to the project, and approved **removing them from the repository
while keeping the content**. That was executed:

| Gitlink | Action |
| --- | --- |
| `repo_classic_grid` | Gitlink dropped; content moved to `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-unrelated-reference/repo_classic_grid/` |
| `tmp_bls` | Gitlink dropped; content moved to `.../tmp_bls/` |
| `tmp_cpi_schedule` | Gitlink dropped; content moved to `.../tmp_cpi_schedule/` |

Nothing was deleted. The destination `README.md` records each recorded SHA, its
upstream URL, and its upstream licence status. `scripts/repo_guard.py`'s
`EXPECTED_GITLINKS` was set to the empty set in the same change — otherwise the
guard's own gitlink check would fail — and `scripts/test_repo_guard.py` now
asserts the set stays empty so the removal cannot be silently reversed.

Two things worth recording from this:

- **Owner statement vs documentation.** `docs/SYSTEM_OVERVIEW.md:19` described
  `repo_classic_grid` as a reference implementation used to compare strategy
  semantics, which is stronger than "unrelated reference". The owner was shown
  that discrepancy and confirmed the removal anyway. The mention was kept,
  because those documents are historical records of the tree as it was.
- **A real bug was found while doing this.** With `EXPECTED_GITLINKS` empty,
  `gitlink_modes()` ran `git ls-tree HEAD --` with no pathspec after `--`, which
  lists the **entire tree** instead of nothing. It would have returned hundreds
  of unrelated modes. The empty case now returns `{}` explicitly, and
  `test_gitlink_modes_query_is_safe_when_nothing_is_expected` pins it.

The table above remains as the record of what was identified before the removal.

## 2. `weekend_grid_bot/` — the earlier "unreferenced" count was wrong

The first classification listed 22 `weekend_grid_bot/` files with no path
citation. That count came from the same citation-based scan used for `scripts/`,
and on closer inspection it was **misleading rather than wrong**: it measured
documentation citations, not whether code runs.

A reachability analysis answers the real question. Starting from the whole
repository's real roots (CI-invoked modules, `__main__` blocks, test modules,
`conftest.py`, and standalone runnable scripts), **474 of 484 tracked Python
files are reachable**. Only ten are not, and nine of those are inside
`scripts/archive/`.

Verdict: there is **no dead-code problem in `weekend_grid_bot/`** worth acting
on. Its modules are imported by `analysis/`, `live_trading/` and their tests.

## 3. Correction: two modules that looked dead are load-bearing

`scripts/grid_engine_variants.py` and `scripts/grid_reactive.py` appeared
unreachable in an intermediate version of this analysis. **They are not dead.**

| Module | Imported by, on the current surface |
| --- | ---: |
| `scripts/grid_engine_variants.py` | 33 files |
| `scripts/grid_reactive.py` | 11 files |

Critically, `grid_engine_variants` is imported by
`scripts/backtest_calm_ml.py`, which the Level A canonical manifest binds. These
two modules are therefore canonical-dependency code. They remain on the current
surface and `scripts/check_doc_truth.py` now guards them explicitly.

## 4. Four analysis bugs found in this repository's own tooling

Every one of these produced a confident **false** result before it was caught,
and all four have the same shape: a pattern that silently matches nothing, or a
graph that silently omits edges.

| # | Bug | Effect if trusted |
| --- | --- | --- |
| 1 | Import regex anchored with `re.M` `^` while the tree materialises CRLF | Every file looked import-free |
| 2 | Only the first dotted component resolved (`import a.b` → `a`) | Package modules looked unreferenced |
| 3 | Relative imports (`from .data_guard import X`) did not match at all | `data_guard.py`, `dashboard.py`, `logger.py` looked dead |
| 4 | Comma-separated `from pkg import a, b, c` yielded only `a` | `analysis/ai.py`, `events.py`, `review.py`, `sodex_stats.py`, `config_preview.py` looked dead |

Bug 4 was the trigger to stop hand-rolling patterns and parse with Python's
`ast` module instead. The final reachability analysis reports **0 parse errors**
over all 484 Python files.

There is also a modelling bug, not a pattern bug: the first reachability pass
did not treat standalone runnable scripts as roots. In this repository most
research scripts are executed directly (`python scripts/<name>.py`) and import
sibling helper modules after a `sys.path` injection, so they are never imported
themselves. Omitting that root class is what made the canonical-bound
`grid_engine_variants` look dead.

**The general lesson, now encoded in `scripts/check_doc_truth.py`:** a static
"no references found" result is necessary but not sufficient. Any future
cleanup must check dynamic and sibling imports, not just a citation count.

## 5. `docs/sodex/` — resolved, no change

Seven vendored upstream SODEX API reference files carry 78 links that do not
resolve, because they are **site-absolute** (`/documentation/trading-api/...`)
pointing at SODEX's own documentation site. `scripts/check_doc_truth.py`
deliberately skips site-absolute targets rather than reporting them, and that
decision is documented in the checker itself so the exemption is visible rather
than accidental.

Decision: **keep as vendored reference, no snapshotting.** The `weekend_grid_bot`
SODEX client depends on the endpoints these files describe, and the files are
already the local copy. Rewriting upstream links would falsify the vendored
material; a separate snapshot would add maintenance surface without adding
information.

## 5b. `repo_grid_fleet/` — ownership and licence RESOLVED

Previously `UNKNOWN` with "ownership and licence review outstanding". That is now
settled from the snapshot's own contents:

| | |
| --- | --- |
| Upstream | `https://github.com/beibei030/grid-fleet` |
| Licence | **MIT License, Copyright (c) 2026 beibei030** |
| Evidence | `repo_grid_fleet/grid-fleet-main/LICENSE` and `.../docs/OPEN_SOURCE.md` |
| Files | 129, all tracked |

It is a **plain vendored copy**, not a gitlink: there is no `.git` inside it, no
`.gitmodules`, and no 40-hex commit sha anywhere in the snapshot.

**The commit is now pinned (2026-09-13).** The snapshot contains no SHA, but its
content is its own identifier: hashing each vendored file as a Git blob
(`sha1("blob <len>\0" + bytes)`) and comparing against the upstream API found an
exact match at

> `7e7668b2271d8cd4807c047e590c06c1110d64a3` — 2026-06-26,
> "Remove runtime screenshot preview section"

All **129 of 129** files match, with no file present upstream and absent here.

Two things about how that was established are worth keeping, because both were
near-misses:

- It is **not** the `v1.0.0` release tag (`50e1a786`), from which **26** files
  differ. The first hypothesis was that a vendored June snapshot would be the
  June release; it is not, and the two screenshots under `docs/assets/` that
  `v1.0.0` ships are exactly what the pinned commit removed.
- The method is **self-validating**: 103 files already matched `v1.0.0` before
  the correct commit was found, which proves the hashing is sound rather than
  trivially reporting "no match". A check that only ever says "different" proves
  nothing.

Three consequences were acted on:

1. **Attribution gap fixed.** The root `NOTICE` disclosed Apache ECharts but not
   this snapshot, and the third-party notice test only covered ECharts, so
   nothing caught it. `NOTICE` now discloses it, states that it is a vendored
   copy rather than the repository's own source, states that it is not authority
   for this repository's strategy or research state, and records the pinned
   commit. The notice test grew from 2 checks to 8.
2. **Authority classification.** Its 9 registered documents are
   `UNVERIFIED_EXTERNAL_REFERENCE` in `docs/document_status.json`, never
   repository authority.
3. **Provenance closed.** No tracked file outside `repo_grid_fleet/` and the
   governance documents refers to the snapshot — no code imports it — so it is
   now a self-contained third-party reference with a known identity rather than
   an unresolved surface.

## 6. Still open

- `live_trading/tests/__init__.py` is the only non-archive Python file with no
  inbound reference. It is an empty package marker that pytest loads by
  convention; `KEEP`, not a candidate.
- Nine unreachable Python files remain inside `scripts/archive/`. They are
  already archived lineage material; no further action is proposed.
- The canonical-reproduction question is answered separately in
  `docs/BASELINE_MEASUREMENT_20260912.md`.
- The dependency files `requirements-dev.lock.txt` / `requirements-live.lock.txt`
  and the CI wiring for the drift check landed in commit `35c20de`.
