# Research Selection and Promotion Governance

## Purpose

This document governs the decision made **across multiple experiment candidates**.
`docs/CANONICAL_EXPERIMENT_PROTOCOL.md` and `tools/experiment_provenance.py`
bind one experiment. They do not, by themselves, make a completed experiment a
valid winner after repeated candidate search.

The machine-readable contract is implemented by:

- `artifacts/experiments/selection.schema.json`; and
- `tools/research_selection.py`.

A `COMPLETED` experiment means that the experiment ran under its declared
provenance contract. It does **not** mean that the candidate is statistically or
methodologically eligible for promotion.

## Two-stage evidence contract

Candidate selection has two documents.

### 1. `SELECTION_PLAN`

The plan must exist before candidate results are used for the selection decision.
It freezes:

- `family_id`;
- `claim_scope`: `EXPLORATORY` or `PROMOTION`;
- the complete sorted set of candidate experiment `intent_identity` values;
- `family_size`, which must equal that frozen set size;
- the selection metric and `maximize` / `minimize` direction;
- the selection rule;
- the evidence class and validation design; and
- the declared selection-bias control.

`family_identity` is the SHA-256 of the canonical pre-result plan projection.
Adding or deleting a candidate after seeing results invalidates that identity.
A family of 231 candidates therefore has a family size of 231 and must account
for all 231 frozen candidate intent identities. The number itself is not a
verdict; hiding part of the searched family is the governance failure.

### 2. `SELECTION_DECISION`

The decision references the frozen `family_identity` and records one result for
every candidate in the family:

- candidate `intent_identity`;
- exact completed `manifest_identity`; and
- the numeric value of the frozen selection metric.

The decision must account for the complete family. For `PROMOTE` or
`KEEP_RESEARCH`, the selected candidate must be a winner under the frozen metric
direction. `REJECT` selects no candidate. `decision_identity` binds the complete
post-result decision document.

The candidate result records bind selection to exact completed experiment
manifests, but they do not replace normal completed-manifest artifact-byte
verification. Experiment manifests must still be validated under the canonical
experiment protocol.

## Exploration is allowed

Exploratory work remains intentionally cheap. An `EXPLORATORY` plan may use:

- `DEVELOPMENT_REUSE`;
- `IN_SAMPLE_DEVELOPMENT`; and
- `NONE_EXPLORATORY`.

That declaration is an explicit statement that no family-level correction or
selection-bias control is being claimed. Such a family may produce
`KEEP_RESEARCH` or `REJECT`, but it cannot produce a valid `PROMOTE` decision.

This preserves fast hypothesis generation without laundering exploratory search
into promotion evidence.

## Promotion boundary

A `PROMOTION` plan fails closed if any of the following is true:

- the candidate family is not explicitly frozen;
- `family_size` differs from the frozen candidate set;
- the evidence class is `DEVELOPMENT_REUSE`;
- the validation design is `IN_SAMPLE_DEVELOPMENT`;
- the bias-control method is `NONE_EXPLORATORY`; or
- a multi-candidate family claims `PREDECLARED_SINGLE_CANDIDATE`.

A promotion decision additionally fails if it omits any frozen candidate, adds
an undeclared candidate, selects a non-winner under the frozen metric direction,
or does not reference the frozen family identity.

The explicit promotion gate is:

```text
python -m tools.research_selection promotion-eligible PLAN.json DECISION.json
```

Exit success means only that the selection-governance documents satisfy this
contract. It does not prove economic value, real-exchange execution quality, or
a statistical property that the selected method itself does not establish.

## Validation design and multiplicity are separate

Do not treat data-split design and multiple-comparison / selection-bias control
as interchangeable.

Validation designs currently include:

- `FROZEN_CROSS_WINDOW`;
- `PREDECLARED_HOLDOUT`;
- `WALK_FORWARD`; and
- `PROSPECTIVE`.

These describe **where and how evaluation is performed**. Repeated selection can
still contaminate a holdout if it is inspected and reused adaptively.

Selection-bias controls currently include:

- `HOLM`;
- `FDR_BH`;
- `WHITE_REALITY_CHECK`;
- `SPA`;
- `DEFLATED_SHARPE_RATIO`;
- `PBO`; and
- `PREDECLARED_SINGLE_CANDIDATE` for a genuinely one-candidate family.

These methods answer different questions and are not interchangeable. The schema
records which method was declared; it does not claim that every method is valid
for every statistic or research design. The method description must state how it
is applied to the actual candidate family.

In particular, this repository does **not** impose Bonferroni as a universal
rule. The correct control depends on the hypothesis family, dependence structure,
metric, and research objective. A methodologically inappropriate correction is
not made correct merely by being conservative.

## Evidence-class alignment

The evidence classes remain those defined by
`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`:

- `DEVELOPMENT_REUSE`;
- `CROSS_WINDOW_ROBUSTNESS`;
- `VERIFIED_HISTORICAL_OOS`; and
- `PROSPECTIVE_OOS`.

The selection manifest does not upgrade historical lineage. If the research
history does not independently support OOS status, use the conservative evidence
class. A selection-bias method cannot turn reused development history into
untouched OOS data.

## Operating rule

For strategy research:

1. create the individual `PLANNED` experiment manifests;
2. before inspecting selection results, freeze the candidate family and selection
   rule in a `SELECTION_PLAN`;
3. run and complete the candidates under the canonical experiment protocol;
4. record the complete family result set in a `SELECTION_DECISION`; and
5. before any candidate is described as promoted, adopted, canonical, or ready
   for production consideration, require `promotion-eligible` to pass.

If a result inspires a new candidate, that candidate belongs to a new family or
a new development cycle. Do not append it to the already-observed family and
pretend the original selection plan remained predeclared.

## Scope boundary

This contract governs candidate selection evidence. It does not authorize live
trading, change production strategy parameters, rotate exchange credentials, or
rewrite Phase 2 canonical replay evidence.
