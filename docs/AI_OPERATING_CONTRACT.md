# AI Operating Contract

This document defines the repository operating boundary for AI-assisted work.
It supplements the current strategy, execution-safety, replay, reproducibility,
strategy-research, and local-artifact documents. It does not replace them.

## 1. Operating order

Before changing files, an agent must:

1. Read `docs/README.md` and the authoritative documents it identifies.
2. Read this contract and `docs/PHASE2D_BASELINE.md`.
3. For strategy research, experiments, backtests, candidate comparisons, or
   performance/evidence claims, read
   `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` and the current research
   evidence-status record.
4. Run `python scripts/repo_guard.py preflight`.
5. Work in a dedicated task worktree under `<repo-root>/.worktrees/<task>`.
6. State the intended scope and stop conditions before any destructive action.

The long-term main workspace is an evidence-bearing integration surface. It is
not a scratch directory. A clean main workspace is a property to verify, not a
reason to erase another workspace's historical state.

## 2. Authority and precedence

When sources disagree, use this order unless the user explicitly supplies a
narrower, newer decision:

1. Explicit user instruction for the current task.
2. The current strategy and execution/replay specifications.
3. The strategy research operating protocol for research methodology and
   evidence classification.
4. Canonical replay artifacts and their manifests.
5. This contract and the Phase 2 baseline.
6. Other active documentation.
7. Historical notes, experiments, and filenames.

An explicit user instruction controls the current task scope, but does not
implicitly waive destructive-operation approval requirements, secret
protections, canonical-evidence protections, provenance requirements, or
exact-path requirements. If a task must cross one of those normal boundaries,
the authorization must be explicit, narrow, and operation-specific. For
example, “cleanup this folder” does not authorize `git clean`, wildcard
deletion, or deletion of `UNKNOWN` content.

`docs/CURRENT_STRATEGY_SPEC.md`, `docs/EXECUTION_SAFETY.md`,
`docs/EXECUTION_REPLAY_SPEC.md`, `docs/REPLAY_REPRODUCIBILITY.md`, and
`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` are authoritative for their
respective subjects. No AI-generated note may silently become a competing
strategy or research-method authority.

## 3. Classification vocabulary

Use this forward governance vocabulary for future AI operations:

`TRACKED_PROJECT`, `PROTECT_LOCAL`, `KEEP_LOCAL`, `REBUILDABLE_KEEP`,
`SAFE_DELETE_CANDIDATE`, `HISTORICAL_LOCAL`, and `UNKNOWN`.

- `TRACKED_PROJECT` means frozen or current tracked repository project content.
- `PROTECT_LOCAL` means local authoritative input, evidence, secret-bearing
  configuration, or specifically protected historical state.
- `KEEP_LOCAL` means currently useful local operational or development state.
- `REBUILDABLE_KEEP` means regenerable state intentionally retained for
  practical reasons.
- `SAFE_DELETE_CANDIDATE` means path-specific evidence proves safe to remove,
  but deletion still requires explicit approval.
- `HISTORICAL_LOCAL` means noncanonical historical, research, or deployment
  material with retention value.
- `UNKNOWN` means there is insufficient provenance for mutation.

Only `SAFE_DELETE_CANDIDATE` plus explicit user approval and an exact literal
path may become a deletion operation.

The following are not deletion evidence by themselves:

- `UNKNOWN != DELETE`.
- `UNKNOWN != IGNORE`.
- `UNKNOWN != SAFE_DELETE_CANDIDATE`.
- `IGNORED != DELETE`.
- `UNTRACKED != DELETE`.
- `GENERATED != DELETE`.
- An old-looking name, a numbered suffix, or a temporary extension **or
  directory name**.

Older documents may contain historical classification labels. They remain
historical records; this section defines the forward operating vocabulary and
does not rewrite `PHASE2D_BASELINE` terminology.

## 4. Worktree and mutation policy

Normal development belongs in a dedicated task worktree under
`<repo-root>/.worktrees/<task>`. Before work starts, record the worktree path,
branch, base commit, and clean status. Use the repository guard to check the
main-workspace boundary.

**The boundary is enforced by kind of change, not by location.** The guard's
`main_workspace_detection` check fails when the long-term main workspace has
uncommitted changes to the **strategy and execution surface** —
`live_trading/**`, `weekend_grid_bot/**`, `analysis/**`, `live_config.json`,
`settings.env` — including their tests, because a test of the engine is part of
its contract. Documentation, tooling, script and governance edits are allowed
there and only warn. The rule is drawn this narrowly on purpose: a rule that
blocked every edit in the main workspace would be disobeyed rather than followed,
and the work that genuinely must not happen there is work that changes what the
system *does*, because that is what mixes with irreplaceable local state.

**Local state must be decided, not tolerated.** The guard's
`local_scratch_surface` check fails on any path that is untracked **and not
ignored** — the exact class that produced this repository's probe, rerun,
`tmp-scripts` and pytest-scratch directories. Ignored paths are exempt because
the ignore rules are a reviewed disposition for generated output. An unignored
untracked path has three legitimate exits and no fourth:

1. add it to `.gitignore`, if it is generated output;
2. remove it under the deletion rules above;
3. add it to `LOCAL_SCRATCH_ALLOWLIST` in `scripts/repo_guard.py` with a reason.

Leaving it undecided is a failure. This is deliberately stricter than the
previous advisory warning, which coexisted with all of the above accumulating
anyway: `git status` displayed every one of those directories in every session,
and their visibility changed nothing.

Read-only inventory is allowed in historical workspaces. It must not be turned
into cleanup by using `git clean`, `git reset --hard`, `git restore`, broad
checkout commands, stash, or wildcard deletion. These operations require a
separately reviewed task with explicit authorization for the exact operation.

Destructive actions require all of the following:

- a documented classification and reason;
- an exact literal-path allowlist;
- a dependency/reference scan;
- explicit user approval for that task;
- a reversible or recoverable plan where practical.

If a requested operation is blocked by the platform or by an unsafe unresolved
assumption, stop and report the blocker. Do not broaden the scope.

## 5. Protected evidence and local boundaries

The following require explicit protection:

- `artifacts/replay/**`, including accepted and Level A canonical evidence;
- `artifacts/replay/manifest.schema.json` and the manifest-producing tooling;
- `data/market.db`, which is a local authoritative market input;
- `live_config.json`, which is secret-bearing local configuration and must never
  be printed, copied into Git, or committed;
- `.local-evidence/**`, which is local evidence storage;
- `.worktrees/**`, which is task-worktree state;
- `output/replay_run_1.json` and `output/replay_run_2.json` while their retention
  remains under review;
- `output/live_engine_replay_report.json`, a historical non-authoritative
  snapshot with existing path assumptions;
- the local-only deployment archive and the unresolved gitlinks
  `repo_classic_grid`, `tmp_bls`, and `tmp_cpi_schedule`;
  **superseded 2026-09-13:** the owner confirmed these were unrelated reference
  material and approved removing them from the repository. Their gitlinks were
  dropped and their content moved — not deleted — to
  `<UNRELATED_REFERENCE_DIR>`. `EXPECTED_GITLINKS` in
  `scripts/repo_guard.py` is now empty. See
  `docs/PROVENANCE_INVESTIGATIONS_20260912.md` §1;
- `repo_grid_fleet/`, whose ownership, upstream and licence status were
  **resolved 2026-09-13**: MIT, `github.com/beibei030/grid-fleet`, disclosed in
  `NOTICE` and pinned to upstream commit `7e7668b2` (2026-06-26) by hashing every
  vendored file as a Git blob. It stays vendored and not authority, but it is no
  longer an unresolved provenance surface.

Phase 2 evidence records contain documented artifact byte identities:

- historical accepted report:
  `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`;
- Level A canonical report:
  `b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925`;
- Level A canonical manifest:
  `0049b879fb33f501d13339248991bda4f92a695ba428c84e8be914d086e83462`.

The repository guard separately enforces frozen raw Git blob identities:

- historical accepted report:
  `c01057fed7d0aa0324b5703edc896620a96dd24c7ff22aee01d59c7f3ec6f028`;
- Level A canonical report:
  `f796a8f3327632fd66d821d4b580ed527af0c3db7374666e1aa08b13db8fdac1`;
- Level A canonical manifest:
  `0049b879fb33f501d13339248991bda4f92a695ba428c84e8be914d086e83462`.

These identities must not be substituted for one another. Documented artifact
SHA-256 values come from the existing Phase 2 evidence record; frozen raw Git
blob SHA-256 values are used for cross-platform repository integrity checking.
Windows CRLF materialization may produce another working-tree raw SHA, which
is not a Git blob integrity identity. Conversely, a raw Git blob identity must
not be relabeled as the original artifact byte identity.

Canonical evidence must be compared using raw Git blob bytes from the `HEAD`
tree. Working-tree line-ending conversion, including `core.autocrlf=true`, must
not be treated as evidence that a canonical blob changed.

Known canonical identities are checked by `scripts/repo_guard.py`; agents must
not replace or regenerate them during ordinary cleanup or strategy work.

Ordinary repository checks also recognize explicitly approved noncanonical
market-input identities in [LOCAL_MARKET_INPUTS.json](LOCAL_MARKET_INPUTS.json).
They remain `PROTECT_LOCAL`, are checked by exact SHA-256 and size, and never
inherit Phase 2 canonical status. Unregistered changes still fail. Before a
frozen Phase 2 reproduction, `repo_guard.py check --require-canonical-db`
must pass against the selected input. See
[Local Artifact Storage](LOCAL_ARTIFACT_STORAGE.md#registered-local-input-identities)
for the read-only selection option and registration boundaries.

**Amended 2026-09-13 — protected is not the same as reproducible.** The Level A
canonical replay's bytes are intact and verified, and it **cannot be
reproduced**: the ETH dataset cache it consumed no longer exists and its manifest
does not bind that input. No code state reproduces it. Do not treat a recorded
hash, generation commit, database identity, and dependency lock as proof that an
artifact can be regenerated — this one carries all four and still cannot be. See
[Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).

When recording a new experiment or candidate, **bind every input the strategy
actually reads, including derived caches**. A complete-looking provenance record
is not evidence of reproducibility; only a successful re-run is.

## 6. Secrets and external systems

Do not print secret values, partial values, prefixes, suffixes, credential-bearing
URLs, or secret hashes. Report only a path, key name, classification, and
presence/absence when an audit requires it.

Do not connect to an exchange, place an order, start live trading, rotate a
credential, or contact an external service unless the user has explicitly
authorized that exact operation in the current task. Never use a live account to
validate a code change.

Local configuration and caches may be operationally important even when they
are ignored. Their absence from a clean CI checkout is not permission to delete
or recreate the local state.

## 7. Experiments and evidence

Anything called an `experiment`, `candidate`, `comparison`, `strategy result`,
or `strategy evidence` must record at minimum:

- `experiment_id`;
- `base_repo_sha`;
- `base_tree_identity` when relevant;
- `data_sha256`;
- `config_identity`;
- `hypothesis`;
- `changed_variable`;
- `expected_effect`;
- `execution_semantics_or_adapter_identity`;
- `determinism_policy`;
- `seed` when applicable;
- `output_artifact_identity`;
- `generation_timestamp`;
- `environment_identity` appropriate to reproduction.

One experiment equals one explicit hypothesis plus an explicit changed-variable
set. Prefer single-variable experiments. If multiple variables change, declare
`MULTI_VARIABLE_EXPERIMENT` and list the complete `changed_variable` set; do
not describe a multi-variable result as single-variable attribution.

Names such as `final.json`, `final2.json`, `best.json`, or `really_final.json`
are not provenance identities. A filename is not provenance.

Generated models, dataset caches, replay outputs, logs, and research reports
must be classified by provenance and operational dependency before being moved,
archived, externalized, or deleted.

### Repository documents are registered and classified

Every tracked document must appear in `docs/document_status.json`, which answers
one question per entry: **may this document be used for current decisions?**
The registry is maintained only through `tools/build_document_status.py` and
checked in CI:

```bash
python tools/build_document_status.py --init    # regenerate from the tree
python tools/build_document_status.py --check   # fails on any drift
```

`--check` fails when a tracked document is missing from the registry, when the
registry lists a document that is not tracked, when an entry is `UNCLASSIFIED`,
when a status is unknown, when a `SUPERSEDED_GUIDANCE` entry lacks a
`replacement`, or when a `replacement` path does not exist.

This is deliberate and load-bearing. A document must not be able to quietly
become authority, and must not be able to be left unclassified either. Adding a
document is mechanical: run `--init`, and if the classification rules cannot
place the new file it is written as `UNCLASSIFIED`, which **fails CI** until a
human assigns a real status in `tools/build_document_status.py`.

**The registry checks that a classification exists, not that it is correct.**
`--check` proves every current-surface document *has* a status, that no status is
unknown, that a `SUPERSEDED_GUIDANCE` entry names a replacement that exists, and
that a `DORMANT` entry says which parts are still imported. It cannot prove a
status is *right*, because correctness is a reading judgement and the check does
not read the documents. Ask how much of the registry was actually judged:

```bash
python tools/build_document_status.py --coverage
```

**Archived documents are covered by location, not by an entry.** Everything under
`docs/archive/` or `scripts/archive/` is `HISTORICAL_EVIDENCE` because that is what
its path says, and the registry records that as a **verified count** per prefix
rather than one row per file. Before 2026-09-13 every tracked document needed an
entry, so 43 archived documents produced 43 rule-derived rows that proved only that
the rule had run — and they made the registry 123 rows of which 78 were
rule-derived. A registry is worth reading in proportion to how much of it somebody
judged; it is now 77 entries with 45 assigned individually. Nothing was given up:
`--check` verifies each prefix count against the tree, and a document moved *out*
of an archive becomes current-surface and needs a real status.

`--coverage` splits the entries by origin. A `named` entry was assigned
individually: a document was opened and a decision was made. A `rule` entry
follows from where the file is filed, which places it correctly relative to
current authority but asserts nothing about its contents. So:

- a `CURRENT_AUTHORITY` status is a deliberate assignment and may be relied on;
- a rule-derived status means **do not use this for current decisions**, which is
  the safe direction for material nobody has read;
- a rule-derived status does **not** mean *this document's claims were checked*,
  and it does not mean the document is unimportant.

An archived historical document is the clearest case: the rule says it is not
authority, and nothing has verified the numbers inside it.

Two related checks live in `scripts/check_doc_truth.py` and also run in CI: a
superseded document must carry a visible on-page warning, and any document that
quotes the frozen canonical replay must link to the finding that it cannot be
reproduced. When such a check fails, fix the document or the registry — do not
add a path to an exemption list to make it pass.

### Research scripts are dispositioned

Documents have a registry. Hand-written scripts now have one too, and for the
same reason: the 140 research scripts that had to be archived in the 2026-09-12/13
pass were not malicious, they were **finished work whose fate was never
recorded**. Silence is what a dead artifact and a live one look like from the
outside, so silence is the one answer the ledger does not accept.

```bash
python tools/build_research_artifact_ledger.py --check   # fails on a new
                                                         # undeclared script
```

Scope: depth-1 Python under `scripts/` and `tools/`, excluding `test_*.py`, which
pytest collects and therefore binds by construction.
`docs/research_artifact_ledger.json` records the scripts that existed when the gate
was created as `pre_gate_surface`, and every later script must carry a disposition:
`CURRENT_TOOL`, `RESEARCH_LINEAGE`, `RUNTIME_DEPENDENCY`, `ARCHIVED`,
`GENERATED_OUTPUT`, `SAFE_DELETE_CANDIDATE`, or `UNKNOWN`.

**`pre_gate_surface` is a boundary, not a review.** Nothing examined those 185
files, and the ledger says so in `pre_gate_note`. It exists so that "new" is
decidable. Calling it a reviewed baseline — which this contract and the tool both
did until 2026-09-13 — made the gate look stronger than it was, which is worse
than a smaller gate described accurately.

A measurement on 2026-09-13 split the pre-gate surface: **23 strongly bound**
(reachable from a live entry point or named by the canonical manifest), **164
bookkeeping-bound** (imported by another script, or mentioned in a document), and
**1 bound by nothing at all** — `scripts/backtest_session_length.py`, now declared
`UNKNOWN` because nobody has examined it. That measurement is recorded in the
ledger as evidence and is deliberately **not** the gate's criterion: the reference
scan behind it was wrong three times before it was right, so it does not get to
decide anything.

`UNKNOWN` is legal. The repository's rule is that `UNKNOWN` is not `DELETE`, and an
honest "nobody has examined this" is more useful than a guess; what matters is
that the question was asked. **`--init` will not extend the boundary to a script
added after the gate existed** — it refuses and names the file — because otherwise
the escape from the gate would be running `--init`, and the gate would be
decorative.

As with the document registry: this checks that a disposition *exists*, not that
it is *right*.

### What these gates cannot do

Stated here because a check that is trusted beyond its reach is more dangerous
than no check.

**They are self-certifying.** Every allowlist and exemption in this system —
`LOCAL_SCRATCH_ALLOWLIST`, `LIVE_SURFACE_IMPORTS`, `CANONICAL_CAVEAT_EXEMPT`,
`PROSE_COUNT_CLAIMS`, a registry's baseline — lives in the same repository and can
be edited in the same commit that needs to get past it. The rule "do not weaken a
check to make it pass" is a norm, not an enforcement. Real enforcement needs
something outside the reach of the change being reviewed: `CODEOWNERS` on the
check files, branch protection, or pinning the exemption surface by hash in a
protected path. **None of that is implemented.** Until it is, a determined agent
can pass any of these gates, and the gates' real value is that an *honest* agent
cannot drift by accident.

**They verify metadata, not correctness.** No check here can tell you that a
backtest is right, a candidate is not overfit, an evidence class was declared
honestly, or a conclusion was reasoned correctly. They verify that things are
named, listed, counted, and consistent. The conclusions in
`docs/research_findings_ledger.json` were read by a human or a model, and the
verdicts are only as good as that reading.

**They act on what a document is called.** The findings ledger fires on names
(`*FINDINGS*`, `STRATEGY_RESEARCH_<date>`). A conclusion written inside a handoff,
a status note, or a commit message is indexed by nobody. Renaming a document out
of a pattern is not a check failure, and no check can notice that it should have
been one.

**A reference analysis is not a rule here, deliberately.** Measuring what a file
is bound by was attempted on 2026-09-13 and produced a wrong answer three times
before it was right — an enumerator counted as a dependent, archived importers
missed, and a word-boundary rule that matched suffixes. That measurement is
recorded in the script ledger as evidence and is excluded from the gate's
criterion for exactly that reason.

### The live path's dependencies on research code are declared

`live_trading/signals.py` and `live_trading/sol_model.py` import research scripts
**at module import time, unconditionally**, after adding `scripts/` to `sys.path`.
Measured 2026-09-13: **ten** such crossings. `live_trading.signals` cannot be
imported without them, and they hold what the engine trades on — `FEATURES`,
`FUND_FEATURES`, `load_cached`, `range_semantic_features`.

That is a real, load-bearing coupling, and the problem is not that it exists. The
problem is that the files are named `backtest_*`: the 2026-09-12/13 cleanup
archived 140 scripts for looking unreferenced and nearly took two more
load-bearing modules with it. "Looks like a one-off backtest" is the failure mode.

So the crossings are enumerated and checked, in both directions:

```bash
python scripts/check_doc_truth.py    # check: live_surface_imports
```

A new import from `live_trading/` into `scripts/` or `tools/` fails CI, and so does
a declared import that no longer exists. Each of the ten files carries a banner
saying it is load-bearing and naming its importers.

**Why the coupling is declared rather than removed.** Relocating the files is
actively unattractive here: the frozen canonical manifest binds seven of them by
path in `feature_artifacts`, `check_doc_truth.py` requires those paths to exist,
and the manifest is protected evidence that cannot be updated. The `sha256` values
it binds are **already stale for all nine bound files**, so a move would preserve
nothing still intact while costing a check or a re-export stub. Declaration plus a
visible label fixes the failure that actually happened — someone deleting the file.

### Conclusions are recorded, not just written down

A conclusion that exists only inside a dated document is one the next agent has to
re-derive. This repository has fifteen `*FINDINGS*` documents on the current
surface and nine in the archive, and the only curated pointer between them is a
handoff from 2026-09-06 that says which day it describes. `research_evidence_index.json`
does not close the gap: it indexes artifact *identities* — where a report is,
whether it reproduces — not what was learned.

```bash
python tools/build_findings_ledger.py --check   # fails on an unrowed
                                                # findings document
```

`docs/research_findings_ledger.json` holds one row per conclusion: the question,
the verdict (`SUPPORTED`, `REFUTED`, `INCONCLUSIVE`, `SUPERSEDED`), and the
evidence. Rules that matter:

- **Evidence is required and checked.** Every `evidence` path must be a tracked
  file. A row with no evidence is a rumour with a schema, and is rejected.
- **`REFUTED` is the verdict that earns its keep.** It is the only mechanism here
  that stops a full experiment from being run twice, which is the expensive
  failure — not a missed success.
- **The trigger is a document**, because nothing can detect that an experiment
  reached a conclusion, but a findings document appearing is detectable. If no
  document is written, no conclusion exists as an artifact at all, and
  `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` already requires the write-up.
- **`--check` prints how many historical documents are still unrowed.** The
  fifteen that predate the gate are recorded as a baseline, not as summarised
  conclusions, and the count keeps that gap visible instead of implying the
  ledger is complete.

### Historical evidence semantics

Experiment provenance proves what was run; it does not prove that a historical
window was untouched by earlier research.

A historical period that has influenced hypothesis generation, parameter/model
selection, mechanics design, direction eligibility, or any descendant strategy
rule is `DEVELOPMENT_REUSE` for that descendant. Running the changed candidate
again on the same period does not restore OOS status.

`CROSS_WINDOW_ROBUSTNESS` means a frozen candidate was checked across fixed
historical windows. It must not be promoted to OOS without independent
research-lineage evidence.

If the result of an evaluation period is used to design the next candidate, the
reused period becomes development for that next candidate. A known weak year
must not be "rescued" by a new rule and then counted again as validation for the
rule it inspired.

Read `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` for the complete research
loop and evidence classes.

## 8. User-directed collaboration rules

The default working objective is to advance strategy quality, not to maximize
audit, infrastructure, or validation-process activity.

For AI-assisted work:

- Strategy research is the default project priority unless the user asks for a
  different task or a real blocker must be removed first.
- Do not create forward-validation, infrastructure, cleanup, or repeated-audit
  detours merely because they are possible.
- **Re-running a documented reproduction is verification, not a repeated audit.**
  It does not require new contradictory evidence first, and it should be done
  before any frozen baseline is relied on for a decision. An artifact whose
  provenance *looks* complete can still be unreproducible — this repository's
  canonical replay carries a recorded hash, generation commit, database identity
  and dependency lock, and cannot be regenerated. Only a re-run proves
  reproducibility.
- **Forward/prospective observation is not currently scheduled.** The protocol
  and code exist, but no CI job, cron entry, or resident process launches them,
  so no forward evidence is accumulating. Do not describe it as a running
  background track. Running it requires explicitly approved always-on
  infrastructure, because the owner's personal computer is not assumed to be
  continuously powered on.
- Give one bounded next step at a time. Avoid long chains of speculative follow-
  on work.
- Do not repeatedly ask the user to reconfirm already established engineering
  evidence unless new contradictory evidence appears.
- Prefer the minimum tests/replays necessary to answer the current question.
- Before strategy experiments involving data splits or performance claims, read
  the authoritative research-method and lineage documents instead of relying on
  conversation summaries alone.
- When handing work to another agent or to a human operator, provide the complete
  instruction in one directly copyable code block, including exact scope,
  prohibitions, stop conditions, safety boundaries, and the exact fields you
  expect returned. Do not make the recipient ask again for a copyable version.
- Do not first provide a non-copyable instruction and require the user to ask
  again for a copyable version.
- If an earlier instruction is discovered to be methodologically invalid, state
  that clearly, stop the invalid task, classify resulting evidence
  conservatively, and avoid unnecessary cleanup work.
- Prefer concise, execution-focused communication over process narration.

These collaboration rules are defaults. An explicit user instruction for the
current task takes precedence subject to the repository's safety, secret,
canonical-evidence, provenance, and destructive-operation boundaries.

## 9. Change discipline

Prefer the smallest change that satisfies the reviewed task. Do not modify
strategy defaults, runtime behavior, execution semantics, replay semantics,
canonical artifacts, or historical evidence as a side effect of governance or
cleanup work.

No strategy linter is implied by this contract. The repository guard checks
metadata, protected paths, canonical identities, gitlink modes, and local
boundaries; it does not attempt to prove trading correctness. Documentation
consistency is covered separately by `scripts/check_doc_truth.py` and
`tools/build_document_status.py`, script disposition by
`tools/build_research_artifact_ledger.py`, and recorded conclusions by
`tools/build_findings_ledger.py`.

Before commit, inspect the exact changed-path list, run `git diff --check`, and
run every check listed under "Before you commit" in `AGENTS.md`. A failing guard
or an unexpected path is a stop condition, not a reason to weaken the check.

**Do not tier the checks by what the change "can" affect.** It is tempting to
reason that an edit to Markdown cannot break the strategy tests. That reasoning
is how a documentation change ships with a broken link, and it saves nothing:
`.github/workflows/repo-guard.yml` runs every check on every push, so a skipped
local check does not avoid the cost, it moves the failure to a point where it is
more expensive to fix. Budget the checklist as part of the change rather than as
optional confirmation. If a check is genuinely too slow to run routinely, that is
a defect in the check to be fixed deliberately — not a licence to skip it when a
task feels small.

### Documentation changes

Documentation is machine-checked, so a documentation change is not automatically
low-risk. The checks and what they catch:

| Check | Catches |
| --- | --- |
| `python scripts/check_doc_truth.py` | broken relative links; missing governed paths; canonical-manifest bindings to files that no longer exist; runtime-loaded modules that went missing; **a new import from `live_trading/` into the research surface**; archive/current surface collisions; a superseded document with no on-page warning; a document quoting the canonical baseline without linking to the finding that it cannot be reproduced; inventory numbers or the truth map's quoted registry figure that disagree with their source |
| `python tools/build_document_status.py --check` | a tracked document missing from the registry, or a registry entry with no matching file, an unknown status, or `UNCLASSIFIED` |
| `python tools/build_research_artifact_ledger.py --check` | a new hand-written script under `scripts/` or `tools/` with no recorded disposition |
| `python tools/build_findings_ledger.py --check` | a findings document with no conclusion recorded, or a conclusion with no evidence |
| `python scripts/repo_guard.py preflight` | unexplained untracked-and-unignored local state; a strategy-surface change in the main workspace |

All run in CI except `preflight`'s two local-state checks, which can only fail on a
machine that has the state — a clone has no untracked files and no main
workspace. An edit to documentation, tooling or governance is a change like any
other and gets the full checklist. If one fails, fix the document or the registry
— **do not** add the path to an exemption list to make it pass. Exemptions in
`check_doc_truth.py` carry a stated reason, and adding one is a reviewed change.

Adding a document is mechanical: run
`python tools/build_document_status.py --init`. If the rules cannot classify the
new file it is written as `UNCLASSIFIED`, which fails CI until a human assigns a
real status in `tools/build_document_status.py`.

## 10. Stop and report conditions

Stop before mutation and report when:

- ownership or provenance is unresolved;
- a file is referenced by canonical manifests or production paths and the
  effect of removal is not proven;
- a secret exposure or credential-bearing dependency cannot be bounded;
- the requested action would require history rewrite, broad cleanup, or live
  external access;
- a clean/dirty workspace boundary cannot be established;
- validation would overwrite historical outputs or canonical evidence.

The final report must state the exact scope performed, paths changed, tests and
guard results, protected identities checked, and anything intentionally left for
later review.
