"""Generate and check the research findings ledger.

One question per conclusion: **what was asked, what was concluded, and where is
the evidence?**

Why this exists
===============

`docs/research_evidence_index.json` indexes artifact *identities*: where a replay
report lives, whether it can be reproduced. It does not record what was learned.
Conclusions instead live in dated documents — `STRATEGY_RESEARCH_FINDINGS_20260903_*`
and its siblings, plus nine archived `*_FINDINGS_20260815.md` — and the only
curated pointer between them is `docs/RESEARCH_HANDOFF_20260906.md`, which is a
record of one day and says so.

The practical result is that an agent asking "has this been tried?" can only read
every dated document in hope, or trust a handoff written weeks earlier. The
expensive case is not a missed success, it is **redoing something already shown
not to work**, which costs a full experiment and leaves no trace that it was the
second time.

So a conclusion gets a row:

    question   -- what was asked
    verdict    -- SUPPORTED / REFUTED / INCONCLUSIVE / SUPERSEDED
    evidence   -- the documents and artifacts that establish it

Why the trigger is a document
=============================

Nothing can detect that an experiment reached a conclusion. What *is* detectable
is that a findings document appeared, so that is the trigger: a new document whose
name contains `FINDINGS` must be cited by at least one row. If no document is
written then no conclusion exists as an artifact at all, and no check can help
with that — `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` already requires the
write-up.

`--init` records the documents that existed when the gate was created as
`grandfathered`, so the gate applies going forward rather than demanding that
fifteen historical documents be read and summarised retroactively. `--check`
reports how many grandfathered documents have no row, so the unrowed part stays
**visible** rather than being quietly implied to be complete.

Evidence is required, and checked
================================

A row with no evidence is a rumour with a schema. Every `evidence` path must be a
tracked file, and the row must name at least one. This is the rule that keeps the
ledger from decaying into assertions.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import registry_support as support  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "research_findings_ledger.json"

VERDICT_DEFINITIONS = {
    "SUPPORTED":
        "The evidence establishes the claim for the stated window. It is not a "
        "promotion decision: a supported finding still needs the selection "
        "governance in docs/RESEARCH_SELECTION_GOVERNANCE.md.",
    "REFUTED":
        "The evidence establishes that the claim does not hold, for the stated "
        "window. The most valuable verdict to record, because it is the one that "
        "prevents an experiment from being repeated.",
    "INCONCLUSIVE":
        "The experiment ran and settled nothing: insufficient data, a confound, "
        "or a result inside noise. Record which of those, so the next attempt "
        "does not repeat the same design.",
    "SUPERSEDED":
        "Was a finding, has been replaced by a later one. Name the replacement "
        "in `superseded_by` so a reader lands somewhere.",
}

REQUIRED_FIELDS = ("id", "question", "verdict", "evidence")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,79}$")

REGISTRY = support.Registry(
    root=ROOT,
    relative_path="docs/research_findings_ledger.json",
    purpose="What each research conclusion was, and the evidence for it.",
    tool="tools/build_findings_ledger.py",
    definitions_key="verdicts",
    definitions=VERDICT_DEFINITIONS,
)


def tracked_files() -> list[str]:
    return support.tracked_files(ROOT)


def load() -> dict | None:
    return support.load(REGISTRY)


def in_scope(rel: str) -> bool:
    """A document that presents itself as reporting research conclusions.

    Naming is the only automatic signal available, and this repository has used
    several conventions. The first version of this gate matched the substring
    `FINDINGS` alone, which was **too narrow and leaked**: `STRATEGY_RESEARCH_20260813.md`
    is a 765-line research log containing a failed gating experiment, and a doc
    named `docs/STRATEGY_RESEARCH_20260914.md` -- the repository's own convention
    for a dated research note -- would have been indexed by nobody.

    The rule is therefore: the name says it reports findings. Status, handoff,
    journey, evidence-status, protocol and governance documents are *not* in
    scope -- they record state or process, and the document registry already
    gives each of them a role.

    Adding a convention here is a reviewed change; adding it retroactively
    exposes documents that the narrower rule missed, which is the point.
    """

    if not (rel.startswith("docs/") and rel.endswith(".md")):
        return False
    name = pathlib.PurePosixPath(rel).name.upper()
    if "FINDINGS" in name:
        return True
    # Dated research notes, e.g. STRATEGY_RESEARCH_20260813.md. Excludes the
    # protocol (STRATEGY_RESEARCH_OPERATING_PROTOCOL.md), which has no date.
    return bool(re.match(r"^STRATEGY_RESEARCH_\d{8}", name))


def build(grandfathered: list[str] | None = None) -> dict:
    return {
        "schema_version": "1.0",
        "purpose": "What each research conclusion was, and the evidence for it.",
        "maintained_by": "tools/build_findings_ledger.py",
        "gate_created": "2026-09-13",
        "verdicts": VERDICT_DEFINITIONS,
        "grandfathered": grandfathered if grandfathered is not None else [],
        "findings": [],
    }


def check(ledger: dict, tracked: list[str]) -> tuple[list[str], int]:
    """Return (failures, unrowed_grandfathered_count)."""

    failures: list[str] = support.definition_failures(REGISTRY, ledger)

    grandfathered = ledger.get("grandfathered")
    findings = ledger.get("findings")
    if not isinstance(grandfathered, list) or not isinstance(findings, list):
        return ["ledger is malformed: 'grandfathered' and 'findings' must be "
                "lists"], 0

    tracked_set = set(tracked)
    cited: set[str] = set()
    seen_ids: set[str] = set()
    for row in findings:
        if not isinstance(row, dict):
            failures.append(f"malformed finding row: {row!r}")
            continue
        identifier = row.get("id")
        if not isinstance(identifier, str) or not SLUG_RE.match(identifier):
            failures.append(
                f"row id must be a short lower-case slug, got {identifier!r}")
        elif identifier in seen_ids:
            failures.append(f"duplicate finding id: {identifier}")
        else:
            seen_ids.add(identifier)

        for field in REQUIRED_FIELDS:
            if not row.get(field):
                failures.append(
                    f"{identifier or row!r}: missing required field {field!r}")

        verdict = row.get("verdict")
        if verdict and verdict not in VERDICT_DEFINITIONS:
            failures.append(
                f"{identifier}: unknown verdict {verdict!r}; use one of "
                f"{', '.join(sorted(VERDICT_DEFINITIONS))}")
        if verdict == "SUPERSEDED" and not row.get("superseded_by"):
            failures.append(
                f"{identifier}: verdict SUPERSEDED requires 'superseded_by'")

        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            failures.append(
                f"{identifier}: needs at least one evidence path; a conclusion "
                f"with no evidence is an assertion")
            continue
        for item in evidence:
            if not isinstance(item, str):
                failures.append(f"{identifier}: evidence entry {item!r} is not a path")
                continue
            cited.add(item)
            if item not in tracked_set:
                failures.append(
                    f"{identifier}: evidence {item} is not a tracked file")

    stale_baseline = sorted(set(grandfathered) - tracked_set)
    if stale_baseline:
        failures.append(
            "'grandfathered' lists documents that are no longer tracked: "
            + ", ".join(stale_baseline)
            + " -- remove them so the baseline keeps describing the tree"
        )

    in_scope_docs = [rel for rel in tracked if in_scope(rel)]
    undeclared = sorted(
        rel for rel in in_scope_docs
        if rel not in set(grandfathered) and rel not in cited
    )
    if undeclared:
        failures.append(
            "findings document(s) with no ledger row: " + ", ".join(undeclared)
            + " -- add one row to docs/research_findings_ledger.json per "
            "conclusion (question, verdict, evidence). The verdict that matters "
            "most is REFUTED: it is what stops the next agent repeating the "
            "experiment."
        )

    unrowed = sum(1 for rel in grandfathered if rel not in cited)
    return failures, unrowed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true",
                        help="create the ledger, or prune its baseline")
    parser.add_argument("--check", action="store_true",
                        help="fail if a findings document has no ledger row")
    args = parser.parse_args()

    tracked = tracked_files()
    present = sorted(rel for rel in tracked if in_scope(rel))

    if args.init:
        existing = load()
        if existing is None:
            LEDGER.write_text(
                json.dumps(build(grandfathered=present), indent=1,
                           ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"wrote {LEDGER.relative_to(ROOT)} "
                  f"({len(present)} grandfathered findings documents)")
            print("  These are a reviewed baseline, not summarised conclusions. "
                  "Run --check to see how many still have no row.")
            return 0
        already = set(existing.get("grandfathered") or [])
        cited = {item for row in existing.get("findings") or []
                 if isinstance(row, dict)
                 for item in (row.get("evidence") or []) if isinstance(item, str)}
        new = sorted(rel for rel in present
                     if rel not in already and rel not in cited)
        if new:
            print("refusing to grandfather new findings documents:", file=sys.stderr)
            for rel in new:
                print(f"  {rel}", file=sys.stderr)
            print("add a ledger row for each conclusion instead of extending the "
                  "baseline.", file=sys.stderr)
            return 1
        existing["grandfathered"] = sorted(already & set(present))
        LEDGER.write_text(
            json.dumps(existing, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"pruned {LEDGER.relative_to(ROOT)} "
              f"({len(existing['grandfathered'])} grandfathered documents)")
        return 0

    ledger = load()
    if ledger is None:
        print(f"ledger missing: {LEDGER.relative_to(ROOT)}; run --init",
              file=sys.stderr)
        return 1
    failures, unrowed = check(ledger, tracked)
    for line in failures:
        print(f"FAIL {line}")
    rows = len(ledger.get("findings") or [])
    print(f"[findings ledger: {rows} row(s); "
          f"{unrowed} grandfathered document(s) still unrowed; "
          f"failures: {len(failures)}]")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
