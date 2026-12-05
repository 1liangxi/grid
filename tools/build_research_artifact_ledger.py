"""Generate and check the research artifact disposition ledger.

One question per hand-written script on the current surface: **what is this, and
is it meant to be here?**

Why this exists
===============

The 2026-09-12/13 cleanup moved 140 research scripts into
`scripts/archive/research/` because nothing referenced them. They had
accumulated one experiment at a time, each individually reasonable, with no point
at which anyone had to say what became of any of them. The same pattern produced
`output/tmp-scripts/` (43 files), five replay-probe directories, a dozen empty
pytest scratch directories and 90 unmerged remote branches.

Nothing was missing from the repository's rules. What was missing was a
**moment of disposition**: a required step that asks "you made this -- does it
stay, does it get archived, is it a deletion candidate?" Without it, the default
outcome is "it stays, undeclared", and undeclared artifacts are indistinguishable
from dead ones a few sessions later. That is exactly the state the cleanup had to
spend a full pass reversing.

So this tool makes disposition mandatory and cheap:

    python tools/build_research_artifact_ledger.py --init    # create it once
    python tools/build_research_artifact_ledger.py --check   # what CI runs

Scope
=====

Depth-1 Python under `scripts/` and `tools/`, excluding `test_*.py`. Tests are
excluded because pytest collects every one of them -- they are bound by
construction, and a registry entry per test file would add noise without adding
information. Everything else hand-written on the current surface needs an entry.

`UNKNOWN` is a legal disposition. The repository's rule is that `UNKNOWN` is not
`DELETE`, and an honest "nobody has looked at this yet" is more useful than a
guess. What is not legal is silence.

The pre-gate boundary
=====================

`--init` records the files that existed when the gate was created as
`pre_gate_surface`, so the gate applies going forward instead of demanding that
185 scripts be classified retroactively. `--init` will **not** add a file to that
list, even if run again: a new file must be declared in `entries` by hand.
Otherwise the escape hatch would be "run --init", and the gate would be
decorative.

The key was called `grandfathered` until 2026-09-13, and the wording here called
it a reviewed baseline. **Nothing reviewed it.** It is a *boundary*: it exists so
that "new" is decidable, and `pre_gate_note` in the ledger says so. Presenting 186
unexamined paths as a review made the gate look stronger than it was.

A measurement on 2026-09-13 split them anyway: 23 strongly bound (reachable from a
live entry point or named by the canonical manifest), 164 bookkeeping-bound
(imported by another script, or mentioned in a document), and 1 bound by nothing
at all. That measurement is recorded in the ledger as evidence. It is deliberately
**not** the gate's criterion, because the reference scan behind it was wrong three
times before it was right.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import registry_support as support  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
LEDGER = ROOT / "docs" / "research_artifact_ledger.json"

DISPOSITION_DEFINITIONS = {
    "CURRENT_TOOL":
        "A supported command on the current surface. Someone would run this on "
        "purpose today.",
    "RESEARCH_LINEAGE":
        "Kept because a documented result or a current script descends from it. "
        "Not a supported entrypoint.",
    "RUNTIME_DEPENDENCY":
        "Loaded or imported at runtime by the live path, so a static "
        "'unreferenced' scan does not see it.",
    "ARCHIVED":
        "Moved to an archive directory. Disposition complete; kept for lineage.",
    "GENERATED_OUTPUT":
        "Written by a tool rather than by hand. Regenerable.",
    "SAFE_DELETE_CANDIDATE":
        "Classified as removable, awaiting an explicit owner approval and an "
        "exact literal path (docs/AI_OPERATING_CONTRACT.md section 4).",
    "UNKNOWN":
        "Not yet examined. Legal, and deliberately visible: UNKNOWN is not "
        "DELETE, and recording it is what keeps it from being mistaken for "
        "either live or dead.",
}

# Only these are hand-written artifacts whose fate is not otherwise recorded.
SURFACE_PREFIXES = ("scripts/", "tools/")

REGISTRY = support.Registry(
    root=ROOT,
    relative_path="docs/research_artifact_ledger.json",
    purpose="What each hand-written current-surface script is, and whether it is "
            "meant to be here.",
    tool="tools/build_research_artifact_ledger.py",
    definitions_key="dispositions",
    definitions=DISPOSITION_DEFINITIONS,
)


def tracked_files() -> list[str]:
    return support.tracked_files(ROOT)


def in_scope(rel: str) -> bool:
    """Hand-written current-surface scripts: depth 1, not a test."""
    if not rel.endswith(".py"):
        return False
    if pathlib.PurePosixPath(rel).name.startswith("test_"):
        return False
    if rel.count("/") != 1:
        return False
    return rel.startswith(SURFACE_PREFIXES)


def build(pre_gate_surface: list[str] | None = None) -> dict:
    """A fresh ledger.

    `pre_gate_surface` is a plain list of paths, and `entries` starts empty: the
    two are alternatives, never both. Only files added after the gate existed need
    an entry, and those are written by hand.
    """
    return {
        "schema_version": "1.0",
        "purpose": "What each hand-written current-surface script is, and whether "
                   "it is meant to be here.",
        "maintained_by": "tools/build_research_artifact_ledger.py",
        "gate_created": "2026-09-13",
        "dispositions": DISPOSITION_DEFINITIONS,
        "pre_gate_surface": (pre_gate_surface
                             if pre_gate_surface is not None else []),
        "entries": [],
    }


def load() -> dict | None:
    return support.load(REGISTRY)


def check(ledger: dict, present: list[str]) -> list[str]:
    failures: list[str] = support.definition_failures(REGISTRY, ledger)

    pre_gate = ledger.get("pre_gate_surface")
    entries = ledger.get("entries")
    if not isinstance(pre_gate, list) or not isinstance(entries, list):
        return ["ledger is malformed: 'pre_gate_surface' and 'entries' must be "
                "lists"]
    pre_gate_set = set(pre_gate) if isinstance(pre_gate, list) else set()
    declared: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            failures.append(f"malformed ledger entry: {entry!r}")
            continue
        rel = entry.get("path")
        disposition = entry.get("disposition")
        if not isinstance(rel, str) or not rel:
            failures.append(f"ledger entry has no path: {entry!r}")
            continue
        if disposition not in DISPOSITION_DEFINITIONS:
            failures.append(
                f"{rel}: unknown disposition {disposition!r}; use one of "
                f"{', '.join(sorted(DISPOSITION_DEFINITIONS))}"
            )
        if rel in declared:
            failures.append(f"{rel}: declared twice")
        declared.add(rel)
        if rel not in present and not rel.startswith("scripts/archive/"):
            failures.append(
                f"{rel}: declared in the ledger but not a tracked file any more; "
                f"remove the entry or point it at where the file went"
            )

    overlap = sorted(pre_gate_set & declared)
    if overlap:
        failures.append(
            "declared in both 'pre_gate_surface' and 'entries': "
            + ", ".join(overlap)
            + " -- declaring a file removes it from the boundary list"
        )

    stale = sorted(pre_gate_set - set(present))
    if stale:
        failures.append(
            "'pre_gate_surface' lists files that are no longer tracked: "
            + ", ".join(stale)
            + " -- remove them so the boundary keeps describing the tree"
        )

    undeclared = sorted(
        rel for rel in present
        if rel not in pre_gate_set and rel not in declared
    )
    if undeclared:
        failures.append(
            "new current-surface script(s) with no recorded disposition: "
            + ", ".join(undeclared)
            + " -- add each to 'entries' in docs/research_artifact_ledger.json "
            "with a disposition. UNKNOWN is a valid answer; silence is not. Ask "
            "what becomes of this file before the task is finished, because that "
            "question does not get easier later."
        )

    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", action="store_true",
                        help="create the ledger from the current tree")
    parser.add_argument("--check", action="store_true",
                        help="fail if a current-surface script has no disposition")
    args = parser.parse_args()

    present = sorted(rel for rel in tracked_files() if in_scope(rel))

    if args.init:
        existing = load()
        if existing is None:
            ledger = build(pre_gate_surface=present)
            LEDGER.write_text(
                json.dumps(ledger, indent=1, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            print(f"wrote {LEDGER.relative_to(ROOT)} "
                  f"({len(present)} pre-gate scripts)")
            print("  A BOUNDARY, not a review: these files are not individually "
                  "classified. The gate applies to files added afterwards.")
            return 0
        # Refuse to extend the boundary to anything added since. Otherwise the
        # escape hatch from the gate would be running --init again.
        already = set(existing.get("pre_gate_surface") or [])
        declared = {e.get("path") for e in existing.get("entries") or []
                    if isinstance(e, dict)}
        new = sorted(rel for rel in present
                     if rel not in already and rel not in declared)
        if new:
            print("refusing to extend the pre-gate boundary:", file=sys.stderr)
            for rel in new:
                print(f"  {rel}", file=sys.stderr)
            print("add each to 'entries' in "
                  f"{LEDGER.relative_to(ROOT)} with a disposition instead.",
                  file=sys.stderr)
            return 1
        existing["pre_gate_surface"] = sorted(already & set(present))
        LEDGER.write_text(
            json.dumps(existing, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"pruned {LEDGER.relative_to(ROOT)} "
              f"({len(existing['pre_gate_surface'])} pre-gate scripts)")
        return 0

    ledger = load()
    if ledger is None:
        print(f"ledger missing: {LEDGER.relative_to(ROOT)}; run --init",
              file=sys.stderr)
        return 1
    failures = check(ledger, present)
    for line in failures:
        print(f"FAIL {line}")
    print(f"[research artifact ledger failures: {len(failures)}]")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
