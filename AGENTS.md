# Repository AI Constitution

A crypto trading system for SODEX. **It began as a weekend grid bot and grew
into an integrated grid + trend system**; the repository still carries both
generations of that history.

- `weekend_grid_bot/` — the **origin codebase**. The standalone weekend grid bot
  (entry point `python -m weekend_grid_bot.bot`, config in the tracked
  `settings.env`) is still runnable but **nothing schedules or launches it**.
  The package is nevertheless load-bearing: `live_trading/` imports its SODEX
  exchange client, grid construction and quantisation, config loader, and
  process lock from it. This is the single most misread surface in the
  repository — do not treat it as dead, and do not treat it as the running
  system.
- `live_trading/` — the **current integrated engine**: grid plus trend legs,
  allocator, execution layer, replay harness, live/dry-run controller. This is
  where current strategy work happens.
- `analysis/` — read-oriented dashboard and event statistics.
- `tools/`, `scripts/` — the Phase 2/3 research, experiment, provenance, and
  evidence framework, plus the repository guard.

Two facts explain most of the rules below:

1. **Local state is irreplaceable.** `data/market.db` is a 2.4 GB local market
   input that is gitignored, is not distributed with the repository, and has no
   published rebuild recipe. Several `output/` artifacts are likewise local-only.
   A fresh clone cannot run a replay.
2. **The documentation is large and part of it is stale by its own admission.**
   Do not assume a document is current because of its title or age. The
   [documentation truth map](docs/DOCUMENTATION_TRUTH_MAP.md) records how far
   each document's claims have actually been verified. A full audit found that
   the repository's own flagship baseline **cannot be reproduced** — see
   [why](docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).

## Reading order

### Always, before acting

1. `docs/AGENT_HANDOFF.md` — what recently changed, what is already settled, and
   what would waste your time.
2. `docs/README.md` — index and routing.
3. `docs/CURRENT_AUTHORITY.md` — authority order; resolves conflicts.
4. `docs/AI_OPERATING_CONTRACT.md` — the full operating rules. This file
   summarises the boundary; that file is the authority.
5. `docs/DECISIONS.md` — **why things are the way they are.** The choices that
   are not visible in the code: what is dormant, what was deliberately removed,
   what was sanitized out of history. Check here before assuming something odd
   is an oversight.

### Before making a claim about evidence, performance, or provenance

6. `docs/DOCUMENTATION_TRUTH_MAP.md` — **read before quoting any document.**
7. `docs/CURRENT_STATE_INVENTORY.md` — measured counts, machine-checked.
8. `docs/research_evidence_index.json` — machine-readable evidence identities.
9. `docs/research_findings_ledger.json` — **what has already been concluded, and
   what has already been refuted.** Read this before designing an experiment: it
   is the difference between one experiment and the same experiment twice.

### By task

| If you are going to… | Also read |
| --- | --- |
| **do any research task, or hand one off** | **`docs/RESEARCH_TASK_PLAYBOOK.md`** — the end-to-end flow, what enforces each step, and what you must leave behind |
| run a strategy experiment, backtest, candidate comparison, or make a performance claim | `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`, `docs/CANONICAL_EXPERIMENT_PROTOCOL.md`, `docs/RESEARCH_SELECTION_GOVERNANCE.md` |
| touch or cite replay evidence | `docs/REPLAY_REPRODUCIBILITY.md`, `docs/EXECUTION_REPLAY_SPEC.md`, `docs/PHASE2D_BASELINE.md` |
| move, copy, or reason about local artifacts | `docs/LOCAL_ARTIFACT_STORAGE.md` |
| change or add any tracked document | this file's "Adding a document" section, and `docs/DOCUMENTATION_TRUTH_MAP.md` |
| change execution or order-handling code | `docs/EXECUTION_SAFETY.md` |
| edit any `scripts/backtest_*.py` | that file may be a **load-bearing import of the live engine** — read its header banner and `LIVE_SURFACE_IMPORTS` in `scripts/check_doc_truth.py` first; see `docs/AI_OPERATING_CONTRACT.md` §7 |

`docs/RESEARCH_EVIDENCE_STATUS_20260902.md` is historical evidence from
2026-09-02, not current status.

## Non-negotiable boundaries

Crossing one of these is unrecoverable or invalidates the work, and no task
convenience justifies it.

**Local state.** Do not mutate `data/market.db` or the local authoritative market
inputs. Do not delete, restore, overwrite, or regenerate canonical replay
evidence under `artifacts/replay/**`, or the identities it is bound to. Do not
print, copy into Git, or commit secret-bearing local configuration
(`live_config.json`, any `.env`).

**Destructive operations.** Never use `git clean`, `git reset --hard`,
`git restore`, broad checkout, or stash to tidy anything. Do not delete branches
or worktrees, merge, or overwrite canonical evidence without explicit approval.
Wildcard cleanup is never permitted. Destructive work requires a documented
classification, an exact literal-path allowlist, a dependency scan, and explicit
user approval for that task — see `docs/AI_OPERATING_CONTRACT.md` §4.

**Deletion evidence.** Only `SAFE_DELETE_CANDIDATE` plus explicit user approval
and an exact literal path may become a deletion operation. `UNKNOWN`, `IGNORED`,
`UNTRACKED`, and `GENERATED` are not deletion evidence, and neither is a
temporary-looking name or a numbered suffix. `UNKNOWN` is not `IGNORE` either.

**Worktree hygiene.** Do normal development in a dedicated Git worktree under
`<repo-root>/.worktrees/<task>`, not in the long-term main workspace.

**External systems.** Do not connect to an exchange, place an order, start live
trading, rotate a credential, or contact an external service unless the user has
explicitly authorized that exact operation for the current task. Never use a live
account to validate a code change.

**Provenance.** Every experiment needs provenance before it can be called
evidence. A completed experiment is not automatically promotion evidence. A
reused historical window does not become out-of-sample because a later run is
called validation.

## Working defaults

These are defaults, not boundaries. State the deviation and proceed when the
current question calls for it; the user's instruction for the current task takes
precedence over any of them.

- Strategy research is the default priority. Do not open audit, infrastructure,
  or forward-validation detours unless asked, or unless something genuinely
  blocks strategy work.
- Prefer the minimum tests and replays that answer the current question. But
  **re-running a documented reproduction is verification, not a repeated audit**
  — do it before relying on any frozen baseline. An artifact whose provenance
  *looks* complete can still be unreproducible; only a re-run proves otherwise.
- Take one bounded step at a time; avoid speculative chains.
- Keep communication execution-focused.

**Not currently running, so do not assume it is:** forward/prospective
observation. The protocol and code exist, but no CI job, cron entry or resident
process launches them, so no forward evidence is accumulating. Do not describe it
as a running background track. The owner's computer is not assumed to be
continuously powered on.

**Local state is the record of what actually ran.** The repository has been
changed many times, and the owner may not be able to state its current runtime
state from memory. Prefer measuring over asking:

- real orders are gated by `run_live.py:55-59`, which requires **both** `--live`
  and `runtime.live_confirm = true`; the current `live_config.json` has
  `dry_run = True` and `live_confirm = False`, so this machine cannot trade;
- `output/logs/live_events.jsonl` is **replay output written to a live-named
  path**, not live operation — check the wall-clock-versus-simulated-time skew
  before drawing conclusions from it;
- that log is also the only record of what failed at runtime. Read it rather
  than counting it. See `docs/DECISIONS.md` §"Evidence of past activity".

## Adding a document

Every tracked document must be classified, and this is **enforced in CI**:

```bash
python tools/build_document_status.py --init      # regenerate the registry
python tools/build_document_status.py --check     # what CI runs
python tools/build_document_status.py --coverage  # how much was actually judged
```

`docs/document_status.json` answers one question per document: *may this be used
for current decisions?* A document the rules cannot classify is written as
`UNCLASSIFIED`, and `--check` fails until a human assigns a real status in
`tools/build_document_status.py`. This is deliberate: a new document must not be
able to quietly become authority, and must not be able to be left unclassified
either.

**A status is not a content review.** `--check` proves a classification exists,
not that it is correct — it does not read the documents. `--coverage` reports how
many entries were assigned individually versus derived from a path rule, and the
rule-derived ones say only *where a document is filed*. Do not cite a status as
evidence that a document's claims were verified; see
`docs/AI_OPERATING_CONTRACT.md` §7.

## Before you commit

```bash
git diff --check                              # whitespace and conflict markers
python scripts/repo_guard.py preflight        # repository boundaries
python scripts/run_test_suite.py              # canonical suite
python scripts/check_doc_truth.py             # documentation links and drift
python tools/build_document_status.py --check # every document classified
python tools/build_research_artifact_ledger.py --check  # every script dispositioned
python tools/build_findings_ledger.py --check # every findings doc has a conclusion
```

All of these run in CI (`.github/workflows/repo-guard.yml`). A failure is a stop
condition, not a reason to weaken the check. For documentation changes the guard
is explicit: fix the document or fix the registry, and do not add a path to an
exemption list to make a check pass.

**Do not tier these by what your change "can" affect.** CI runs all of them on
every push, so skipping one locally does not save the cost — it moves the failure
to a place where it is harder to fix. The whole local checklist takes well under a
minute.

## Finishing a research task

Four gates exist because this repository's clutter was produced by *finished* work
that never recorded what became of it — and because a conclusion that is only in a
dated document is a conclusion the next agent has to re-derive. Treat them as part
of the task, not as paperwork after it.

| Gate | Catches | Where |
| --- | --- | --- |
| `repo_guard.py preflight` → `local_scratch_surface` | untracked **and not ignored** local paths: the probe, rerun and pytest-tmp directories that accumulated here | local only (a clone has none) |
| `repo_guard.py preflight` → `main_workspace_detection` | changes to the strategy/execution surface made in the long-term main workspace, where they mix with irreplaceable local state | local only |
| `build_research_artifact_ledger.py --check` | a new hand-written script under `scripts/` or `tools/` with no recorded fate | CI |
| `build_findings_ledger.py --check` | a findings document (`*FINDINGS*` or `STRATEGY_RESEARCH_<date>`) with no conclusion recorded in `docs/research_findings_ledger.json` | CI |

The first two can only fail on a machine that has the state, which is the point:
`git status` showed every one of those directories, every session, and they
accumulated anyway because nothing treated their presence as a problem.

**The end-to-end flow, including what enforces each step and what to leave behind,
is `docs/RESEARCH_TASK_PLAYBOOK.md`.** Start there for anything longer than a
one-line change.

When you add a script, ask **what becomes of it** and write the answer in
`docs/research_artifact_ledger.json`. `UNKNOWN` is a valid disposition — the rule
is that `UNKNOWN` is not `DELETE`, and an honest "nobody has examined this" beats
a guess. Silence is the one answer that is not allowed, because silence is what
dead and live artifacts look like from the outside.

When you reach a conclusion, add **one row** to
`docs/research_findings_ledger.json`: the question, the verdict, and the evidence.
The verdict that earns its keep is `REFUTED` — it is the only thing that stops the
next agent from spending a full experiment re-testing an idea that was already
shown not to hold. A row with no evidence is rejected, because a conclusion with
no evidence is an assertion. `--check` prints how many historical documents are
still unrowed, so the gap stays visible instead of looking complete.

The repository guard checks metadata, protected paths, canonical identities, and
local boundaries. It does not attempt to prove trading correctness, and no
strategy linter is implied by this file.

Read `docs/AI_OPERATING_CONTRACT.md` and
`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` for the complete operating rules.
