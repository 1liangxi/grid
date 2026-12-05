"""Generate and check the machine-readable document status registry.

Answers one question per document: **may this be used for current decisions?**

The registry lives in `docs/document_status.json`. This tool is the only
supported way to change it:

    python tools/build_document_status.py --init     # write it from the tree
    python tools/build_document_status.py --check    # fail on any drift

`--init` derives a status for every tracked Markdown file from explicit rules
plus a small list of named authorities, so adding a document is mechanical. A
document the rules cannot classify is written as `UNCLASSIFIED`, and `--check`
fails while any `UNCLASSIFIED` entry exists. That is the point: a new document
cannot quietly become authority, and it cannot be left out of the registry
either.

Design note: an earlier, superseded attempt at this repository reorganisation
had the same idea (`docs/document_status.json` + a coverage test). Its artifacts
are preserved at `.local-evidence/preserved-docs-truth-map-20260912/`. This
implementation classifies the tree as it stands after the 2026-09-12/13
reorganisation.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import registry_support as support  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "docs" / "document_status.json"

# The shared helper needs the vocabulary and the file path; the definitions are
# declared below, so the facade is built after them.
REGISTRY_FACADE: support.Registry | None = None

STATUS_DEFINITIONS = {
    "STATUS_INDEX":
        "Routing/index document. Identifies authority; does not itself define "
        "strategy, execution, or runtime semantics.",
    "CURRENT_AUTHORITY":
        "Current authority for its stated scope, subject to the precedence order "
        "in docs/CURRENT_AUTHORITY.md.",
    "CURRENT_SUPPORT":
        "Current supporting design or status material. Source code, tests, and "
        "scoped authority documents take precedence over it.",
    "HISTORICAL_BASELINE":
        "A frozen repository/evidence snapshot. Its dates, counts, and workspace "
        "state describe a past tree, not the current one.",
    "HISTORICAL_EVIDENCE":
        "Retained evidence of a past audit, experiment, decision, or "
        "implementation stage. Never a current-state instruction by itself.",
    "SUPERSEDED_GUIDANCE":
        "Unsafe for current decisions despite current/final/plan wording. The "
        "`replacement` field names what to use instead.",
    "DORMANT":
        "Describes code or a component that exists and still runs, but that "
        "nothing schedules or launches, so it is not part of the current "
        "running system. Neither current (do not treat it as live) nor "
        "superseded (do not delete it): its components may still be imported by "
        "running code. The `note` field says which.",
    "UNVERIFIED_EXTERNAL_REFERENCE":
        "Vendor or third-party reference material describing another project. It "
        "is not authority for this repository regardless of how well its "
        "identity is established, because its subject is a different system. "
        "Whether its version and ownership have been pinned varies by source; "
        "check NOTICE rather than assuming either way.",
    "UNCLASSIFIED":
        "Not yet classified. `--check` fails while any entry has this status. "
        "A human must assign a real status before the change can land.",
}

# Documents whose authority is a deliberate decision rather than a rule.
NAMED_AUTHORITY = {
    "AGENTS.md": "CURRENT_AUTHORITY",
    "NOTICE": "CURRENT_SUPPORT",
    "README.md": "STATUS_INDEX",
    "WEEKEND_GRID_REPORT.md": "HISTORICAL_EVIDENCE",
    "conftest.py": "CURRENT_SUPPORT",
    "live_trading/README.md": "CURRENT_AUTHORITY",
    "docs/README.md": "STATUS_INDEX",
    "docs/AGENT_HANDOFF.md": "CURRENT_AUTHORITY",
    "docs/CURRENT_AUTHORITY.md": "CURRENT_AUTHORITY",
    "docs/AI_OPERATING_CONTRACT.md": "CURRENT_AUTHORITY",
    "docs/CURRENT_STRATEGY_SPEC.md": "CURRENT_AUTHORITY",
    "docs/EXECUTION_SAFETY.md": "CURRENT_AUTHORITY",
    "docs/EXECUTION_REPLAY_SPEC.md": "CURRENT_AUTHORITY",
    "docs/REPLAY_REPRODUCIBILITY.md": "CURRENT_AUTHORITY",
    "docs/PHASE2D_BASELINE.md": "HISTORICAL_BASELINE",
    "docs/LOCAL_ARTIFACT_STORAGE.md": "CURRENT_AUTHORITY",
    "docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md": "CURRENT_AUTHORITY",
    "docs/RESEARCH_TASK_PLAYBOOK.md": "CURRENT_AUTHORITY",
    "docs/RESEARCH_SELECTION_GOVERNANCE.md": "CURRENT_AUTHORITY",
    "docs/RESEARCH_HANDOFF_20260906.md": "CURRENT_AUTHORITY",
    "docs/RESEARCH_EVIDENCE_STATUS_20260902.md": "HISTORICAL_EVIDENCE",
    "docs/DOCUMENTATION_TRUTH_MAP.md": "CURRENT_AUTHORITY",
    "docs/DECISIONS.md": "CURRENT_AUTHORITY",
    "docs/CURRENT_STATE_INVENTORY.md": "CURRENT_SUPPORT",
    "docs/CLEANUP_PASS_20260912.md": "HISTORICAL_EVIDENCE",
    "docs/DELETION_CANDIDATES_20260912.md": "CURRENT_SUPPORT",
    "docs/BRANCH_CENSUS_20260913.md": "CURRENT_SUPPORT",
    "docs/BASELINE_MEASUREMENT_20260912.md": "CURRENT_SUPPORT",
    "docs/SERVER_VS_LOCAL_BACKTEST_20260913.md": "CURRENT_SUPPORT",
    "docs/REPLAY_DATA_PROVENANCE_20260912.md": "CURRENT_SUPPORT",
    "docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md": "CURRENT_SUPPORT",
    "docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md": "HISTORICAL_EVIDENCE",
    "docs/PROVENANCE_INVESTIGATIONS_20260912.md": "CURRENT_SUPPORT",
    "docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md": "HISTORICAL_EVIDENCE",
    "docs/SESSION_ACTIONS_AND_FINDINGS_20260913.md": "HISTORICAL_EVIDENCE",
    "docs/SESSION_ACTIONS_AND_FINDINGS_20260914.md": "HISTORICAL_EVIDENCE",
    "docs/REPOSITORY_CLEANUP_AUDIT.md": "HISTORICAL_BASELINE",
    "docs/LIVE_DATA_FALLBACK_POLICY_20260816.md": "CURRENT_SUPPORT",
    "docs/GLOSSARY.md": "CURRENT_SUPPORT",
    "docs/IMPLEMENTATION_CHECKLIST.md": "CURRENT_SUPPORT",
    "docs/CANONICAL_EXPERIMENT_PROTOCOL.md": "CURRENT_AUTHORITY",
    "docs/STRATEGY_RESEARCH_STATUS_20260906.md": "CURRENT_SUPPORT",
}

# Code or components that exist and run but that nothing schedules. These need
# an explicit classification because the status set otherwise forces a choice
# between "current" (which would invite someone to run it) and "superseded"
# (which would invite someone to delete it). Neither is true.
NAMED_DORMANT = {
    "weekend_grid_bot/README.md":
        "The standalone weekend grid bot is the project's origin codebase and "
        "still runs, but nothing schedules or launches it. Ten of its modules "
        "(bot, run, dashboard, ledger, state, risk, notify, event_store, crypto, "
        "test_dry_run) are its own runtime and are not imported by the "
        "integrated engine. Four are load-bearing and must not be removed: "
        "config, grid, sodex_client and process_lock, which live_trading/ "
        "imports.",
}

# Replacement target for superseded material, keyed by a path prefix or exact
# path. Only entries that are actually SUPERSEDED need a replacement.
SUPERSEDED_REPLACEMENT = {
    "docs/BTC_RANGE_GRID_STRATEGY.md": "docs/CURRENT_STRATEGY_SPEC.md",
    "docs/FINAL_STRATEGY_CONCLUSION.md": "docs/CURRENT_AUTHORITY.md",
    "docs/SYSTEM_OVERVIEW.md": "docs/CURRENT_AUTHORITY.md",
    "docs/RESEARCH_HANDOFF_20260903.md": "docs/RESEARCH_HANDOFF_20260906.md",
}

# Explicit SUPERSEDED assignments; everything else gets a rule-based status.
# The named tables are consulted before the path rules, so a path that both is
# named here and matches a rule keeps the named status:
# docs/RESEARCH_JOURNEY_20260818.md matches the dated-name rule but is
# SUPERSEDED, which is the more specific and more useful warning.
NAMED_SUPERSEDED = set(SUPERSEDED_REPLACEMENT) | {
    "docs/NEW_DATA_SOURCES_PLAN.md",
}

# Historical research notes that predate the current production state. Listed
# by rule rather than by hand so a newly added dated note is still classified.
HISTORICAL_NAME_SUFFIXES = ("_20260815.md", "_20260816.md", "_20260817.md",
                            "_20260818.md", "_20260819.md", "_20260820.md")

# Dated research findings for a period already superseded by a newer handoff.
HISTORICAL_RESEARCH_PREFIXES = (
    "docs/STRATEGY_RESEARCH_2026",
    "docs/STRATEGY_RESEARCH_FINDINGS_2026",
)

# Vendored third-party snapshots. Ownership, licence and version were resolved
# on 2026-09-13 (MIT; pinned to upstream `7e7668b2`, see NOTICE), but their
# documentation still describes another project's system, so none of it is
# authority for this repository. `UNVERIFIED_EXTERNAL_REFERENCE` records that
# difference in scope, not an outstanding paperwork gap.
VENDORED_PREFIXES = ("repo_grid_fleet/",)

# Archived material is classified by *where it is*, and the registry records that
# as one verified count rather than one entry per file.
#
# Why: before 2026-09-13 every tracked document needed an entry, so 43 archived
# documents produced 43 rule-derived rows saying `HISTORICAL_EVIDENCE`. The path
# already says that, visibly, to anyone who opens it -- the entries proved only
# that the rule had run, and they inflated the registry to 123 rows of which 78
# were rule-derived. A registry is worth reading in proportion to how much of it
# someone actually judged.
#
# The guarantee is kept, not dropped: `--check` verifies the recorded count
# against the tree, so the class claim is still machine-checked, and a document
# moved *out* of an archive becomes current-surface and needs a real entry.
LOCATION_COVERED = {
    "docs/archive/": {
        "status": "HISTORICAL_EVIDENCE",
        "reason": "Retained evidence of a past audit, experiment or stage, kept "
                  "in an archive directory. Never a current-state instruction by "
                  "itself, which is what the path already tells a reader.",
    },
    "scripts/archive/": {
        "status": "HISTORICAL_EVIDENCE",
        "reason": "Archived research and diagnostic scripts. Off the current "
                  "command surface by location.",
    },
}


def tracked_files() -> list[str]:
    return support.tracked_files(ROOT)


REGISTRY_FACADE = support.Registry(
    root=ROOT,
    relative_path="docs/document_status.json",
    purpose="Which documents may be used for current decisions.",
    tool="tools/build_document_status.py",
    definitions_key="statuses",
    definitions=STATUS_DEFINITIONS,
)


# Origins record *why* an entry got its status, because the two reasons carry
# very different weight. A `named` entry was assigned individually -- someone
# looked at that document and decided. A `rule` entry follows from where the
# file is filed, which places it correctly relative to current authority but
# asserts nothing about what the document says. `--coverage` reports the split,
# and docs/AI_OPERATING_CONTRACT.md states what each kind does and does not
# establish.
ORIGIN_NAMED = "named"
ORIGIN_RULE = "rule"


def classify_with_origin(rel: str) -> tuple[str, str | None, str]:
    """Return (status, replacement, origin) for one tracked document."""
    if rel in NAMED_DORMANT:
        return "DORMANT", None, f"{ORIGIN_NAMED}:dormant"
    if rel in NAMED_AUTHORITY:
        return NAMED_AUTHORITY[rel], None, f"{ORIGIN_NAMED}:authority"
    if rel in NAMED_SUPERSEDED:
        return ("SUPERSEDED_GUIDANCE",
                SUPERSEDED_REPLACEMENT.get(rel, "docs/CURRENT_AUTHORITY.md"),
                f"{ORIGIN_NAMED}:superseded")
    if rel.startswith("docs/sodex/"):
        return "UNVERIFIED_EXTERNAL_REFERENCE", None, f"{ORIGIN_RULE}:docs-sodex"
    if rel.startswith(VENDORED_PREFIXES):
        return "UNVERIFIED_EXTERNAL_REFERENCE", None, f"{ORIGIN_RULE}:vendored"
    if rel.startswith("docs/archive/"):
        if rel.endswith(("README.md",)):
            return "STATUS_INDEX", None, f"{ORIGIN_RULE}:archive-readme"
        return "HISTORICAL_EVIDENCE", None, f"{ORIGIN_RULE}:archive"
    if rel.startswith(HISTORICAL_RESEARCH_PREFIXES):
        return "HISTORICAL_EVIDENCE", None, f"{ORIGIN_RULE}:historical-research"
    if rel.startswith("docs/") and rel.endswith(HISTORICAL_NAME_SUFFIXES):
        return "HISTORICAL_EVIDENCE", None, f"{ORIGIN_RULE}:dated-name"
    if rel.endswith(("README.md",)):
        return "STATUS_INDEX", None, f"{ORIGIN_RULE}:readme"
    return "UNCLASSIFIED", None, f"{ORIGIN_RULE}:none"


def classify(rel: str) -> tuple[str, str | None]:
    status, replacement, _ = classify_with_origin(rel)
    return status, replacement


def coverage() -> list[tuple[str, int]]:
    """Count entries by origin, most common first."""
    counts: dict[str, int] = {}
    for entry in build()["entries"]:
        _, _, origin = classify_with_origin(entry["path"])
        counts[origin] = counts.get(origin, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def coverage_summary() -> str:
    """One-line form of coverage().

    `docs/DOCUMENTATION_TRUTH_MAP.md` quotes this exact line and
    `scripts/check_doc_truth.py` fails when the quote and the tool disagree, so
    the documented figure cannot drift the way that map's old status table did.
    """
    rows = coverage()
    total = sum(n for _, n in rows)
    judged = sum(n for origin, n in rows
                 if origin.startswith(ORIGIN_NAMED + ":"))
    return (f"{total} registered documents: {judged} assigned individually, "
            f"{total - judged} derived from a path rule")


def build() -> dict:
    files = [p for p in tracked_files() if p.endswith(".md")]
    # Non-Markdown governance files that still carry authority.
    for extra in ("AGENTS.md", "NOTICE"):
        if (ROOT / extra).is_file():
            files.append(extra)
    tracked_markdown = sorted(set(files))

    entries = []
    for rel in tracked_markdown:
        if any(rel.startswith(prefix) for prefix in LOCATION_COVERED):
            continue
        status, replacement = classify(rel)
        entry: dict[str, str] = {"path": rel, "status": status}
        if replacement:
            entry["replacement"] = replacement
        if rel in NAMED_DORMANT:
            entry["note"] = NAMED_DORMANT[rel]
        entries.append(entry)

    covered = {
        prefix: {
            "status": rule["status"],
            "reason": rule["reason"],
            "count": sum(1 for rel in tracked_markdown
                         if rel.startswith(prefix)),
        }
        for prefix, rule in LOCATION_COVERED.items()
    }

    return {
        "schema_version": "1.0",
        "purpose": "Which documents may be used for current decisions.",
        "authority_rule": "docs/CURRENT_AUTHORITY.md",
        "maintained_by": "tools/build_document_status.py",
        "covered_by_location": covered,
        "statuses": STATUS_DEFINITIONS,
        "entries": entries,
    }


def load() -> dict | None:
    return support.load(REGISTRY_FACADE)


def check(registry: dict) -> list[str]:
    failures: list[str] = support.definition_failures(REGISTRY_FACADE, registry)
    built = build()
    actual = {e["path"] for e in built["entries"]}
    recorded = {e["path"] for e in registry.get("entries", [])}

    for rel in sorted(actual - recorded):
        failures.append(f"tracked document missing from the registry: {rel}")
    for rel in sorted(recorded - actual):
        failures.append(f"registry lists a document that is not tracked: {rel}")

    # `covered_by_location` is a class claim, so it is verified as one: the
    # recorded counts must match the tree. Without this, narrowing the registry
    # would have traded 43 verifiable rows for an unverifiable sentence.
    recorded_covered = registry.get("covered_by_location") or {}
    for prefix, rule in LOCATION_COVERED.items():
        entry = recorded_covered.get(prefix)
        if not isinstance(entry, dict):
            failures.append(
                f"registry does not record what covers {prefix}; run --init")
            continue
        expected = built["covered_by_location"][prefix]["count"]
        if entry.get("count") != expected:
            failures.append(
                f"{prefix} count says {entry.get('count')} but the tree has "
                f"{expected}; run --init")
        if entry.get("status") != rule["status"]:
            failures.append(
                f"{prefix} status says {entry.get('status')!r} but the tool "
                f"assigns {rule['status']!r}; run --init")
    for prefix in sorted(set(recorded_covered) - set(LOCATION_COVERED)):
        failures.append(
            f"registry records location coverage for {prefix}, which the tool "
            f"does not define; run --init")

    valid = set(STATUS_DEFINITIONS)
    for entry in registry.get("entries", []):
        status = entry.get("status")
        if status not in valid:
            failures.append(
                f"{entry.get('path')}: unknown status {status!r}")
        if status == "UNCLASSIFIED":
            failures.append(
                f"{entry.get('path')}: UNCLASSIFIED - assign a real status in "
                f"tools/build_document_status.py")
        if status == "SUPERSEDED_GUIDANCE" and not entry.get("replacement"):
            failures.append(
                f"{entry.get('path')}: SUPERSEDED_GUIDANCE requires a "
                f"'replacement' path")
        if status == "DORMANT" and not entry.get("note"):
            failures.append(
                f"{entry.get('path')}: DORMANT requires a 'note' saying which "
                f"parts are still imported and must not be removed")
        replacement = entry.get("replacement")
        if replacement and replacement not in actual:
            failures.append(
                f"{entry.get('path')}: replacement {replacement} does not exist")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true",
                        help="write the registry from the current tree")
    parser.add_argument("--check", action="store_true",
                        help="fail if the registry and the tree disagree")
    parser.add_argument("--coverage", action="store_true",
                        help="report how far each status was actually judged, "
                             "rather than derived from a path rule")
    args = parser.parse_args()

    if args.coverage:
        rows = coverage()
        print(coverage_summary())
        for origin, n in rows:
            print(f"  {n:4d}  {origin}")
        print("\nA rule-derived status says where a document is filed, not what "
              "it says. See docs/AI_OPERATING_CONTRACT.md section 7.")
        return 0

    if args.init:
        data = build()
        REGISTRY.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                            encoding="utf-8")
        counts: dict[str, int] = {}
        for entry in data["entries"]:
            counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        print(f"wrote {REGISTRY.relative_to(ROOT)} "
              f"({len(data['entries'])} entries)")
        for status, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"  {status:<30} {n}")
        return 0

    registry = load()
    if registry is None:
        print(f"registry missing: {REGISTRY.relative_to(ROOT)}; run --init",
              file=sys.stderr)
        return 1
    failures = check(registry)
    for line in failures:
        print(f"FAIL {line}")
    print(f"[document status failures: {len(failures)}]")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
