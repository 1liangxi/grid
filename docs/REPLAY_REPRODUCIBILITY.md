# Replay reproducibility and artifact provenance

## Historical accepted baseline

The accepted historical report is preserved byte-for-byte at:

`artifacts/replay/accepted-2026-08-16/report.json`

Its SHA-256 is `19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276`.
The companion `manifest.json` records the evidence found during Phase 2A.
The baseline is `B_PARTIALLY_RECONSTRUCTABLE`: it is accepted historical
evidence, not a claim that a fresh clone can reproduce every input byte.

The exact generation code commit, config, market database snapshot, dynamic
SOL model set, command, and runtime environment are not recoverable from the
repository evidence.

## Current Level A canonical baseline

> **⚠️ THIS BASELINE CANNOT BE REPRODUCED — established 2026-09-13.**
>
> The text below accurately describes how the artifact was produced and remains
> the correct description of its provenance. What it does **not** say, because
> it was not known when written, is that **re-running the recorded command with
> the recorded inputs does not reproduce this report.**
>
> The cause is identified: the ETH dataset cache the run consumed no longer
> exists on this machine, and the manifest **does not bind it**. The strategy
> reads it (`live_trading/signals.py` falls back to `load_cached("ETHUSDT")`
> because the shipped semantic-history CSV has no `start` column), and the
> replacement on disk cannot produce the canonical ETH session dates. No code
> state reproduces the result — three commits, including the manifest's own
> recorded `git_commit_sha`, all produce identical numbers to each other and
> different numbers from this artifact.
>
> See [Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).
> Treat the figures below as **evidence of the 2026-08-29 run only**, never as a
> description of what the current code produces. The current measured baseline is
> in [Baseline Measurement](BASELINE_MEASUREMENT_20260912.md).

Before reproducing this frozen baseline, verify the database with
`python scripts/repo_guard.py check --require-canonical-db --market-db <snapshot-path>`.
Passing an ordinary repository check with a registered noncanonical input does
not satisfy this requirement or change any historical manifest identity.

The first fully bound canonical replay produced by Phase 2C is preserved at:

`artifacts/replay/canonical-2026-08-29/report.json`

Its SHA-256 is `b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925`.
The adjacent manifest is `A_CANONICAL`. Two fresh processes using isolated
model caches produced byte-identical reports, model-usage traces, and model
artifact hashes. Each of the 75 scheduled SOL decisions was invoked,
generated a model, and evaluated without failure. This baseline uses the
opt-in `legacy_mock_compatible` lifecycle shim while preserving legacy
MockClient fill semantics; default replay wiring remains unchanged.

Production/live protective-stop client IDs remain unique and nondeterministic.
Canonical replay report serialization normalizes only volatile protective-stop
ID suffixes for the comparison replay profile; it does not change execution
state, order behavior, or fill semantics.

When replay provenance is enabled, the explicit `--market-db` is also bound to
SOL model data construction and evaluation: the `HistoricalDataProvider`, SOL
dataset loader, funding loader, DVOL loader, and taker-volume loader all use the
same resolved database path. Model training may not silently fall back to the
worktree-local `data/market.db`. Standalone research scripts retain their
existing `ROOT/data/market.db` default when they are used outside this replay
provenance configuration.

The canonical paired experiment runner may reuse models only within one
execution-only pair. It discovers baseline model files from
`baseline/model-usage.json`, verifies every referenced file's path, `as_of`,
SHA-256, and size, copies the bytes into the candidate model directory, and
requires the candidate trace to show zero generation with verified loading and
evaluation counts. Config-changing experiments keep the original independent
baseline/candidate model behavior.

Replay-only execution sensitivity uses explicit synthetic profiles. The
`none` profile keeps the existing comparison execution adapter and report
semantics; non-`none` profiles record their synthetic assumptions in report
metadata and are not calibrated to exchange behavior.

The `legacy_mock_compatible`/`MockExecution` replay profile uses the fixed
`tick_size=1.0` for replay clients; it does not claim historical SoDEX
symbol-precision fidelity. Low-price historical intervals can therefore fail
grid deployability after tick quantization, in which case the live deployability
guard skips the grid rather than crashing or preempting an incumbent leg.

## Git-tracked same-name output

`output/live_engine_replay_report.json` is retained as a historical tracked
snapshot with SHA-256 `14131e30ee6f6bdf9b107ba27ded4deadbf6d7ebda7e3bae987c71db85e6344a`.
It is non-authoritative and must not be overwritten or redefined as the
accepted baseline.

## Future canonical baseline

Only a replay accompanied by a complete manifest satisfying
`artifacts/replay/manifest.schema.json` should be called a
`A_CANONICAL` reproducible baseline. The manifest must bind the exact code,
sanitized config, data snapshot, model artifacts, runtime, execution profile,
command, and output bytes. Credentials and private keys must never enter the
sanitized config or artifact directory.

`build_manifest()` emits `UNCLASSIFIED` evidence by default. `A_CANONICAL` is
derived only by the pure Level A eligibility check; the CLI's
`--certify-level-a` option fails closed and writes no manifest when any gate is
missing. A model directory scan is inventory evidence only until the caller
explicitly marks the model dependency complete, and feature provenance must be
explicitly supplied as deterministic path/hash records.

### Dataset inputs are bound, and the claim is checked

"The data snapshot" above means **every** input the run reads, not only the
market database. The distinction is not academic: the frozen canonical baseline
was lost because a dataset cache its strategy read was never bound, while the
manifest still declared `data_provenance_status: "known"` and
`unknown_inputs: []`. See
[Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).

Since 2026-09-13:

- `build_manifest()` reads the dataset cache from the run's **own recorded
  command** (`--dataset-cache-dir`) and binds every file in it by path, SHA-256
  and size under `known_evidence.dataset_inputs`. Taking it from the command
  rather than from a caller argument is deliberate: an input cannot be omitted by
  forgetting to pass it.
- `data_provenance_status` is `known` only when every input class is bound. A
  cache that is named but absent produces a non-empty `unknown_inputs` and a
  status of `partial`, because its contents can no longer be established.
- `validate_manifest_document()` refuses a manifest that claims `known` while
  `unknown_inputs` is non-empty, or while its `argv` names a dataset cache with
  no recorded inventory. `assess_reproducibility()` applies the same gate, so
  such a run cannot be certified Level A.

**What this does not give you:** a self-consistent manifest is still not a
reproducible run. Binding a cache makes a later deletion *detectable* — the files
are named and hashed — it does not make the bytes come back.
