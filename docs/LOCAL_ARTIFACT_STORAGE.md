# Local Artifact Storage Policy

This policy separates repository source/evidence from mutable local artifacts.
It does not change runtime defaults, strategy semantics, replay semantics, or
the location of the original historical workspace.

## Git SHOULD contain

- source code and tests;
- authoritative design, safety, and reproducibility documentation;
- sanitized configuration and examples;
- canonical replay evidence under `artifacts/replay/**`;
- small immutable provenance metadata, manifests, hashes, and schemas.

## Git SHOULD NOT contain

- raw market databases;
- derived dataset caches;
- runtime model caches;
- logs and mutable runtime state;
- temporary replay outputs and scratch artifacts;
- generated deployment ZIP bundles.

The current local cache locations remain valid for an installed or historical
runtime:

- `output/dataset_cache/`
- `output/live_models/`

These are local ignored generated state, not Git-authoritative project source.
Externalization means stopping Git tracking; it does not require deleting a
local cache. A local cache may be retained to avoid expensive regeneration.

## Canonical exception

`artifacts/replay/**` is intentionally tracked immutable historical or
canonical evidence. It is not subject to generic generated-file cleanup.
Canonical manifests bind exact report bytes, code/tree evidence, sanitized
configuration, database metadata and hash, feature inventory, model usage,
and other required provenance. Current local cache bytes must not replace or
rewrite that evidence.

## Market database policy

`data/market.db` is an external/local authoritative input snapshot. Git should
track only its logical identity, schema/coverage metadata, source metadata,
size, and SHA-256 through the replay evidence. The frozen Phase 2 canonical
database identity remains:

```text
SHA-256: a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e
size: 2583212032 bytes
```

The database remains in its existing local location. This policy does not
move, copy, vacuum, rewrite, or delete it.

### Registered local input identities

The local path need not contain the historical Phase 2 bytes forever to remain
protected. [LOCAL_MARKET_INPUTS.json](LOCAL_MARKET_INPUTS.json) records explicitly
approved noncanonical snapshots by exact SHA-256 and size. Ordinary repository
preflight accepts either the frozen canonical identity or an exact registered
snapshot and labels the latter **noncanonical**. Any unregistered change still
fails. The guard never updates the registry automatically, opens SQLite, or
modifies the input; a non-empty WAL/rollback journal also fails verification.

On 2026-09-10 the user approved separate registration of the existing local
snapshot, with SHA-256
`b3622420cef2798a2f3313b69f777cdf46066c1742d785e07c31d91927ecfd89`
and size `2583236608`. Its futures-kline table has 145 more rows than the frozen
metadata. The origin of those changes is not established. Matching row counts
or ranges in other tables does not prove content equivalence. Registration is
an input identity decision, not a claim of quality, profitability, OOS, or
eligibility to reproduce the old canonical baseline.

Before reproducing the frozen Phase 2 baseline, run:

```text
python scripts/repo_guard.py check --require-canonical-db --market-db <snapshot-path>
```

The strict option requires the original SHA-256 and size. A registered
noncanonical input or missing database fails, including with `--ci`.
`--market-db` only selects a file for read-only guard verification; it does not
change any runtime or replay configuration. Relative paths resolve from the
checked repository root. Normal checks may omit an absent default local input
in a clean checkout, but an explicitly selected missing path always fails.

The database, its existing local path, trading/data-loading code, and all Phase 2
artifacts remain unchanged. Future registrations require an explicit decision
and provenance record; never replace a frozen hash to conceal input drift.

## Externalization rules

Before stopping tracking an artifact, verify that it is derived/generated,
not unique canonical evidence, not required as an exact test/deployment input,
and that its source or rebuild/fallback path is documented. Prefer
`git rm --cached` so the local file remains recoverable while Git history is
preserved. Never rewrite provenance-bearing history as part of artifact
externalization.
