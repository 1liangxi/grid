# Remote Branch Census — 2026-09-13

> **Read-only measurement. Nothing on this page has been deleted.** The 90
> branches below are exactly as they were; this records what is in them so
> that a deletion decision is possible at all.

## 1. Why this exists

The largest remaining unknown in this repository was not a file. It was 90
remote branches that are not ancestors of `main`, with nothing anywhere
describing what they contain. `git branch --merged` answers a different
question — literal ancestry — and a branch can fail it while main already
holds its content, or pass it while holding nothing of its own.

So the classification compares **trees**, not ancestry: for each branch, what
does `git diff main...branch` actually change, and has `main` since changed
those same paths?

Reproduce with:

```bash
python .local-evidence/cleanup-analysis/branch_census.py
```

## 2. Result

- **22** remote branches are literal ancestors of `main` (already merged; unchanged from the earlier count).
- **90** are not ancestors. Of those:

| Classification | Count | What it means |
| --- | ---: | --- |
| `SUPERSEDED_OVERLAP` | 84 | touches **only** paths `main` has also changed, and `main` changed them **after** this branch's last commit |
| `UNIQUE_CONTENT` | 6 | touches at least one file `main` has never touched |
| `OVERLAP_BRANCH_NEWER` | 0 | same paths, branch is the newer side |
| `EMPTY_DIFF` | 0 | `git diff main...branch` is empty |

Two things are worth stating plainly, because the table invites the wrong
conclusion:

1. **`SUPERSEDED_OVERLAP` does not mean the branch is contained in `main`.**
   It means the branch is *behind* on its own subject matter: every file it
   touches is a file `main` moved on afterwards. That is strong evidence the
   work was overtaken, and it is not proof that main's version supersedes it.
2. **Deleting any of these loses the commits.** None of the 90 is an ancestor
   of `main`, so their commits are reachable *only* from the branch. The
   appendix records every head SHA so a deletion stays recoverable while the
   remote still holds the objects; after that it is not.

## 3. The six branches that hold something `main` never touched

These are the only ones needing a decision about content rather than a
decision about names. Each is small and its unique files are named.

| Branch | Unique files | Files | +/- | Last commit | Subject |
| --- | --- | ---: | --- | --- | --- |
| `fix/runtime-safety-f05-f08-20260908` | `docs/AUDIT_REMEDIATION_F05_F08.md` | 5 | +82/-0 | 2026-09-08 | chore: align CI workflow with current main before merge |
| `fix/weekend-grid-cleanup-safety-20260907` | `weekend_grid_bot/test_cleanup_safety.py` | 3 | +320/-9 | 2026-09-07 | fix: make weekend cleanup fail closed |
| `fix/eth-range-compatibility-gate-20260912` | `live_trading/tests/test_eth_range_compatibility_gate.py` | 2 | +66/-1 | 2026-09-12 | ci: remove temporary ETH range compatibility gate |
| `fix/weekend-grid-dryrun-close-20260907` | `.github/workflows/tmp-patch-weekend-safety.yml` | 2 | +145/-9 | 2026-09-07 | fix: make weekend cleanup fail closed |
| `phase3/admission-regime-decomposition-p3-7b` | `live_trading/tests/test_admission_regime_decomposition.py`, `tools/admission_regime_decomposition.py` | 2 | +909/-0 | 2026-08-31 | feat: add admission and regime edge decomposition |
| `phase3/strategy-lineage-equivalence-p3-7c` | `docs/STRATEGY_LINEAGE_EQUIVALENCE_PREFLIGHT.md` | 1 | +116/-0 | 2026-08-31 | docs: establish strategy lineage equivalence preflight |

Two of these are the `phase3` pair that `docs/DECISIONS.md` E4 already
identified as carrying unique work; this census names the files:
`tools/admission_regime_decomposition.py` (+ its test) for
`admission-regime-decomposition-p3-7b`, and
`docs/STRATEGY_LINEAGE_EQUIVALENCE_PREFLIGHT.md` for
`strategy-lineage-equivalence-p3-7c`.

The other four were **not** previously known to hold unique files. The most
substantial is `fix/runtime-safety-f05-f08-20260908` (12 commits ahead,
`docs/AUDIT_REMEDIATION_F05_F08.md`), which is audit remediation material
that may belong in `docs/`.

## 4. What this document does not decide

- It does not recommend deleting anything. Merged is not the same as wanted,
  and superseded is not the same as worthless.
- It does not judge the unique content. Whether
  `admission_regime_decomposition.py` should be merged, kept on the branch, or
  dropped is a research decision, and E4 already records it as open.
- It does not cover the 22 merged branches, which the earlier classification
  already handled.

## Appendix — all 90 unmerged branches, with head SHAs

Recorded so that a future deletion is at least auditable and, while the
remote still holds the objects, reversible by SHA.

| Branch | Head | Class | Files | +/- | Last commit |
| --- | --- | --- | ---: | --- | --- |
| `chore/ai-governance-hardening` | `2cc1a258e33a` | SUPERSEDED | 6 | +810/-0 | 2026-08-29 |
| `chore/archive-historical-research` | `5f04cf367793` | SUPERSEDED | 15 | +87/-3 | 2026-08-29 |
| `chore/archive-historical-scripts` | `57e89d510650` | SUPERSEDED | 12 | +77/-0 | 2026-08-29 |
| `chore/dependency-locks-20260912` | `2708371d018b` | SUPERSEDED | 4 | +989/-2 | 2026-09-12 |
| `chore/externalize-generated-artifacts` | `26aad99fa7cd` | SUPERSEDED | 16 | +66/-0 | 2026-08-29 |
| `chore/freeze-phase2d-baseline` | `bf5e561e0a8b` | SUPERSEDED | 2 | +311/-0 | 2026-08-29 |
| `chore/repository-cleanup-audit` | `8c125e84bcaf` | SUPERSEDED | 1 | +741/-0 | 2026-08-29 |
| `chore/repository-cleanup-b1` | `063d334da182` | SUPERSEDED | 11 | +753/-1 | 2026-08-29 |
| `chore/settings-env-security-boundary` | `d974b9deece7` | SUPERSEDED | 3 | +164/-3 | 2026-08-29 |
| `ci/core-safety-gates-f13-20260908` | `6b4d9e99d666` | SUPERSEDED | 1 | +31/-0 | 2026-09-08 |
| `ci/core-safety-gates-f13-final-20260908` | `70996db83eb3` | SUPERSEDED | 1 | +43/-0 | 2026-09-08 |
| `docs/canonical-env-boundary-20260912` | `78e67739f3c8` | SUPERSEDED | 3 | +35/-0 | 2026-09-12 |
| `docs/locked-dev-install-20260912` | `479b0779165a` | SUPERSEDED | 2 | +13/-3 | 2026-09-12 |
| `docs/research-findings-20260903` | `2eb99ebea479` | SUPERSEDED | 3 | +363/-10 | 2026-09-03 |
| `docs/research-operating-correction-20260902` | `8e1e5bd7cc2b` | SUPERSEDED | 5 | +485/-15 | 2026-09-02 |
| `docs/root-readme-20260912` | `1256c62db26f` | SUPERSEDED | 1 | +81/-0 | 2026-09-12 |
| `docs/weekend-config-boundary-20260912` | `d740e5a39fcf` | SUPERSEDED | 3 | +63/-51 | 2026-09-12 |
| `docs/weekend-current-settings-authority-20260912` | `fe5d81dc63d6` | SUPERSEDED | 2 | +31/-17 | 2026-09-12 |
| `feat/execution-equivalent-replay` | `bde248e9d1a4` | SUPERSEDED | 12 | +2629/-192 | 2026-08-28 |
| `feat/level-a-canonical-replay` | `8304b4be80f0` | SUPERSEDED | 27 | +2292/-38 | 2026-08-29 |
| `fix/analysis-correctness-f10-f12-20260908` | `cd3010917a6c` | SUPERSEDED | 4 | +146/-18 | 2026-09-08 |
| `fix/analysis-event-ledger-source-20260912` | `680dca293254` | SUPERSEDED | 2 | +160/-15 | 2026-09-12 |
| `fix/analysis-output-escaping-copy-20260912` | `04f3b6b82700` | SUPERSEDED | 3 | +61/-13 | 2026-09-12 |
| `fix/analysis-post-origin-guard-20260912` | `58832567d0f5` | SUPERSEDED | 3 | +198/-0 | 2026-09-12 |
| `fix/audit-governance-hardening-20260912` | `5fecba8c763c` | SUPERSEDED | 17 | +576/-35 | 2026-09-12 |
| `fix/audit-runtime-safety-20260907` | `1ab91feea5cc` | SUPERSEDED | 3 | +174/-76 | 2026-09-07 |
| `fix/audit-safety-hardening-20260912` | `0b26f11c7185` | SUPERSEDED | 10 | +346/-94 | 2026-09-12 |
| `fix/authority-evidence-clarity-20260912` | `53e2ad0c193a` | SUPERSEDED | 4 | +68/-8 | 2026-09-12 |
| `fix/canonical-manifest-certification-context-20260912` | `85a2eaf493ca` | SUPERSEDED | 2 | +142/-1 | 2026-09-12 |
| `fix/close-transaction-r01-20260908` | `7425807e5108` | SUPERSEDED | 2 | +433/-107 | 2026-09-08 |
| `fix/config-env-normalization-s03-20260909` | `dd925c6a56c3` | SUPERSEDED | 3 | +63/-4 | 2026-09-09 |
| `fix/config-merged-validation-r08-20260908` | `5acab0a0df5c` | SUPERSEDED | 2 | +117/-35 | 2026-09-08 |
| `fix/config-mode-case-t03-20260910` | `98b6693bbfa2` | SUPERSEDED | 2 | +44/-9 | 2026-09-10 |
| `fix/dashboard-config-safety-f09-20260908` | `9c255e8b87fe` | SUPERSEDED | 3 | +227/-9 | 2026-09-08 |
| `fix/dashboard-output-escaping-20260912` | `0df7db452071` | SUPERSEDED | 2 | +46/-11 | 2026-09-12 |
| `fix/dashboard-snapshot-thread-safety-20260912` | `03e895a0dbee` | SUPERSEDED | 3 | +78/-4 | 2026-09-12 |
| `fix/data-boundaries-f01-f14-20260908` | `5eeb44759d22` | SUPERSEDED | 6 | +200/-208 | 2026-09-08 |
| `fix/eth-range-compatibility-gate-20260912` | `aa16fd962237` | UNIQUE_CONTENT | 2 | +66/-1 | 2026-09-12 |
| `fix/eth-semantic-history-cache-20260912` | `7f69d8e359e7` | SUPERSEDED | 2 | +122/-5 | 2026-09-12 |
| `fix/event-store-schema-version-20260912` | `9076c6091e65` | SUPERSEDED | 4 | +176/-33 | 2026-09-12 |
| `fix/evidence-index-r09-20260908` | `1f7a670d518c` | SUPERSEDED | 2 | +53/-12 | 2026-09-08 |
| `fix/execution-backend-contract-20260912` | `4646b368b49d` | SUPERSEDED | 3 | +249/-0 | 2026-09-12 |
| `fix/graceful-main-exit-20260912` | `703342f37d64` | SUPERSEDED | 2 | +10/-1 | 2026-09-12 |
| `fix/grid-replacement-retry-s02-20260909` | `c7fdb13de387` | SUPERSEDED | 4 | +300/-17 | 2026-09-09 |
| `fix/grid-scheduled-time-guard-20260912` | `d266d2573eba` | SUPERSEDED | 2 | +87/-8 | 2026-09-12 |
| `fix/historical-symbol-registry-20260912` | `cbc4f36df379` | SUPERSEDED | 2 | +72/-18 | 2026-09-12 |
| `fix/integrate-config-env-s03-final-20260909` | `c92778978b85` | SUPERSEDED | 3 | +63/-4 | 2026-09-09 |
| `fix/integrate-grid-replacement-s02-final-20260909` | `2a8165018f76` | SUPERSEDED | 4 | +299/-17 | 2026-09-09 |
| `fix/integrate-market-db-r05-20260908` | `d1b199e9af07` | SUPERSEDED | 4 | +421/-71 | 2026-09-08 |
| `fix/integrate-process-lock-r03-20260908` | `a6cfaccaa66a` | SUPERSEDED | 1 | +99/-9 | 2026-09-08 |
| `fix/integrate-r06-after-r02-r04-20260908` | `c160685d094d` | SUPERSEDED | 6 | +369/-20 | 2026-09-08 |
| `fix/integrate-r06-final-20260908` | `695b94078185` | SUPERSEDED | 6 | +369/-20 | 2026-09-08 |
| `fix/l3-l6-code-hygiene-20260912` | `e241acea2ad5` | SUPERSEDED | 2 | +12/-4 | 2026-09-12 |
| `fix/ledger-persistence-observability-20260912` | `aa2ad66b4373` | SUPERSEDED | 2 | +92/-6 | 2026-09-12 |
| `fix/live-engine-lock-s01-20260909` | `5cfad9a16dc5` | SUPERSEDED | 3 | +103/-27 | 2026-09-09 |
| `fix/live-grid-order-state-20260907` | `5e65094da7d8` | SUPERSEDED | 4 | +457/-15 | 2026-09-08 |
| `fix/live-grid-seed-identity-r06-20260908` | `b46bd07a4bff` | SUPERSEDED | 4 | +309/-34 | 2026-09-08 |
| `fix/margin-reserve-layer-price-20260912` | `2276d2bef072` | SUPERSEDED | 2 | +65/-2 | 2026-09-12 |
| `fix/market-db-readonly-r05-20260908` | `4fb181228218` | SUPERSEDED | 4 | +421/-71 | 2026-09-08 |
| `fix/neutral-replacement-reduce-only-20260912` | `cf8b61e23c4f` | SUPERSEDED | 3 | +146/-4 | 2026-09-12 |
| `fix/notifier-delivery-confirmation-20260912` | `53ba653fa639` | SUPERSEDED | 2 | +113/-8 | 2026-09-12 |
| `fix/output-runtime-json-ignore-20260912` | `8f62716477bd` | SUPERSEDED | 2 | +30/-0 | 2026-09-12 |
| `fix/p0-execution-safety` | `9ef914e2e438` | SUPERSEDED | 15 | +2279/-160 | 2026-08-28 |
| `fix/pending-grid-gate-r02-r04-20260908` | `da6a0a980840` | SUPERSEDED | 3 | +222/-62 | 2026-09-08 |
| `fix/process-lock-aba-r03-20260908` | `c52649f31fae` | SUPERSEDED | 4 | +200/-29 | 2026-09-08 |
| `fix/recovered-input-r07-20260908` | `d31784a75f44` | SUPERSEDED | 2 | +40/-6 | 2026-09-08 |
| `fix/replay-reproducibility` | `4b7c990e6e9c` | SUPERSEDED | 10 | +2152/-1 | 2026-08-28 |
| `fix/repo-hygiene-ci-portability-20260912` | `66697b56a9db` | SUPERSEDED | 5 | +119/-16 | 2026-09-12 |
| `fix/research-governance-f15-f16-20260908` | `fb69e08d4791` | SUPERSEDED | 5 | +148/-6 | 2026-09-08 |
| `fix/research-selection-governance-20260912` | `c7ce0dd65f84` | SUPERSEDED | 9 | +1192/-3 | 2026-09-12 |
| `fix/reset-unknown-pid-r10-20260908` | `f4f2f8d51225` | SUPERSEDED | 2 | +38/-3 | 2026-09-08 |
| `fix/review-config-precedence-f17-20260908` | `7b73aa715f27` | SUPERSEDED | 3 | +40/-6 | 2026-09-08 |
| `fix/runtime-event-data-dir-20260912` | `9e1ca9ecfb84` | SUPERSEDED | 6 | +116/-12 | 2026-09-12 |
| `fix/runtime-event-ledger-path-20260912` | `1261ceab1f67` | SUPERSEDED | 4 | +55/-13 | 2026-09-12 |
| `fix/runtime-safety-f05-f08-20260908` | `a4c8d8610050` | UNIQUE_CONTENT | 5 | +82/-0 | 2026-09-08 |
| `fix/shared-grid-level-quantization-20260912` | `e172fac40ae1` | SUPERSEDED | 2 | +39/-5 | 2026-09-12 |
| `fix/state-restore-fail-closed-20260912` | `75b597ffdd96` | SUPERSEDED | 2 | +308/-60 | 2026-09-12 |
| `fix/state-write-durability-20260912` | `e98a076d7b90` | SUPERSEDED | 2 | +154/-12 | 2026-09-12 |
| `fix/stop-cancel-empty-identity-20260912` | `bd226818cbc5` | SUPERSEDED | 2 | +83/-2 | 2026-09-12 |
| `fix/test-liveengine-state-isolation-20260912` | `055c2fe7a8b7` | SUPERSEDED | 1 | +17/-6 | 2026-09-12 |
| `fix/third-party-echarts-notice-20260912` | `4c63be0fc825` | SUPERSEDED | 2 | +37/-0 | 2026-09-12 |
| `fix/trend-stop-and-tick-safety-20260912` | `3e99ee06cb8b` | SUPERSEDED | 2 | +247/-17 | 2026-09-12 |
| `fix/weekend-grid-cleanup-safety-20260907` | `b591805f009d` | UNIQUE_CONTENT | 3 | +320/-9 | 2026-09-07 |
| `fix/weekend-grid-close-safety-20260907` | `edf4deab8dbe` | SUPERSEDED | 3 | +354/-62 | 2026-09-08 |
| `fix/weekend-grid-dryrun-close-20260907` | `d03dba7bce4d` | UNIQUE_CONTENT | 2 | +145/-9 | 2026-09-07 |
| `phase3/admission-regime-decomposition-p3-7b` | `46c0b06aa6a6` | UNIQUE_CONTENT | 2 | +909/-0 | 2026-08-31 |
| `phase3/strategy-lineage-equivalence-p3-7c` | `cc4abb27bb94` | UNIQUE_CONTENT | 1 | +116/-0 | 2026-08-31 |
| `test/exclude-manual-dry-run-from-pytest-20260912` | `b43844ccac5e` | SUPERSEDED | 3 | +42/-4 | 2026-09-12 |
| `test/execution-connect-contract-20260912` | `76a1f5115ee6` | SUPERSEDED | 1 | +135/-0 | 2026-09-12 |
| `test/isolate-pending-grid-journal-20260912` | `923956fa4eb0` | SUPERSEDED | 1 | +13/-1 | 2026-09-12 |

