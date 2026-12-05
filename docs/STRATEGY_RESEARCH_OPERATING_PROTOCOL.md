# Strategy Research Operating Protocol

Last updated: 2026-09-02

This document is the forward operating authority for strategy research in this
repository. It supplements `CURRENT_STRATEGY_SPEC.md`,
`CANONICAL_EXPERIMENT_PROTOCOL.md`, and `AI_OPERATING_CONTRACT.md`.

Its purpose is to prevent adaptive reuse of historical data from being
misrepresented as out-of-sample evidence, while keeping strategy research fast,
bounded, and focused on economic progress rather than process overhead.

## 1. Project priority

The default project priority is **strategy research and strategy improvement**.

Engineering, audit, reproducibility, forward observation, and governance work
must not displace strategy research unless one of them is an actual blocker or
the user explicitly asks for it.

A background evidence process is not a prerequisite for continuing research.
Do not tell the user to wait for forward data when historical development work
can continue in parallel.

## 2. Evidence classes

The following are human research-status labels. They do not replace manifest
schema enums or tool-specific `research_context` values.

### `DEVELOPMENT_REUSE`

A historical period that has been inspected, used for hypothesis generation,
used for parameter/model selection, or otherwise influenced strategy design.
It may still be useful for development diagnostics and robustness analysis, but
it is not untouched OOS evidence for descendants of that research process.

### `CROSS_WINDOW_ROBUSTNESS`

A pre-frozen candidate or hypothesis is evaluated across fixed historical
windows to test consistency. This is stronger than a single discovery-window
result but is **not** proof of OOS status by itself.

### `VERIFIED_HISTORICAL_OOS`

A historical period may be called OOS only when independent research-lineage
evidence establishes that the candidate, parameters, rules, and hypothesis were
fixed before that period was inspected for strategy development.

The experiment runner cannot prove this historical fact by itself.

### `PROSPECTIVE_OOS`

Future data observed only after a candidate and its evaluation rules have been
frozen. No historical backfill is allowed into prospective evidence.

Prospective evidence is valuable, but it is a background evidence track rather
than a gate that blocks ongoing research.

## 3. Adaptive-reuse rule

Once the result of an evaluation period is inspected, that result must not be
used to change the candidate and then be reused as if it were still an untouched
test for the changed candidate.

If an evaluation result influences any of the following, the reused period is
`DEVELOPMENT_REUSE` for the resulting descendant candidate:

- admission rules;
- thresholds;
- features;
- model family or training procedure;
- width, exit, stop, inventory, sizing, or execution mechanics;
- long/short direction eligibility;
- allocator behavior;
- any other strategy rule selected because of the observed outcome.

A period cannot regain OOS status merely because the next run is called a
"validation" run.

## 4. No single-year rescue after inspection

Do not inspect a weak year, invent a rule specifically to improve that year,
and then count the same year as validation evidence for the new rule.

A known bad year may be studied as development data. If it informs the new
rule, it is no longer a blind test for that rule.

Mechanistic research should prefer failure modes that repeat across multiple
years or many independent episodes rather than rules designed around one or two
outliers.

## 5. BTC historical walk-forward lineage

The original BTC B0 research used a rolling walk-forward anti-overfit method:
parameter/rule selection for a test year used only prior history, with the next
year treated as the test year. The documented conceptual mapping is:

- 2023 test: selection from 2020-2022;
- 2024 test: selection from 2021-2023;
- 2025 test: selection from 2022-2024;
- 2026 test: selection from 2023-2025.

Historical B0 claims remain bound to the exact research identity that produced
them. They do not automatically transfer to a different implementation,
strategy descendant, or production engine.

For new candidates created after the historical period has already been widely
inspected, reproducing the same rolling calculation may provide
`CROSS_WINDOW_ROBUSTNESS`, but it does not recreate untouched historical OOS.

## 6. Required research loop

For strategy work, use this bounded sequence:

1. **Choose a development surface.** State which historical data may be read for
   diagnosis/hypothesis generation.
2. **Diagnose one economic mechanism.** Prefer episode/fill/inventory/exit
   decomposition over immediate parameter scanning.
3. **State one hypothesis.** Define the exact changed variable or tightly bounded
   changed-variable set.
4. **Freeze the candidate before evaluation.** Freeze rules, thresholds, data
   window(s), metrics, and stop conditions before reading evaluation results.
5. **Evaluate once under the declared evidence class.** Do not promote a reused
   historical period to OOS.
6. **Decide.** Adopt for further research, reject, or keep as a candidate. Do not
   silently start a new adaptive loop on the evaluation period.

If a result motivates a new idea, start a new development cycle and downgrade
the reused evidence accordingly.

## 7. One bounded experiment at a time

One task should have one clear research objective. Prefer one hypothesis and one
changed variable.

Do not chain threshold search -> feature search -> mechanics search -> exit
search -> inventory search on the same evaluation history and then describe the
final output as independently validated.

Multi-variable experiments are allowed only when explicitly declared and must
not be described as single-variable attribution.

## 8. Minimum necessary computation

Use the smallest test/replay surface that answers the current question.

Do not run a full historical replay, full test suite, or broad parameter sweep
merely as ritual confirmation. Full runs are appropriate only when they are
necessary for the decision being made.

Completed engineering evidence should not be repeatedly re-audited unless new
contradictory evidence appears.

## 9. Forward/prospective observation

Forward observation is optional background evidence.

It must not block strategy research, and the user's personal computer must not
be assumed to be continuously powered on.

If continuous prospective observation is important, use an explicitly approved
always-on environment or clearly document that observation will be intermittent.
Never tell the user to keep a personal machine on merely to preserve a research
process.

Forward paper/mock observation does not prove real exchange fill quality,
slippage, capacity, or live-order behavior unless those surfaces are actually
being measured.

## 10. Promotion discipline

A candidate may not inherit the evidence of its ancestor when its strategy
identity changed.

Examples of identity-changing changes include:

- different grid geometry or width semantics;
- new admission gates;
- different model training/validation protocol;
- direction removal such as long-only/short-only;
- different exit or stop mechanics;
- different sizing/risk overlays when they can bind;
- allocator/preemption changes that alter the realized path.

Every promoted candidate must state what evidence belongs to that exact
identity and what evidence belongs only to its ancestors.

## 11. Research artifacts

External experiment artifacts are not automatically disposable. Keep them
outside the repository when appropriate, record their provenance, and do not
use broad cleanup commands.

`git clean`, `git reset --hard`, broad `git restore`, stash-based cleanup, and
wildcard deletion are not research workflow tools.

The specifically protected local replay copies remain protected:

- `output/replay_run_1.json`
- `output/replay_run_2.json`

## 12. User-directed collaboration rules

For AI-assisted work in this repository:

- Strategy progress is the default priority.
- Do not create audit, infrastructure, or forward-validation detours unless they
  are requested or truly block strategy work.
- When strategy lineage, data splits, or evidence status matter, read the
  authoritative repository documents before proposing the next experiment.
- Give one bounded next step at a time.
- Do not repeatedly ask the user to confirm already settled engineering facts.
- Do not reopen completed audits without new evidence.
- Keep tests and replays proportional to the question being answered.
- When giving Codex an instruction, provide the **complete instruction in one
  directly copyable code block**, including scope, prohibitions, stop conditions,
  and the exact fields Codex should return.
- Do not provide a non-copyable version first and a copyable version only after
  the user asks again.
- Do not assume the user's computer is always on.
- Do not ask the user to wait for prospective data before continuing strategy
  research when the work can proceed in parallel.
- If a prior AI instruction is discovered to be methodologically invalid, say
  so explicitly, stop that task, classify any resulting artifacts conservatively,
  and avoid creating unnecessary cleanup work for the user.
- Prefer concise, execution-focused communication over long process narration.

Explicit user instructions for a task still take precedence, subject to the
repository's safety, secret, canonical-evidence, and destructive-operation
boundaries.

## 13. Stop condition for evidence claims

If the research history is ambiguous, the safe label is not OOS.

Use `DEVELOPMENT_REUSE` or `CROSS_WINDOW_ROBUSTNESS` until independent evidence
supports a stronger claim. Uncertainty about lineage must reduce the strength of
the claim, not increase it.
