# Canonical Experiment Protocol

## Purpose and phase boundary

Phase 3 is the Canonical Experiment Protocol phase. Its current objective is
not performance optimization or parameter tuning. The objective is to give every
experiment a reproducible scientific identity before any result is treated as
evidence.

The protocol is implemented by
`artifacts/experiments/manifest.schema.json` and
`tools/experiment_provenance.py`. The current runner is
`tools/experiment_runner.py`, which owns the
`PLANNED → baseline replay → verified baseline → experiment replay → verified
COMPLETED` lifecycle around the existing replay entrypoint. Before execution it
binds the actual repository SHA/tree, config identity, data SHA, environment
identity, and execution identity. It is intentionally separate from the replay
manifest contract and does not alter strategy or execution semantics.

## Core principle

```text
ONE EXPERIMENT
=
ONE EXPLICIT HYPOTHESIS
+
AN EXPLICIT CHANGED VARIABLE SET
```

An experiment is a declared comparison, not merely an output file. Provenance
is created before the experiment result exists.

## Manifest lifecycle

Every manifest contains the required experiment, identity, determinism,
environment, and artifact fields. Its `status` is one of:

- `PLANNED`: created only by the planned-manifest builder; pre-run intent is
  bound and `output_artifact_identity` is `null`.
- `COMPLETED`: created only by converting an already validated `PLANNED`
  manifest; the same intent is retained and at least one output artifact is
  bound by logical path, SHA-256, size, and role.

`generation_timestamp` is supplied explicitly by the caller. It must be a
canonical UTC RFC3339 timestamp ending in `Z`; the helper never calls a wall
clock to invent one. The completion timestamp is also supplied explicitly and
may equal, but may not precede, the planned timestamp. Timestamps are excluded
from `intent_identity`, so updating the lifecycle timestamp does not change
the experiment intent identity.

## Changed-variable contract

`changed_variable` is a non-empty array. Each entry has:

```json
{
  "scope": "config",
  "locator": "risk_budget.grid_max_stress_loss_pct",
  "baseline_value": 0.20,
  "experiment_value": 0.15
}
```

The logical key is `(scope, locator)`. Duplicate keys and canonical no-op
changes are rejected. Entries are sorted by `(scope, locator)`, so caller list
order cannot change `intent_identity`.

Exactly one entry derives `SINGLE_VARIABLE_EXPERIMENT`. Two or more entries
derive `MULTI_VARIABLE_EXPERIMENT`. The validator derives this value and
rejects a caller-declared type that does not match the actual set.

`expected_effect` is structured as `metric`, `direction`, `description`, and
`attribution`. Single-variable experiments use
`SINGLE_VARIABLE_EFFECT`. Multi-variable experiments must use
`JOINT_EFFECT_ONLY` and must not be presented as single-variable causal
attribution.

The canonical runner always requires explicit baseline and experiment config
inputs. Its operational binding supports `scope = config` with a dot-separated
JSON object path, without list indexing. The locator must point to a JSON scalar
leaf: `null`, boolean, number, or string. Object and array values are
unsupported and fail closed.

Before execution, the runner compares the actual sanitized baseline and
experiment values with the declared `baseline_value` and `experiment_value`.
It then applies every declared experiment value to a deep copy of the
sanitized baseline and requires canonical equality with the sanitized
experiment config. Any undeclared config change blocks execution. Config-backed
scalar `changed_variable` entries are therefore operationally bound. When no
config changes are declared, such as for an execution-only experiment, the
sanitized baseline and experiment configs must be canonical-identical. Strategy-
and code-backed parameters remain unbound.

The canonical runner executes paired baseline and experiment replays. Both sides
share the same repository, market data, start/end, execution profile, legacy
mode, environment, and dependency lock. The baseline uses the unflagged
selective-preemption projection, with BTC, ETH, and SOL all set to `false`, and
the shadow-v1 ETH HOLD gate disabled. The experiment uses the caller-supplied
validated selective-preemption values and optional shadow-v1 ETH HOLD gate.

The selective-preemption execution locators supported by the runner are:

- `no_grid_preempt_trend_for.BTC`;
- `no_grid_preempt_trend_for.ETH`; and
- `no_grid_preempt_trend_for.SOL`.

`disable_grid` and global `no_grid_preempt_trend` are unsupported, and scopes
other than `config` and `execution` fail closed. This supports canonical replay
experiments for these selective-preemption variables and the research-only
shadow gate below; it does not mean that all strategy parameters are
experiment-ready.

The research-only execution locator `shadow_v1_eth_hold_gate` uses the frozen
shadow-v1 scoring unchanged while leaving the live allocator unchanged. A
`HOLD_INCUMBENT` recommendation terminates the same-decision grid scan and
preserves the incumbent trend; `switch`, `indeterminate`, and `observe_only`
pass through to production allocation. This locator is not a production
recommendation.

## Pre-run intent binding

`intent_identity` is computed before output artifacts are available. Its
canonical projection binds:

- `schema_version` and `experiment_id`;
- `base_repo_sha` and `base_tree_identity`;
- `data_sha256` and sanitized `config_identity`;
- `hypothesis` and the sorted changed-variable set;
- `expected_effect`;
- execution semantics or adapter identity;
- determinism policy and seed; and
- environment identity.

The projection excludes `intent_identity`, `manifest_identity`,
`output_artifact_identity`, `status`, and `generation_timestamp`. Consequently,
transitioning a manifest from `PLANNED` to `COMPLETED` retains the same
`intent_identity`.

## Identity rules

All identity projections use canonical JSON bytes with sorted keys, compact
separators, UTF-8 encoding, and no implicit newline. `manifest_identity` is the
SHA-256 of the complete canonical manifest after removing only its own
`manifest_identity` field. This avoids self-reference while binding completed
output evidence.

The base code, tree, data, config, execution, environment, and output
identities must be explicit. A filename is not provenance. Machine-specific
absolute paths, usernames, hostnames, temporary paths, credentials, and raw
secret-bearing configuration are not identities.

The runner passes explicit paths under an isolated run directory for the replay
report, model artifacts, dataset cache, and model-usage provenance trace.
During provenance-enabled execution, `data_sha256` is operationally shared by
replay state and the model-training data loaders.

For execution-only paired experiments with canonical-identical sanitized
configs, the runner may use `VERIFIED_PAIR_LOCAL` model reuse: baseline model
files are discovered only from the baseline model-usage trace, verified by
SHA-256 and size, copied into the candidate model directory, and recorded in
`model-reuse.json`. The candidate must generate zero models and its loaded,
evaluated, and scheduled counts must be fully consistent with the trace.

Synthetic replay execution-stress profiles are evaluation context rather than
strategy variables. The `none` profile preserves the existing comparison
execution semantics; non-`none` profiles are synthetic, are not exchange
calibrated, and do not change the production execution layer.

## Config and environment identity

Config identity is based on explicit, experiment-relevant, sanitized canonical
JSON, represented as:

```json
{
  "format": "canonical-sanitized-json-v1",
  "sha256": "..."
}
```

The protocol may reuse the replay helper's recursive secret-key filtering, but
must never read `live_config.json` or hash a real secret. If a dependency lock
is absent, `environment_identity.dependency_lock_sha256` is explicitly `null`;
the manifest must not pretend that the environment is fully locked.

## Determinism policy

The finite policy enum is:

- `DETERMINISTIC_NO_RNG`: `seed` must be `null`.
- `SEEDED_DETERMINISTIC`: `seed` must be a non-negative integer.
- `NONDETERMINISTIC_DECLARED`: `seed` may be `null` or an integer, but the
  manifest must not be described as bit-reproducibly deterministic.

The validator rejects policy/seed inconsistencies.

The current replay runner has no seed input and therefore cannot apply a
seeded execution. It rejects `SEEDED_DETERMINISTIC` and rejects
`NONDETERMINISTIC_DECLARED` when a non-null seed is supplied, rather than
claiming execution of a seed that was not applied.

## Output artifact identity

Completed output identity contains a deterministically sorted `artifacts` list.
Each record contains a logical relative `path`, lowercase SHA-256, non-negative
`size_bytes`, and `role`. The helper can recompute these values and detect a
file changed after manifest creation. Canonical completion must provide the
artifact root so the actual file bytes, sizes, hashes, and ordering are
verified. The runner creates `COMPLETED` only after both baseline and experiment
replay reports and model-usage traces are JSON objects with no failures, then
binds both sides' actual artifact bytes. Baseline and experiment report, model,
dataset-cache, and provenance paths are isolated. Tests use synthetic temporary
files only.

Any `COMPLETED` manifest validation requires access to its artifact root and
verification of the actual artifact bytes. Metadata-only validation is permitted
only for `PLANNED` manifests.

## Cross-window batch boundary

The cross-window batch evaluator freezes the exact ordered window set before its
first replay. Every window runs through the canonical paired runner and has its
own `PLANNED` and `COMPLETED` manifests. The batch summary references each
window's canonical intent and manifest identities. Shadow v1 consumes the
canonical baseline report as a derived diagnostic; it is not a changed variable
or a substitute for paired experiment evidence.

`research_context` is limited to conservative research contexts and the batch
always records `oos_claim: false`. Historical OOS status requires independent
evidence that a window was not used during strategy or model development; the
runner cannot prove that historical fact. The batch flow does not change live
strategy or execution semantics.

The JSON Schema covers structure, types, enums, patterns, and required fields.
The Python validator covers cross-field semantics and identity recomputation.
A focused parity test keeps the schema constants and Python contract aligned
without adding a JSON Schema dependency.

## Authority and protected evidence

Canonical replay evidence under `artifacts/replay/**` remains the Phase 2
replay authority. Experiment manifests under `artifacts/experiments/**` are a
different evidence surface and must not redefine replay authority.

Phase 2 canonical replay evidence, replay schemas, and replay provenance tools
must not be overwritten, regenerated, or used as scratch output by Phase 3
experiments. Experiment outputs must use their own explicit artifact identity.

The current runner is a paired replay orchestration layer with config-backed
scalar, selective-preemption, and research-only shadow-gate execution binding
only. Creating or validating a manifest does not
authorize a formal strategy experiment, backtest, model generation, dataset
generation, or market database operation. Strategy- and code-backed parameters
remain unbound, so formal experiments using unsupported strategy/code-backed
parameters remain blocked until that binding is completed. The
`walkforward_eval.py` utility remains research-only tooling and is not
automatically canonical Phase 3 evidence.
