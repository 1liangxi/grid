"""Shared machinery for the repository's registries.

There are three registries -- documents, scripts, conclusions -- and they had
grown three copies of the same code. The duplication was not theoretical: the
"definitions must be compared by value, not by key" bug was written **twice** and
fixed **twice**, in two files, on two different days.

This module holds only what is genuinely shared:

  * listing tracked files (the git invocation, the NUL split, the decoding);
  * reading and writing a registry JSON in one canonical shape;
  * comparing a registry's recorded definitions against the tool's, by value;
  * the ``--init`` / ``--check`` command-line scaffolding and the failure report.

It deliberately does **not** try to own each registry's rules. Documents, scripts
and conclusions differ in what they record and what they must prove, and forcing
them through one abstraction would trade visible duplication for invisible
coupling.

One thing it does not offer: a "grandfather the current tree" helper that can be
re-run. Twice now the tempting shortcut has been to regenerate the baseline
instead of declaring the new file, which would make the gate decorative. Each
tool implements that refusal itself, with its own message, so the reasoning is
visible where it applies.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Registry:
    """Where a registry lives and what its vocabulary is called."""

    root: pathlib.Path
    relative_path: str
    purpose: str
    tool: str
    definitions_key: str
    definitions: dict[str, str]

    @property
    def path(self) -> pathlib.Path:
        return self.root / self.relative_path

    @property
    def display_path(self) -> str:
        return self.relative_path


def tracked_files(root: pathlib.Path) -> list[str]:
    """Every tracked path, in git's order, decoded as UTF-8."""

    raw = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True
    ).stdout
    return [p for p in raw.decode("utf-8", "replace").split("\0") if p]


def tracked_entries(root: pathlib.Path) -> list[str]:
    """Index entries, which include gitlinks.

    Distinct from `tracked_files` so a count stays meaningful if a gitlink is
    ever added back; equal to it while none is expected.
    """

    raw = subprocess.run(
        ["git", "ls-files", "-s"], cwd=root, capture_output=True
    ).stdout
    return [ln for ln in raw.decode("utf-8", "replace").splitlines() if ln.strip()]


def load(registry: Registry) -> dict | None:
    path = registry.path
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save(registry: Registry, document: dict) -> None:
    registry.path.write_text(
        json.dumps(document, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def definition_failures(registry: Registry, document: dict) -> list[str]:
    """The recorded vocabulary must match the tool's, by value.

    Comparing key sets alone let an edited definition drift in two registries
    here before it was fixed, and a reworded definition changes what every entry
    means.
    """

    recorded = document.get(registry.definitions_key) or {}
    expected = registry.definitions
    if recorded == expected:
        return []
    differing = sorted(
        key for key in set(recorded) | set(expected)
        if recorded.get(key) != expected.get(key)
    )
    return [
        f"the registry's {registry.definitions_key} definitions differ from the "
        f"tool's ({', '.join(differing) or 'key sets differ'}); run --init after "
        f"reviewing the change"
    ]


def report(failures: list[str], summary: str) -> int:
    for line in failures:
        print(f"FAIL {line}")
    print(f"[{summary}; failures: {len(failures)}]")
    return 1 if failures else 0


def require_existing(registry: Registry) -> dict | None:
    document = load(registry)
    if document is None:
        print(f"registry missing: {registry.display_path}; run --init",
              file=sys.stderr)
    return document


def new_since_baseline(
    present: list[str], baseline: list[str], cited: set[str]
) -> list[str]:
    """In-scope paths that the baseline does not cover and no entry cites."""

    baseline_set = set(baseline)
    return sorted(p for p in present if p not in baseline_set and p not in cited)


def prune_baseline(baseline: list[str], present: list[str]) -> list[str]:
    """Drop baseline paths that are no longer tracked."""

    present_set = set(present)
    return sorted(p for p in baseline if p in present_set)
