"""Regenerate the measured tables in docs/CURRENT_STATE_INVENTORY.md.

The inventory document is parsed by scripts/check_doc_truth.py, so a hand-edited
count that drifts from the tree fails the test suite. This script rewrites the
measured rows in place from live `git ls-files` output.

It also refreshes the one registry-coverage figure quoted by
docs/DOCUMENTATION_TRUTH_MAP.md, so both machine-checked numbers in the docs are
repaired by the same command.

Usage:
    python scripts/update_inventory.py          # rewrite the document
    python scripts/update_inventory.py --check  # report only, non-zero on drift
"""

from __future__ import annotations

import importlib.util
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
INVENTORY = ROOT / "docs" / "CURRENT_STATE_INVENTORY.md"
TRUTH_MAP = ROOT / "docs" / "DOCUMENTATION_TRUTH_MAP.md"
SURFACE_MARKER = "| Tracked entries |"

# The registry-coverage figure is quoted verbatim in the truth map's prose, so
# it is matched as a whole line rather than as a table row.
COVERAGE_LINE_RE = re.compile(
    r"^\d+ registered documents: \d+ assigned individually, "
    r"\d+ derived from a path rule$", re.M)

# Document row label -> measurement over the tracked path list.
# The row was "Tracked entries (including 3 gitlinks)" until 2026-09-13, when
# the three unrelated-reference gitlinks were removed and the qualifier became
# false. `check_doc_truth.py` keeps the same label.
MEASURES: dict[str, object] = {
    "Tracked entries": lambda f, e: len(e),
    "Tracked regular files": lambda f, e: len(f),
    "Tracked Python files": lambda f, e: len([p for p in f if p.endswith(".py")]),
    "Tracked Markdown files": lambda f, e: len([p for p in f if p.endswith(".md")]),
    "`docs/` root Markdown": lambda f, e: len([
        p for p in f if p.startswith("docs/") and p.count("/") == 1
        and p.endswith(".md")]),
    "`docs/` all Markdown": lambda f, e: len([
        p for p in f if p.startswith("docs/") and p.endswith(".md")]),
    "`scripts/` root Python": lambda f, e: len([
        p for p in f if p.startswith("scripts/") and p.count("/") == 1
        and p.endswith(".py")]),
    "`scripts/archive/**`": lambda f, e: len([
        p for p in f if p.startswith("scripts/archive/")]),
    "`docs/archive/**`": lambda f, e: len([
        p for p in f if p.startswith("docs/archive/")]),
    "`artifacts/replay/**`": lambda f, e: len([
        p for p in f if p.startswith("artifacts/replay/")]),
    "`output/**` (tracked)": lambda f, e: len([
        p for p in f if p.startswith("output/")]),
    "`live_trading/**`": lambda f, e: len([
        p for p in f if p.startswith("live_trading/")]),
    "`weekend_grid_bot/**`": lambda f, e: len([
        p for p in f if p.startswith("weekend_grid_bot/")]),
    "`analysis/**`": lambda f, e: len([p for p in f if p.startswith("analysis/")]),
    "`tools/**`": lambda f, e: len([p for p in f if p.startswith("tools/")]),
    "`repo_grid_fleet/**`": lambda f, e: len([
        p for p in f if p.startswith("repo_grid_fleet/")]),
}

# The byte row is measured rather than derived from the path list, and it is
# measured through `content_bytes` below instead of the worktree's file sizes.
BYTE_ROW = "Tracked regular-file bytes"


def content_bytes(path: pathlib.Path) -> int:
    """Tracked content size in bytes, with CRLF normalised to LF.

    A byte total summed from the files' sizes on disk is a property of the
    *checkout*, not of the repository: this repo carries no `.gitattributes` and
    inherits `core.autocrlf=true`, so the same committed blob materialises as CRLF
    here and as LF in a checkout made without conversion. The row is a claim about
    tracked content, so an independent audit's fresh checkout measured 10,194,953
    bytes against a documented 10,118,447 -- a 76,506-byte difference that was
    purely 531 files' line endings, with no content difference at all. That failed
    `check_doc_truth.py` on the clone and passed here, which made the check
    unportable rather than the tree wrong.

    Counting LF-normalised content removes the checkout from the measurement:
    every CRLF loses exactly one byte, so `len(raw) - raw.count(b"\r\n")` is the
    size git itself stores for a text file, and the same number comes out of a
    CRLF checkout, an LF checkout, and a fresh clone.
    """
    raw = path.read_bytes()
    return len(raw) - raw.count(b"\r\n")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True
                          ).stdout.decode("utf-8", "replace")


def unmerged_paths() -> list[str]:
    """Paths left with unresolved merge stages in the index.

    `git ls-files` lists a path once per index stage, so a conflict that has been
    edited in the working tree but not `git add`ed makes every count and the byte
    total measure the conflict itself. On 2026-09-17 that turned three conflicted
    documents into nine entries and an 11,576,247-byte total, and the wrong numbers
    were written into the inventory -- while `check_doc_truth.py` agreed with them,
    because it read the same broken index. A measurement cannot detect this; it has
    to refuse the input.
    """
    return sorted({
        line.split("\t", 1)[-1].strip()
        for line in git("ls-files", "-u").splitlines()
        if line.strip()
    })


def measure() -> dict[str, int]:
    files = [p for p in git("ls-files", "-z").split("\0") if p]
    entries = [ln for ln in git("ls-files", "-s").splitlines() if ln.strip()]
    return {label: fn(files, entries) for label, fn in MEASURES.items()}


def _detect_newline(path: pathlib.Path) -> str:
    """Return the line ending the file already uses.

    The worktree is mixed: git's autocrlf converts on checkout, so untouched
    files are CRLF, while a file written directly by Python or an editing tool
    stays LF. Rewriting a file with the other convention turns a one-line change
    into a whole-file diff, so preserve whatever is there.
    """
    raw = path.read_bytes()
    crlf = raw.count(b"\r\n")
    return "\r\n" if crlf and crlf * 2 >= raw.count(b"\n") else "\n"


def _write_preserving_newlines(path: pathlib.Path, text: str) -> None:
    """Write LF-normalised `text` back using the file's own convention."""
    newline = _detect_newline(path)
    if newline != "\n":
        text = text.replace("\n", newline)
    # newline="" disables translation, so the endings above are what lands.
    path.write_text(text, encoding="utf-8", newline="")


def coverage_summary() -> str:
    """The registry coverage line, from the module that computes it."""
    spec = importlib.util.spec_from_file_location(
        "build_document_status", ROOT / "tools" / "build_document_status.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("tools/build_document_status.py could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.coverage_summary()


def sync_truth_map_coverage(check_only: bool) -> tuple[list[str], int]:
    """Refresh the truth-map figure.

    Returns ``(drift, byte_delta)``, where ``byte_delta`` is how much the truth
    map's size changes when the figure is brought up to date. The inventory's
    byte total counts this file, so the caller must apply that delta: measuring
    the total before the write leaves the number it just wrote stale. That is
    the same self-reference that once made the byte row impossible to hold
    steady (see the note in ``main``).
    """
    if not TRUTH_MAP.is_file():
        return [f"missing: {TRUTH_MAP.relative_to(ROOT)}"], 0
    try:
        expected = coverage_summary()
    except RuntimeError as exc:
        return [str(exc)], 0

    text = TRUTH_MAP.read_text(encoding="utf-8").replace("\r\n", "\n")
    found = COVERAGE_LINE_RE.findall(text)
    if not found:
        return ["truth map does not quote the registry coverage figure"], 0
    if found == [expected]:
        return [], 0
    drift = [f"registry coverage: {found[0]!r} -> {expected!r}"]
    delta = len(expected.encode("utf-8")) - len(found[0].encode("utf-8"))
    if check_only:
        # Not written here, so report the total the repair will produce.
        return drift, delta
    updated = COVERAGE_LINE_RE.sub(expected, text, count=1)
    _write_preserving_newlines(TRUTH_MAP, updated)
    return drift, 0


def main() -> int:
    check_only = "--check" in sys.argv
    # Refuse an unresolved conflict before measuring anything: every count and the
    # byte total would include each conflicted path once per index stage (see
    # `unmerged_paths`).
    conflicted = unmerged_paths()
    if conflicted:
        print("unresolved merge conflict in the index; nothing measured or written:")
        for path in conflicted:
            print("   ", path)
        print("resolve them and `git add` the results, then run this script again")
        return 2
    # Normalise line endings for both matching and output. Otherwise a CRLF
    # checkout makes "\r" part of the line content and a row pattern silently
    # stops matching, and a rewrite can leave mixed endings in one file. Both
    # happened while this script was first written.
    text = INVENTORY.read_text(encoding="utf-8").replace("\r\n", "\n")
    values = measure()

    coverage_drift, byte_delta = sync_truth_map_coverage(check_only=check_only)

    # The truth map is repaired before the byte total is measured, because that
    # total counts the truth map. In check mode nothing is written, so the
    # predicted delta stands in for the repair.

    # Byte total is a measurement too; fill it from the worktree, normalised so
    # the number does not depend on the checkout's line endings (see
    # `content_bytes`). The inventory document itself is excluded: rewriting this
    # row changes the file's own size, so including it makes the number
    # impossible to hold steady. (Both of these self-references were live bugs;
    # see scripts/test_update_inventory.py.)
    files = [p for p in git("ls-files", "-z").split("\0") if p]
    total_bytes = sum(
        content_bytes(ROOT / p) for p in files
        if (ROOT / p).is_file()
        and p != INVENTORY.relative_to(ROOT).as_posix()
    ) + byte_delta

    updated = text
    drift: list[str] = []
    for label, value in values.items():
        pattern = re.compile(
            rf"^(\|\s*{re.escape(label)}\s*\|\s*)([\d,]+)(\s*\|\s*)$", re.M)
        match = pattern.search(updated)
        if not match:
            drift.append(f"row not found: {label}")
            continue
        current = int(match.group(2).replace(",", ""))
        if current != value:
            drift.append(f"{label}: {current:,} -> {value:,}")
        updated = pattern.sub(rf"\g<1>{value:,}\g<3>", updated, count=1)

    byte_pattern = re.compile(
        rf"^(\|\s*{re.escape(BYTE_ROW)}\s*\|\s*)([\d,]+)(\s*\|\s*)$", re.M)
    byte_match = byte_pattern.search(updated)
    if byte_match:
        if int(byte_match.group(2).replace(",", "")) != total_bytes:
            drift.append(
                f"{BYTE_ROW}: {byte_match.group(2)} -> {total_bytes:,}")
        updated = byte_pattern.sub(rf"\g<1>{total_bytes:,}\g<3>",
                                   updated, count=1)

    if check_only:
        if drift:
            print("inventory drift detected:")
            for line in drift:
                print("   ", line)
        if coverage_drift:
            print("truth map drift detected:")
            for line in coverage_drift:
                print("   ", line)
        if drift or coverage_drift:
            return 1
        print("inventory matches the tree")
        return 0

    if updated != text:
        _write_preserving_newlines(INVENTORY, updated)
        print(f"updated {INVENTORY.relative_to(ROOT)}")
        for line in drift:
            print("   ", line)
    else:
        print("no change needed")
        for line in drift:
            print("   ", line)

    if coverage_drift:
        print(f"updated {TRUTH_MAP.relative_to(ROOT)}")
    for line in coverage_drift:
        print("   ", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
