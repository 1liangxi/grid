# Grid Trading Research & Execution Repository

This repository contains the current trading-system implementation, research/evidence tooling, live execution code, and a standalone weekend-grid bot. It is not a single-script bot repository: production enablement, implementation capability, research status, and historical evidence are deliberately separated.

**Provenance:** the project began as a weekend grid bot and grew into an integrated grid + trend trading system. `weekend_grid_bot/` is the origin codebase — the standalone bot is still runnable but is not scheduled by anything, and the integrated engine in `live_trading/` imports its SODEX exchange client, grid construction, configuration loader, and process lock. Both generations are still present, which is why some layout decisions look historical.

## Start here

Before changing code or interpreting strategy status, read these in order:

1. [`AGENTS.md`](AGENTS.md) — repository operating rules, safety boundaries, and merge/deletion governance.
2. [`docs/README.md`](docs/README.md) — documentation index.
3. [`docs/CURRENT_AUTHORITY.md`](docs/CURRENT_AUTHORITY.md) — authority order for current implementation, production enablement, and research status.
4. [`docs/RESEARCH_HANDOFF_20260906.md`](docs/RESEARCH_HANDOFF_20260906.md) — current production/research-state record until explicitly superseded.
5. [`docs/CURRENT_STRATEGY_SPEC.md`](docs/CURRENT_STRATEGY_SPEC.md) — implementation-capability semantics; it is not by itself a production-enablement record.

Do not infer current production status from an older strategy note, a dated finding, or the presence of executable code alone.

## Repository map

| Path | Purpose |
| --- | --- |
| `live_trading/` | Integrated live/dry-run controller, execution layer, signal handling, safety controls, and replay-compatible engine. See [`live_trading/README.md`](live_trading/README.md). |
| `weekend_grid_bot/` | Standalone SODEX weekend-grid implementation, exchange client, local dashboard, state, event ledger, and operational utilities. See [`weekend_grid_bot/README.md`](weekend_grid_bot/README.md). |
| `analysis/` | Read-oriented analysis, dashboard statistics, runtime caches, and market-data access helpers. |
| `tools/` | Research/evidence tooling, reproducibility checks, manifests, data-boundary tests, and selection governance. |
| `scripts/` | Repository guard, canonical test runner, maintenance helpers, and bounded operational scripts. |
| `docs/` | Current authority, research protocol, execution-safety design, evidence status, and historical documentation. |
| `artifacts/replay/` | Canonical replay evidence. Ordinary runtime/generated output must not silently replace or overwrite it. |
| `output/` | Runtime/generated reports, caches, logs, journals, and noncanonical working output. |

## Development verification

The supported development and CI interpreter is **Python 3.12**. The repository root `.python-version` records that major/minor requirement, and CI uses the same version family.

Install the hash-pinned development dependency set used by CI, then run the repository guard plus the canonical test suite:

```bash
python -m pip install --require-hashes -r requirements-dev.lock.txt
python scripts/repo_guard.py preflight
python scripts/run_test_suite.py
```

`requirements-dev.txt` and `requirements-live.txt` are compatibility/source declarations used to regenerate the lock files; they are not reproducible install targets. For repeatable development and CI installs, use the corresponding `*.lock.txt` file with `--require-hashes`.

CI runs the same repository guard and canonical pytest target set on pull requests and on pushes to `main`.

For a focused change, run the narrowest relevant tests first, then rely on the canonical suite before merge.

## Live execution entry points

The integrated controller documents its supported entry points in [`live_trading/README.md`](live_trading/README.md). Typical dry-run commands include:

```bash
python -m live_trading.run_live --dry-run --run-once
python -m live_trading.run_live --dry-run --loop
```

Do not treat the existence of a live-capable code path as authorization to enable it. Current enablement is governed by [`docs/CURRENT_AUTHORITY.md`](docs/CURRENT_AUTHORITY.md) and the authoritative research handoff.

The standalone weekend-grid bot has separate configuration and operational instructions in [`weekend_grid_bot/README.md`](weekend_grid_bot/README.md). Its `.env` contains secrets and must never be committed.

## Evidence and reproducibility

Research claims are not promoted merely because a script ran successfully. Use the repository's research operating protocol and selection governance:

- [`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`](docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md)
- [`docs/RESEARCH_SELECTION_GOVERNANCE.md`](docs/RESEARCH_SELECTION_GOVERNANCE.md)
- [`docs/CANONICAL_EXPERIMENT_PROTOCOL.md`](docs/CANONICAL_EXPERIMENT_PROTOCOL.md)
- [`docs/research_evidence_index.json`](docs/research_evidence_index.json)

A hash without a resolvable artifact/protocol location is identity evidence, not a complete reproduction entrance. Generated files under `output/` are not automatically canonical evidence.

### Canonical replay environment is frozen separately

> **The frozen canonical replay cannot be reproduced.** Its recorded numbers are
> evidence of the 2026-08-29 run, not a description of what the current code
> produces. The ETH dataset cache that run consumed no longer exists and the
> manifest does not bind it; no code state reproduces the artifact. See
> [Canonical Baseline: Why It Cannot Be Reproduced](docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md)
> for the cause, and [Baseline Measurement](docs/BASELINE_MEASUREMENT_20260912.md)
> for what the current code actually produces.

The historical replay under `artifacts/replay/canonical-2026-08-29/` is bound to its own recorded environment. Its exact dependency snapshot is [`artifacts/replay/canonical-2026-08-29/dependencies.lock`](artifacts/replay/canonical-2026-08-29/dependencies.lock), and [`artifacts/replay/canonical-2026-08-29/runtime.json`](artifacts/replay/canonical-2026-08-29/runtime.json) records Python 3.12.10 plus the dependency-lock identity used when that evidence was generated.

The root `requirements-*.lock.txt` files describe the **current development/live environment**, not the environment identity of that frozen replay. In particular, dependency upgrades in the current locks (including major-version upgrades such as pandas 3.x) must not be interpreted as having revalidated `canonical-2026-08-29`.

Do not overwrite or regenerate the frozen canonical artifact with the current dependency locks. Any compatibility check under the current environment must write to a separate noncanonical output location and compare its results against the frozen replay before making an environment-equivalence or reproducibility claim.

## Safety boundaries

This repository intentionally fails closed around destructive maintenance, live execution, and evidence mutation. In particular:

- secrets and local secret-bearing configuration must not be committed;
- canonical/local authoritative market inputs must not be mutated during ordinary analysis;
- canonical replay evidence must not be overwritten by routine development;
- branch/worktree deletion, destructive cleanup, evidence overwrite, and merges require the approvals defined in `AGENTS.md`;
- live/dry-run state and execution paths are intentionally separated;
- ambiguous or unconfirmed execution state should remain pending/latched rather than being treated as success.

## Historical documents

The repository contains many dated research and implementation documents. Their presence is intentional, but age, filename, or detail level does not give them authority over the current handoff. Use [`docs/README.md`](docs/README.md) and [`docs/CURRENT_AUTHORITY.md`](docs/CURRENT_AUTHORITY.md) to resolve conflicts.
