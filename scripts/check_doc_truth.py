"""Documentation and code drift checks that CI can run.

This repository's governance documents are numerous and were edited across many
sessions, so "which document is still true?" has repeatedly required a manual
audit. These checks make the mechanical part of that question automatic:

  1. every relative Markdown link in a tracked ``.md`` file resolves;
  2. every path named as a governance authority exists and is tracked;
  3. every path bound by the canonical replay manifest still exists;
  4. every module dynamically imported by the live path still exists;
  5. the archive surfaces stay out of the current script/doc surface;
  6. every superseded document says so on its own first screen;
  7. every document quoting the frozen canonical artifact links to the finding
     that the artifact cannot be reproduced;
  8. every measured row in the state inventory matches the tree;
  9. the inventory actually contains every row this guard checks;
 10. the registry-coverage figure quoted by the truth map matches the registry;
 11. the truth map does not contradict the registry about a dormant component;
 12. counts stated in prose still match the tree, and a claim whose pattern
     matches nothing is reported instead of passing silently.

Check 9 exists because a row can silently vanish from the inventory while the
count check reports success -- nothing to compare is not the same as agreement.

The checks are deliberately narrow and read-only. They do not judge strategy
correctness, and they are not a substitute for the research protocol. What they
prove is that a documented number still matches its source; they cannot prove a
prose claim is right.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_byte_measure():
    """The inventory byte row's measurement, from the script that writes the row.

    Loaded rather than reimplemented so the writer and the checker cannot measure
    the same row two different ways. Both copies that existed until 2026-09-17
    added up each file's size on disk, so both agreed on a total that changed with
    the checkout's line endings: `check_doc_truth` then failed on a fresh clone
    and passed here, on identical content. The measurement and its rationale live
    in `scripts/update_inventory.py:content_bytes`.
    """
    path = pathlib.Path(__file__).resolve().parent / "update_inventory.py"
    spec = importlib.util.spec_from_file_location(
        "update_inventory_byte_measure", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"{path} could not be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.content_bytes


# Tracked content bytes, LF-normalised: checkout-independent by construction.
content_bytes = _load_byte_measure()

LINK_RE = re.compile(r"(!?\[[^\]]*\]\()([^)\s]+)(\))")
CANONICAL_MANIFEST = "artifacts/replay/canonical-2026-08-29/manifest.json"

# Governance documents whose presence the repository depends on. Kept here
# rather than in scripts/repo_guard.py so that a doc reorganisation fails a
# fast, explicit test instead of a large integrity gate.
GOVERNED_PATHS = (
    "AGENTS.md",
    "docs/README.md",
    "docs/AGENT_HANDOFF.md",
    "docs/DECISIONS.md",
    "docs/CURRENT_AUTHORITY.md",
    "docs/AI_OPERATING_CONTRACT.md",
    "docs/CURRENT_STRATEGY_SPEC.md",
    "docs/PHASE2D_BASELINE.md",
    "docs/LOCAL_ARTIFACT_STORAGE.md",
    "docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md",
    "docs/RESEARCH_SELECTION_GOVERNANCE.md",
    "docs/RESEARCH_HANDOFF_20260906.md",
    "docs/RESEARCH_EVIDENCE_STATUS_20260902.md",
    "docs/DOCUMENTATION_TRUTH_MAP.md",
    "docs/CURRENT_STATE_INVENTORY.md",
    "docs/document_status.json",
    "docs/research_artifact_ledger.json",
    "docs/research_findings_ledger.json",
    "docs/BASELINE_MEASUREMENT_20260912.md",
    "docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md",
    "docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md",
    "docs/REPLAY_DATA_PROVENANCE_20260912.md",
    "docs/PROVENANCE_INVESTIGATIONS_20260912.md",
    "docs/CLEANUP_PASS_20260912.md",
    "docs/DELETION_CANDIDATES_20260912.md",
    "scripts/README.md",
    "live_trading/README.md",
    "weekend_grid_bot/README.md",
)

# Modules the live strategy path loads by name at runtime, or that sit on the
# current script surface as siblings rather than in an importable package.
# These are invisible to a naive reference scan, so a careless "unused script"
# cleanup can delete them without any static warning. Three separate analysis
# bugs in this repository's own tooling once produced exactly that false result
# (relative imports, comma-separated `from pkg import a, b, c`, and CRLF
# anchors), which is why the list is explicit and tested rather than derived.
DYNAMIC_REQUIREMENTS = (
    # imported at module import time by live_trading/signals.py
    "scripts/backtest_calm_ml.py",
    "scripts/backtest_calm_ml_funding.py",
    "scripts/backtest_final_compare.py",
    "scripts/backtest_range_features.py",
    # imported at module import time by live_trading/sol_model.py
    "scripts/backtest_eth_dvol_features_auc.py",
    "scripts/backtest_identifiability_auc.py",
    "scripts/backtest_taker_features_auc.py",
    "scripts/backtest_taker_sol_nested.py",
    # imported at module import time by live_trading/simulate_local.py
    "scripts/backtest_single_pool_force_trend_exact.py",
    "scripts/backtest_three_coin_portfolio.py",
    # sibling modules imported after a sys.path injection by current-surface
    # scripts, including the manifest-bound sequential script backtest_calm_ml.py
    "scripts/grid_engine_variants.py",
    "scripts/grid_reactive.py",
)

# Research-surface modules the live path imports, by importer. An *allowlist*, so
# a new edge is a failure rather than a discovery.
#
# Why this exists: `live_trading/signals.py` and `live_trading/sol_model.py` import
# these at module import time, unconditionally, after injecting `scripts/` onto
# `sys.path`. So `live_trading.signals` cannot even be imported without them, and
# they hold what the engine trades on -- `FEATURES`, `FUND_FEATURES`,
# `load_cached`, `range_semantic_features`. The files are named `backtest_*`, which
# is exactly how the 2026-09-12/13 cleanup nearly deleted two other modules for
# looking dead.
#
# The boundary is therefore real but porous, and porous in the direction that
# matters: a research edit can change live behaviour. This does not close the
# boundary -- that would mean moving load-bearing code that a frozen manifest
# binds by path. It makes every crossing explicit and refuses a new one, so the
# next person to touch a `backtest_*` file is told what it is.
LIVE_SURFACE_IMPORTS: dict[str, frozenset[str]] = {
    "live_trading/signals.py": frozenset({
        "backtest_calm_ml",
        "backtest_calm_ml_funding",
        "backtest_final_compare",
        "backtest_range_features",
    }),
    "live_trading/sol_model.py": frozenset({
        "backtest_calm_ml",
        "backtest_calm_ml_funding",
        "backtest_eth_dvol_features_auc",
        "backtest_final_compare",
        "backtest_identifiability_auc",
        "backtest_taker_features_auc",
        "backtest_taker_sol_nested",
    }),
    "live_trading/simulate_local.py": frozenset({
        "backtest_single_pool_force_trend_exact",
        "backtest_three_coin_portfolio",
    }),
    # Experiment scaffolding that happens to live inside the engine package. It
    # is not the trading path, but it is in this tree, so its edges are declared
    # here too rather than left to be discovered.
    "live_trading/prospective_shadow.py": frozenset({"tools.replay_provenance"}),
    "live_trading/walkforward_eval.py": frozenset({
        "tools.experiment_provenance",
        "tools.experiment_runner",
        "tools.replay_provenance",
    }),
}

ARCHIVE_SURFACES = (
    "scripts/archive/",
    "docs/archive/",
)


def git(*args: str) -> str:
    res = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed")
    return res.stdout.decode("utf-8", "replace")


def tracked_files() -> list[str]:
    return [p for p in git("ls-files", "-z").split("\0") if p]


def tracked_entries() -> list[str]:
    """Index entries, which include gitlinks. Equal to tracked_files() while no
    gitlink is expected, but kept distinct so the row stays meaningful if one is
    ever added back."""
    return [ln for ln in git("ls-files", "-s").splitlines() if ln.strip()]


def tracked_markdown() -> list[str]:
    return [p for p in tracked_files() if p.endswith(".md")]


def check_markdown_links() -> list[str]:
    """Report relative links that do not resolve.

    Vendored upstream reference material (`docs/sodex/`) keeps the original
    publisher's site-absolute links (starting with "/"), which are external to
    this repository and are therefore skipped rather than reported.
    """
    failures: list[str] = []
    for rel in tracked_markdown():
        path = ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for _, target, _ in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "#", "mailto:", "/")):
                continue
            clean = target.split("#", 1)[0]
            if not clean:
                continue
            if not (path.parent / clean).exists():
                failures.append(f"broken relative link: {rel} -> {target}")
    return failures


def check_governed_paths() -> list[str]:
    tracked = set(tracked_files())
    failures = []
    for rel in GOVERNED_PATHS:
        if rel not in tracked:
            failures.append(f"governed path missing or untracked: {rel}")
        elif not (ROOT / rel).is_file():
            failures.append(f"governed path absent from worktree: {rel}")
    return failures


def check_dynamic_requirements() -> list[str]:
    failures = []
    for rel in DYNAMIC_REQUIREMENTS:
        if not (ROOT / rel).is_file():
            failures.append(
                f"runtime-loaded module missing: {rel} "
                "(live_trading/sol_model.py or signals.py imports it by name)"
            )
    return failures


def check_canonical_manifest_bindings() -> list[str]:
    manifest_path = ROOT / CANONICAL_MANIFEST
    if not manifest_path.is_file():
        return [f"canonical manifest missing: {CANONICAL_MANIFEST}"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    failures = []
    for section in ("feature_artifacts", "model_artifacts"):
        for entry in manifest.get(section, []):
            if not isinstance(entry, dict):
                continue
            rel = entry.get("path")
            if not isinstance(rel, str):
                continue
            if rel.startswith("scripts/") and not (ROOT / rel).is_file():
                failures.append(
                    f"canonical manifest binds a missing file: {rel} "
                    f"(section {section})"
                )
    return failures


def _research_surface_names() -> set[str]:
    """Module strings that resolve to hand-written research code.

    Depth-1 `scripts/*.py` are importable by bare stem after the `sys.path`
    injection the live path performs, so the stem is the name an import sees.
    `tools/*.py` is imported dotted.
    """

    names: set[str] = set()
    for rel in tracked_files():
        if not rel.endswith(".py") or rel.count("/") != 1:
            continue
        stem = pathlib.PurePosixPath(rel).stem
        if rel.startswith("scripts/"):
            names.add(stem)
        elif rel.startswith("tools/"):
            names.add(f"tools.{stem}")
    return names


def _imported_module_names(path: pathlib.Path) -> set[str] | None:
    """Module strings a file imports, or None when it cannot be parsed.

    `None` is reported rather than skipped: a file that fails to parse would
    otherwise have its imports silently treated as absent, which is the failure
    mode this whole module keeps running into.
    """

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if not node.level and node.module:
                names.add(node.module)
    return names


def check_live_surface_imports() -> list[str]:
    """Crossings from the live path into the research surface must be declared.

    This is an allowlist in both directions: a new import fails, and a declared
    import that no longer exists also fails, so the list cannot quietly stop
    describing the code.
    """

    surface = _research_surface_names()
    actual: dict[str, set[str]] = {}
    failures: list[str] = []

    for rel in tracked_files():
        if not (rel.startswith("live_trading/") and rel.endswith(".py")):
            continue
        if "/tests/" in rel:
            # Tests may import freely; they are not the live path.
            continue
        names = _imported_module_names(ROOT / rel)
        if names is None:
            failures.append(
                f"{rel} could not be parsed, so its imports are unverified")
            continue
        edges = {name for name in names if name in surface}
        if edges:
            actual[rel] = edges

    for rel in sorted(set(actual) | set(LIVE_SURFACE_IMPORTS)):
        found = actual.get(rel, set())
        declared = set(LIVE_SURFACE_IMPORTS.get(rel, ()))
        for name in sorted(found - declared):
            failures.append(
                f"{rel} imports research-surface module {name!r}, which is not "
                f"declared in LIVE_SURFACE_IMPORTS. The live engine now depends on "
                f"research code, so treat that file as load-bearing (it usually "
                f"already is) and declare the edge, or break the import"
            )
        for name in sorted(declared - found):
            failures.append(
                f"LIVE_SURFACE_IMPORTS declares {rel} -> {name!r}, but that import "
                f"is gone; remove the declaration so the list describes the code"
            )
    return failures


def check_archive_separation() -> list[str]:
    """Archived material must not reappear on the current script surface."""
    failures = []
    current_scripts = [
        p for p in tracked_files()
        if p.startswith("scripts/") and p.endswith(".py")
        and p.count("/") == 1
    ]
    archived_names = {
        pathlib.PurePosixPath(p).name for p in tracked_files()
        if p.startswith("scripts/archive/")
    }
    for rel in current_scripts:
        if pathlib.PurePosixPath(rel).name in archived_names:
            failures.append(f"path exists on both current and archive surface: {rel}")
    return failures


def check_superseded_documents_are_flagged() -> list[str]:
    """A superseded document must say so on its own page.

    The registry knows which documents are superseded, but a reader opens the
    document, not the registry. Four superseded documents sat on the live
    surface with nothing on the page to warn a reader before this check existed,
    which is precisely the "which document is true?" failure this repository
    keeps hitting.
    """
    registry_path = ROOT / "docs" / "document_status.json"
    if not registry_path.is_file():
        return ["docs/document_status.json is missing"]
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    failures: list[str] = []
    for entry in registry.get("entries", []):
        if entry.get("status") != "SUPERSEDED_GUIDANCE":
            continue
        rel = entry["path"]
        path = ROOT / rel
        if not path.is_file():
            continue
        head = "\n".join(
            path.read_text(encoding="utf-8", errors="replace").splitlines()[:30]
        ).lower()
        if "superseded" not in head:
            failures.append(
                f"{rel} is SUPERSEDED_GUIDANCE but its first 30 lines do not "
                f"say so; add a visible banner"
            )
    return failures


# The frozen canonical replay artifact. A document that names this path is
# presenting its numbers, so it must also carry the caveat that the artifact
# cannot be reproduced (found 2026-09-13).
CANONICAL_BASELINE_MARKER = "artifacts/replay/canonical-2026-08-29"
NOT_REPRODUCIBLE_DOC = "CANONICAL_BASELINE_NOT_REPRODUCIBLE"
# Documents this check does not apply to, with the reason.
CANONICAL_CAVEAT_EXEMPT = {
    # The finding itself, and the audit trail that establishes it.
    "docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md": "is the finding",
    "docs/CANONICAL_DIVERGENCE_ATTRIBUTION_20260912.md": "is part of the evidence",
    "docs/SESSION_ACTIONS_AND_FINDINGS_20260912.md": "is part of the evidence",
    # Archived or vendored material: its status is already carried by its
    # location, and the live documents that cite it carry the caveat.
    "docs/archive/research/POST_PHASE2D_AUDIT_20260829.md": "historical archive",
    "scripts/archive/research/README.md": "historical archive",
}


def check_canonical_baseline_caveat() -> list[str]:
    """A document quoting the frozen canonical artifact must link to the caveat.

    The list is derived from which documents actually name the artifact path,
    not hand-maintained: an earlier hand-written list wrongly included
    `CANONICAL_EXPERIMENT_PROTOCOL.md`, where "baseline" means the unflagged side
    of a paired experiment and no frozen numbers are quoted at all.
    """
    failures: list[str] = []
    for rel in tracked_markdown():
        if rel in CANONICAL_CAVEAT_EXEMPT:
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if CANONICAL_BASELINE_MARKER not in text:
            continue
        if NOT_REPRODUCIBLE_DOC not in text:
            failures.append(
                f"{rel} names {CANONICAL_BASELINE_MARKER} but does not link to "
                f"{NOT_REPRODUCIBLE_DOC}.md; a reader would take the numbers as "
                f"current"
            )
    return failures


INVENTORY_DOC = "docs/CURRENT_STATE_INVENTORY.md"

# The one inventory row whose value is a byte total rather than a count.
BYTE_ROW = "Tracked regular-file bytes"

# Label used in the inventory table -> how the value is measured.
INVENTORY_LABELS = {
    # Was "Tracked entries (including 3 gitlinks)" until the gitlinks were
    # removed on 2026-09-13. This row went missing from this dict for a while
    # during the cleanup work, which left it silently unverified; the
    # inventory_coverage check exists to catch exactly that.
    "Tracked entries": lambda f: len(tracked_entries()),
    "Tracked regular files": lambda f: len(f),    "Tracked Python files": lambda f: len([p for p in f if p.endswith(".py")]),
    "Tracked Markdown files": lambda f: len([p for p in f if p.endswith(".md")]),
    "`docs/` root Markdown": lambda f: len([
        p for p in f if p.startswith("docs/") and p.count("/") == 1
        and p.endswith(".md")]),
    "`docs/` all Markdown": lambda f: len([
        p for p in f if p.startswith("docs/") and p.endswith(".md")]),
    "`scripts/` root Python": lambda f: len([
        p for p in f if p.startswith("scripts/") and p.count("/") == 1
        and p.endswith(".py")]),
    "`scripts/archive/**`": lambda f: len([
        p for p in f if p.startswith("scripts/archive/")]),
    "`docs/archive/**`": lambda f: len([
        p for p in f if p.startswith("docs/archive/")]),
    "`artifacts/replay/**`": lambda f: len([
        p for p in f if p.startswith("artifacts/replay/")]),
    "`output/**` (tracked)": lambda f: len([
        p for p in f if p.startswith("output/")]),
    "`live_trading/**`": lambda f: len([
        p for p in f if p.startswith("live_trading/")]),
    "`weekend_grid_bot/**`": lambda f: len([
        p for p in f if p.startswith("weekend_grid_bot/")]),
    "`analysis/**`": lambda f: len([p for p in f if p.startswith("analysis/")]),
    "`tools/**`": lambda f: len([p for p in f if p.startswith("tools/")]),
    "`repo_grid_fleet/**`": lambda f: len([
        p for p in f if p.startswith("repo_grid_fleet/")]),
}

# Rows are matched against a line-ending-normalised copy of the document. A
# CRLF checkout otherwise makes "\r" part of the line content, and a row
# pattern that assumes clean LF silently stops matching every row - which is
# exactly how the count check first "passed" while comparing nothing.
ROW_RE = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([\d,]+)\s*\|\s*$", re.M)


def _inventory_surface_section() -> str | None:
    """Return section 1 of the inventory document, normalised to LF.

    Only that section is parsed. Earlier sections quote *historical* counts on
    purpose, so a whole-file scan would produce false failures (it did, before
    this was narrowed).
    """
    path = ROOT / INVENTORY_DOC
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    marker = "## 1. Tracked surface"
    start = text.find(marker)
    if start == -1:
        return None
    section = text[start:]
    end = section.find("\n## ", 1)
    return section if end == -1 else section[:end]


def check_inventory_counts() -> list[str]:
    """Every measurement row present in the inventory must match the tree."""
    section = _inventory_surface_section()
    if section is None:
        return [f"inventory document missing or malformed: {INVENTORY_DOC}"]
    files = tracked_files()
    failures = []
    for label, value in ROW_RE.findall(section):
        if label == BYTE_ROW:
            # Measured, not derived from the label set: the byte total is the
            # same kind of claim as the counts and was previously unchecked.
            #
            # Measured through the writer's own normalising helper, so the number
            # is a property of the tracked content and not of this checkout's line
            # endings.
            #
            # The inventory document itself is excluded, because rewriting the
            # row changes the file's own size -- a self-reference that made this
            # row report a 6-byte mismatch the moment it started being checked.
            actual = sum(
                content_bytes(ROOT / p) for p in files
                if (ROOT / p).is_file() and p != INVENTORY_DOC
            )
            if int(value.replace(",", "")) != actual:
                failures.append(
                    f"{INVENTORY_DOC}: '{label}' says {value} but the tree has "
                    f"{actual:,} (excluding the inventory document itself); "
                    f"run python scripts/update_inventory.py"
                )
            continue
        measure = INVENTORY_LABELS.get(label)
        if measure is None:
            continue
        actual = measure(files)
        if int(value.replace(",", "")) != actual:
            failures.append(
                f"{INVENTORY_DOC}: '{label}' says {value} but the tree has "
                f"{actual:,}; run python scripts/update_inventory.py"
            )
    return failures


def check_inventory_coverage() -> list[str]:
    """The inventory must actually contain every row this guard checks."""
    section = _inventory_surface_section()
    if section is None:
        return [f"inventory document missing or malformed: {INVENTORY_DOC}"]
    present = {label for label, _ in ROW_RE.findall(section)}
    return [
        f"{INVENTORY_DOC}: required row '{label}' is missing"
        for label in INVENTORY_LABELS if label not in present
    ]


TRUTH_MAP = "docs/DOCUMENTATION_TRUTH_MAP.md"

# A truth-map table row: | `path` | `STATUS` | evidence |
TRUTH_MAP_ROW_RE = re.compile(
    r"^\|\s*`([^`]+)`\s*\|\s*`([A-Z_]+)`", re.M)

# Registry statuses that state nothing is running this, and the truth-map
# statuses that would contradict them. `DORMANT` is unambiguous -- nothing
# schedules or launches the thing -- so a map row calling the same document
# authority is an error, not a taxonomy difference.
CONTRADICTS_DORMANT = {"AUTHORITY", "VERIFIED"}


def check_registry_disagreements() -> list[str]:
    """The truth map must not contradict the registry about the same document.

    The two documents use different vocabularies on purpose: the registry answers
    "may this make current claims?", the map answers "how far was this verified?".
    But `weekend_grid_bot/README.md` was simultaneously `DORMANT` in the registry
    and `AUTHORITY -- separate bot with its own configuration` in the map, which
    reads as an invitation to run a bot nothing launches. That is a
    contradiction, not a nuance.

    Only the unambiguous case is checked. A general mapping between the two
    taxonomies would produce false failures on combinations that are meant to be
    allowed.
    """
    registry_path = ROOT / "docs" / "document_status.json"
    map_path = ROOT / TRUTH_MAP
    if not registry_path.is_file():
        return ["docs/document_status.json is missing"]
    if not map_path.is_file():
        return [f"truth map missing: {TRUTH_MAP}"]

    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    dormant = {e["path"] for e in registry.get("entries", [])
               if e.get("status") == "DORMANT"}
    mapped = dict(TRUTH_MAP_ROW_RE.findall(
        map_path.read_text(encoding="utf-8").replace("\r\n", "\n")))

    return [
        f"{TRUTH_MAP} calls {rel} {mapped[rel]} while the registry says DORMANT; "
        f"one of the two is wrong"
        for rel in sorted(dormant & set(mapped))
        if mapped[rel] in CONTRADICTS_DORMANT
    ]


# Counts stated in prose that CI can verify. Each entry is
# (regex, label, measurement over the tracked path list); every integer group in
# a match must equal the measurement.
#
# The point is that these figures were being copied between documents and
# drifting: five documents said "12 `origin/phase3/*` branches" when there were
# 14, and the wrong number survived because nothing re-derived it. A prose count
# with no check is a rumour.
#
# Deliberately NOT listed here, with reasons:
#   * `output/tmp-scripts/` (43 files) is gitignored local scratch, so a fresh
#     clone has none of it and CI would fail on a correct figure;
#   * branch counts, because remote refs change on any fetch, so a failure would
#     report someone else's push rather than a defect in this repository. See
#     `docs/DECISIONS.md` E4, which records the measuring commands instead.
PROSE_COUNT_CLAIMS: tuple[tuple[str, str, object], ...] = (
    (r"`repo_grid_fleet/`\s*\((\d+) files\)",
     "repo_grid_fleet/** files",
     lambda f: len([p for p in f if p.startswith("repo_grid_fleet/")])),
    (r"all\s+\*\*(\d+) of (\d+)\*\*\s+files\s+match",
     "repo_grid_fleet/** files",
     lambda f: len([p for p in f if p.startswith("repo_grid_fleet/")])),
    (r"`docs/sodex/\*\*`\s*\((\d+) files\)",
     "docs/sodex/** files",
     lambda f: len([p for p in f if p.startswith("docs/sodex/")])),
    (r"Approximately\s+(\d+)\s+historical research documents",
     "docs/archive/research/** files",
     lambda f: len([p for p in f if p.startswith("docs/archive/research/")])),
    (r"(\d+)\s+research and\s*\n?\s*diagnostic scripts",
     "scripts/archive/research/** scripts excluding its README",
     lambda f: len([p for p in f
                    if p.startswith("scripts/archive/research/")
                    and not p.endswith("README.md")])),
)


def check_doc_prose_counts() -> list[str]:
    """Countable claims made in prose must still match the tree.

    A pattern that stops matching is the failure this file keeps hitting -- CRLF
    anchors, empty pathspecs, comma-separated imports -- so a claim whose regex
    finds nothing is reported rather than skipped. Silence must not read as
    agreement.
    """
    files = tracked_files()
    failures: list[str] = []
    matched: set[str] = set()

    for rel in [*tracked_markdown(), "NOTICE"]:
        path = ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        text = text.replace("\r\n", "\n")
        for regex, label, measure in PROSE_COUNT_CLAIMS:
            for match in re.finditer(regex, text, re.M):
                matched.add(label)
                actual = measure(files)
                line = text[:match.start()].count("\n") + 1
                for stated in match.groups():
                    if int(stated) != actual:
                        failures.append(
                            f"{rel}:{line} says {stated} {label}, but the tree "
                            f"has {actual}; measure it before editing the figure")

    for _, label, _ in PROSE_COUNT_CLAIMS:
        if label not in matched:
            failures.append(
                f"no document states a {label} count any more, so that claim "
                f"pattern verifies nothing; fix the pattern or drop the claim")
    return failures


# Where the registry tool lives. Resolved from this file's own location rather
# than from ROOT, because tests redirect ROOT to a temporary tree while the tool
# they exercise is the real one.
DOC_STATUS_TOOL = (pathlib.Path(__file__).resolve().parents[1]
                   / "tools" / "build_document_status.py")


def _document_status_module():
    """Load tools/build_document_status.py, which is a script, not a package."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_document_status", DOC_STATUS_TOOL)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_registry_coverage() -> list[str]:
    """The truth map must quote the registry's real judged-vs-derived split.

    The map used to carry a hand-written status table. It drifted silently --
    claiming 119 registered entries with no `DORMANT` row while the registry held
    121 -- because nothing checked it. The one figure the map now quotes is
    checked here, and `scripts/update_inventory.py` refreshes it.
    """
    module = _document_status_module()
    if module is None:
        return ["tools/build_document_status.py could not be loaded"]
    expected = module.coverage_summary()
    path = ROOT / TRUTH_MAP
    if not path.is_file():
        return [f"truth map missing: {TRUTH_MAP}"]
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if expected not in text:
        return [
            f"{TRUTH_MAP} does not quote the registry coverage figure "
            f"{expected!r}; run python scripts/update_inventory.py"
        ]
    return []


def _unmerged_paths() -> list[str]:
    """Paths with unresolved merge stages in the index."""
    result = subprocess.run(["git", "ls-files", "-u"], cwd=ROOT,
                            capture_output=True)
    return sorted({
        line.split("\t", 1)[-1].strip()
        for line in result.stdout.decode("utf-8", "replace").splitlines()
        if line.strip()
    })


def check_unmerged_index() -> list[str]:
    """An unresolved conflict makes the measured rows wrong in one direction.

    `git ls-files` lists a path once per index stage, so while a conflict is
    edited-but-not-added every count and the byte total sees the conflicted paths
    two or three times. On 2026-09-17 that produced 945 entries and 11,576,247
    bytes for a 939-entry tree, and the writer and this checker agreed on the wrong
    numbers because both read the same index. Nothing here can be trusted in that
    state, so it is reported before anything else.
    """
    paths = _unmerged_paths()
    if not paths:
        return []
    return [
        "index has unresolved merge stages for: " + ", ".join(paths)
        + "; resolve, `git add` the results, and re-run (measured rows are not "
          "comparable while a path appears once per stage)"
    ]


CHECKS = (
    ("unmerged_index", check_unmerged_index),
    ("markdown_links", check_markdown_links),
    ("governed_paths", check_governed_paths),
    ("dynamic_runtime_modules", check_dynamic_requirements),
    ("canonical_manifest_bindings", check_canonical_manifest_bindings),
    ("live_surface_imports", check_live_surface_imports),
    ("archive_separation", check_archive_separation),
    ("superseded_banners", check_superseded_documents_are_flagged),
    ("canonical_baseline_caveat", check_canonical_baseline_caveat),
    ("inventory_counts", check_inventory_counts),
    ("inventory_coverage", check_inventory_coverage),
    ("registry_coverage", check_registry_coverage),
    ("registry_disagreements", check_registry_disagreements),
    ("doc_prose_counts", check_doc_prose_counts),
)


def run() -> list[tuple[str, list[str]]]:
    return [(name, fn()) for name, fn in CHECKS]


def main() -> int:
    total = 0
    for name, failures in run():
        status = "PASS" if not failures else "FAIL"
        print(f"{status} {name}: {len(failures)} issue(s)")
        for line in failures:
            print(f"     {line}")
        total += len(failures)
    print(f"\n[doc drift failures: {total}]")
    return 0 if total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
