# Canonical Baseline: Why It Cannot Be Reproduced

Investigated: 2026-09-12/13. Status: **cause identified, and closed by the owner
on 2026-09-13.** The canonical artifact's numbers are not reproducible on this
machine, the reason is established with evidence, and the owner has decided to
stop treating them as a target. **The baseline of record is now the latest
full-period measurement** (`docs/BASELINE_MEASUREMENT_20260912.md`); see
`docs/DECISIONS.md` D10. This document is the evidence chain for *why* the old
one was retired, and it is not an open work item.

## 1. The finding in one paragraph

The frozen canonical replay (`artifacts/replay/canonical-2026-08-29/`) cannot be
reproduced because **the ETH dataset cache it consumed no longer exists on this
machine, and the replacement is not equivalent.** The canonical manifest does
not bind that input, so which bytes the run actually used is unrecorded and now
unrecoverable. No code state reproduces the result — three different commits,
including the manifest's own recorded generation commit, produce numbers
identical to today's HEAD and different from the artifact on every metric.

The manifest nevertheless declared `data_provenance_status: "known"` and
`unknown_inputs: []` while its own `argv` named that cache. The claim was
generated from a constant rather than measured, which is why the artifact could
read as fully provenanced until the day it could not be re-run. That specific
mechanism is now fixed and tested — see §6.

## 2. No code state reproduces it

The canonical window `2026-01-01 → 2026-08-16` was replayed at three commits,
each provisioned with byte-verified inputs (`scripts/…/provision_worktree.py`
hashes every file after linking):

| Run | Commit | Events | Fills | Final equity | Return | Max DD |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Frozen canonical | — | 53 | 604 | 445.0761 | +11.2690 % | −13.5158 % |
| Manifest's `git_commit_sha` | `f215603` | 63 | 426 | 449.7967 | +12.4492 % | −19.8855 % |
| Pre-transform tree | `791f4ff` | 63 | 426 | 449.7967 | +12.4492 % | −19.8855 % |
| Current | `66d1c5c` | 63 | 426 | 449.7967 | +12.4492 % | −19.8855 % |

`f215603` sits on a **different branch** from `6a5c52e` (the commit that actually
added the artifacts); neither is an ancestor of the other. Both were tested.
Both give the same output, and neither gives the artifact's output.

Because three distinct code states — spanning the whole relevant range — produce
identical results, **the difference cannot be code.** It must be in the inputs.

The candidate causes considered and their outcome:

| Candidate | Verdict | Evidence |
| --- | --- | --- |
| Later strategy changes (2026-08-30/31) | **Refuted** | Pre-transform tree and HEAD are identical on every metric, both windows |
| `data/market.db` | **Excluded** | SHA-256 and size match the frozen identity byte-for-byte |
| `BTCUSDT.pkl`, `SOLUSDT.pkl` | **Excluded** | Manifest-bound; bytes match; also reproducible byte-for-byte from `market.db` |
| `output/eth_semantic_history.csv` | **Excluded** | Tracked file, single git blob in all history |
| `live_config.json` | **Untested** | Not recorded for the canonical run; a remaining gap |
| **`ETHUSDT.pkl`** | **IDENTIFIED** | See §3 |

## 3. The ETH session set is different

The ETH grid deploys on a set of sessions whose timestamps come from the ETH
dataset cache. `live_trading/signals.py:156` falls through to
`load_cached("ETHUSDT")` because the shipped semantic-history CSV has **no
`start` column**, so the pickle supplies the alignment (`signals.py:161-166`,
with a `len(sem) == len(base)` guard).

The canonical report's ETH grid starts, against the session set available here:

| Canonical ETH grid start | Present in the local session set? | Nearest local session |
| --- | --- | --- |
| `2026-05-12` | **no** | `2026-05-13` (1 day off) |
| `2026-05-15` | **no** | `2026-05-16` (1 day off) |
| `2026-05-21` | **no** | `2026-05-22` (1 day off) |
| `2026-08-10` | **no** | `2026-08-08` (2 days off) |
| `2026-08-13` | **no** | `2026-08-08` (5 days off) |

**Not one of the canonical ETH session dates exists in the session set on this
machine.** The offset is a systematic ~1 day in May, growing to 5 days by
August — consistent with a different session grid, not with noise.

The ETH features differ too. Canonical ETH grid widths are
`0.0560 / 0.0536 / 0.0388 / 0.0360 / 0.0387` (so `rng72` was below the 0.06
clip). Current runs produce ETH widths clipped at `0.06` from `rng72` of
`0.136 / 0.194 / 0.236`. Different input features, not a different rule.

### The local ETH dataset is a rebuilt replacement, not the original

Three independent lines of evidence:

1. **Every `ETHUSDT.pkl` on this machine is identical and cannot produce the
   canonical dates.** 191 files were scanned across
   `<LOCAL_WORKSPACE>\<LOCAL_PROJECT>-experiment-runs` and the local cache directories.
   All have 717 rows and a last session of **`2026-08-08`**.
2. **All three pickles postdate the run.** The canonical artifacts were produced
   on 2026-08-29 (`6a5c52e`, 02:03). `ETHUSDT.pkl` was written 2026-09-01
   15:47, `BTCUSDT.pkl` 2026-09-02 15:15, `SOLUSDT.pkl` 2026-09-12 17:02. They
   were therefore **rebuilt after** the run, not reused from it.
3. **The run's own cache directory is gone.**
   `<LOCAL_WORKSPACE>/<LOCAL_PROJECT>-phase2c-dataset-cache-v6` — the path recorded in the
   canonical `replay_command` — does not exist.

So the reproduction reuses *rebuilt* caches whose BTC and SOL artifacts happen
to match the manifest's hashes (they are reproducible from `market.db`) but
whose ETH artifact does not match whatever the run used, and cannot be checked
against anything, because the manifest does not bind it.

## 4. Why this was not findable by auditing code

This is the point worth keeping.

The repository binds, in the canonical manifest: the market database hash, the
config hash, the dependency lock, seven feature scripts, the report hash, and
the generation commit/tree. It does **not** bind the ETH dataset cache — an
input the strategy demonstrably reads, and whose rows determine which days the
ETH grid is even allowed to trade.

Therefore:

- Every audit that inspected **code** was structurally incapable of finding
  this. Three rounds of audits did not find it because it is not a code defect.
- The manifest's own `replay_command` pointed at a directory that no longer
  exists. Following it literally was impossible from the start.
- The manifest's `git_commit_sha` names a commit on a **different branch** from
  the one that added the artifacts, so the recorded code identity is also not
  sufficient to reproduce.
- **The manifest's script hashes are all stale.** It binds seven feature scripts
  and two engine modules by `path` **and** `sha256`. Measured 2026-09-13: all nine
  files still exist, and **not one of the nine hashes still matches**. The
  path bindings survive; the identity they recorded does not. So the manifest's
  *code* dimension is dead in the same way its data dimension is — this is not
  only a missing-input problem.
- **The manifest contained the contradiction itself.** Its `argv` names
  `--dataset-cache-dir <shared-dataset-cache>` while the same document declares
  `data_provenance_status: "known"` and `unknown_inputs: []`. The evidence was
  not missing — it was present, and unread, because nothing compared the claim
  against the command it was describing.

The honest characterisation: **the canonical baseline is a valid historical
artifact with an incomplete provenance chain.** Its recorded numbers describe
the 2026-08-29 run and nothing else. They cannot be re-derived, and no future
audit will change that.

## 5. What is still open

**Nothing here is an open work item any more.** D10 retired the artifact, so the
remaining unknowns are recorded for completeness rather than as tasks. Chasing
them further would cost sessions and change no decision.

| Item | Status |
| --- | --- |
| **`live_config.json` identity at run time** | **Excluded — see §5.1 below.** |
| Whether an ETH dataset matching the canonical sessions exists anywhere | **Not found.** 191 candidates scanned on this machine; all identical. Other machines and backups were not searched, and D10 means they do not need to be. |
| Whether the manifest's `git_commit_sha` is simply wrong | `docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md` §6 argues it is. The branch topology found here is consistent with that, but the intent behind the two parallel branches is not recoverable from the repository. Recorded, not pursued. |

### 5.1 The config is not a second cause

The replay command passes `--config-path live_config.json`, and the manifest
records a `config_sha256` for it, so the configuration had to be checked rather
than assumed.

What was established:

- `artifacts/replay/canonical-2026-08-29/config.sanitized.json` is
  **byte-identical to the manifest's recorded `config_sha256`**
  (`32ee7e6a…b4f0cdb`) — the recorded config identity is self-consistent and the
  sanitized copy is authentic.
- The sanitized copy differs from the `live_config.json` on disk today by
  **exactly one field**: `runtime.wechat_webhook` is redacted. It has 111 keys
  to the live config's 112, and **every one of the shared leaf values is
  identical** — 0 differences across all 111.
- That redacted field **cannot affect a replay**: its only consumer is
  `live_trading/engine.py:148`, which reads it to construct a notifier.

The comparison was validated by injection rather than trusted: changing
`runtime.dry_run` and changing a nested `symbols.BTC.binance_symbol` were both
detected, so the leaf-by-leaf check does catch differences when they exist.

**Limitation, stated plainly:** this compares the config on disk *now* against
the sanitized record *of that run*. It cannot prove the live config was
byte-identical at run time; a value changed and later changed back would be
invisible. What it does establish is that nothing except the secret differs
between the recorded configuration and today's, and that the one differing field
is inert for replay. On that basis the config is excluded as a cause.

## 6. The durable fix

This class of failure is preventable, and cheaply:

1. **Bind every runtime input.** The manifest already hashes the database,
   config, and lock. The ETH dataset cache belongs in the same list, as do the
   derived feature frames generally.
2. **Fail loudly on an unbound input.** The strategy currently degrades or
   silently substitutes when a derived input is missing or mismatched. A
   provenance check that refuses to run would have made this visible on day one.
3. **Record the replay duration.** Done in `66d1c5c`'s measurement work; see
   `docs/BASELINE_MEASUREMENT_20260912.md`.

None of this requires changing strategy semantics.

### What is now enforced (2026-09-13)

Item 1 was a recommendation when this document was written. It is now a rule,
because the contradiction turned out to be sitting inside the artifact:

> The manifest's **own `argv`** records
> `--dataset-cache-dir <shared-dataset-cache>` — the path was even redacted to a
> placeholder — while the same file declares `data_provenance_status: "known"`,
> `unknown_inputs: []` and `reproducibility_classification: "A_CANONICAL"`.

So the run never "forgot" its input. The record contained the evidence of an
input it did not bind, and **nothing read the record**. `tools/replay_provenance.py`
was the reason: `unknown_inputs` was the literal constant `[]`, and
`data_provenance_status` was derived from `market.db` alone. A manifest could not
have told the truth about its dataset inputs even if someone had wanted it to.

Three changes close it:

| Change | Effect |
| --- | --- |
| `build_manifest` derives the dataset cache from the run's own recorded command and binds every file in it (path, SHA-256, size) | A run can no longer be recorded without its dataset inputs, because the input list comes from the command rather than from someone remembering |
| `data_provenance_status` is `known` only when **every** input class is bound; a named-but-absent cache yields `unknown_inputs` and `partial` | "The database is fine" no longer implies "the data provenance is complete" |
| `validate_manifest_document` refuses `known` alongside a non-empty `unknown_inputs`, or alongside an argv-named cache with no recorded inventory | The false claim is now unrepresentable, not merely discouraged |

`assess_reproducibility` gained the matching gate, so such a manifest cannot be
certified Level A either.

**The frozen manifest is not edited.** It is protected evidence, and its
inconsistency is the finding. Instead
`live_trading/tests/test_replay_provenance.py` asserts that today's rules reject
it, so the defect is recorded as a test. If someone later "fixes" that artifact,
the test fails and the change has to be a deliberate decision.

**The limit of this fix, stated plainly:** it guarantees the *record* is
self-consistent, not that a future run is reproducible. A manifest that binds a
cache still cannot be re-run if that cache is later deleted — what changes is
that the deletion is now detectable in advance, because the files are named and
hashed rather than implied.

## 7. Reproducing this investigation

```
python .local-evidence/cleanup-analysis/scope_eth_hypothesis.py
python .local-evidence/cleanup-analysis/test_eth_session_hypothesis.py
python .local-evidence/cleanup-analysis/compare_canonical_three_way.py
```

Worktrees and runs: `.worktrees/ab-gen-f215603` (manifest commit),
`.worktrees/ab-prefix-both` (`791f4ff`), `.worktrees/ab-prefix-eth` (`f0e4289`);
reports under `output/baseline-runs/ab-*`.
