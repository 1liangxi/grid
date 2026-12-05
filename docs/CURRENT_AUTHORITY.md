# Current Project Authority

Effective: 2026-09-08. **Amended 2026-09-13** — see the two caveats below.

This document resolves current-state ambiguity between implementation specifications and later research handoffs. It does not change strategy code or authorize a production change.

> **Caveat 1 — the #2 authority is old.** `RESEARCH_HANDOFF_20260906.md` remains
> the authority for **production enablement**, and that is a decision record,
> which does not expire on its own. But it is a record of 2026-09-06: the
> repository has moved on substantially since, and the handoff does not mention
> the `origin/phase3/*` research branches. Measure the gap rather than trust a
> number:
>
> ```bash
> git log --oneline -1 -- docs/RESEARCH_HANDOFF_20260906.md
> git rev-list --count <that-commit>..HEAD
> ```
>
> Treat its "resolved current state" as *the enablement decisions in force*, not
> as a description of what the code or the repository now contains.

> **Caveat 2 — the flagship is retired, not pending.** The frozen canonical
> replay at `artifacts/replay/canonical-2026-08-29/` **cannot be reproduced**;
> the ETH dataset cache it consumed is gone and is not bound by its manifest. No
> code state reproduces it. Any figure derived from it describes the 2026-08-29
> run only.
>
> **As of 2026-09-13 the owner has closed this: stop trying to reproduce it, and
> stop treating its numbers as the reference.** The **baseline of record** is the
> latest full-period measurement of the current code —
> `2023-01-01 → 2026-08-16`, **+118.3509 %**, max drawdown **−14.3152 %**, 0
> errors — in
> [Baseline Measurement](BASELINE_MEASUREMENT_20260912.md). Always state the
> window. See
> [Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md)
> for the evidence chain, and `docs/DECISIONS.md` D10 for the decision.

## Authority order

1. **Implementation semantics:** current source code plus its regression tests define what the repository can execute.
2. **Production enablement and current research status:** `RESEARCH_HANDOFF_20260906.md` is the authoritative current production/research-state record until a newer explicitly-authoritative handoff supersedes it.
3. **Implementation-capability description:** `CURRENT_STRATEGY_SPEC.md` describes strategy semantics represented by `live_trading/` as of its stated update date. It does **not** by itself enable every represented strategy in production or queue the research actions in its historical “Next v2 changes” section.
4. Dated findings/status documents are evidence/history according to their own labels and the research operating protocol; they do not override a newer authoritative handoff merely because they contain a proposed next action.

## Resolved current state

The 2026-09-06 handoff therefore controls current production enablement:

- BTC Grid: B0;
- ETH Grid: causal C9;
- BTC/ETH/SOL Trend: bilateral D20/D5;
- **SOL Grid: excluded**;
- allocator: `K=1`, Grid over Trend, Grid preempts Trend;
- new-alpha research: paused;
- no active strategy experiment is queued;
- no production strategy, allocator, execution, capital, leverage, or parameter change is authorized by the older strategy spec or its “Next v2 changes” section.

The SOL Grid section in `CURRENT_STRATEGY_SPEC.md` is therefore an implementation-capability description, not evidence that SOL Grid is currently production-enabled.

## Evidence entrance

Machine-readable evidence identities and location status are indexed in `research_evidence_index.json`. An entry whose artifact location is not recorded is explicitly marked unresolved rather than silently treated as reproducible. A SHA without a resolvable artifact/protocol location is identity evidence, not a complete reproduction entrance.

**Partly empty is not partly safe.** The canonical baseline is the worked
example of what this section is guarding against: it carries a recorded SHA, a
recorded generation commit, a recorded database hash, and a recorded dependency
lock — and it still cannot be reproduced, because one input the strategy reads
was never bound. A complete-looking provenance record is not proof of
reproducibility; only a successful re-run is. See
[Canonical Baseline: Why It Cannot Be Reproduced](CANONICAL_BASELINE_NOT_REPRODUCIBLE.md).
