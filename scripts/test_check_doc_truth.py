"""Regression checks for scripts/check_doc_truth.py (the drift detector).

The detector must actually detect: it is easy to write a check that passes
because it looks for nothing. Each case below injects a specific, real defect
into a temporary copy of the repository view and asserts that the corresponding
check reports it.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_doc_truth", ROOT / "scripts" / "check_doc_truth.py")
assert SPEC and SPEC.loader
check_doc_truth = importlib.util.module_from_spec(SPEC)
sys.modules["check_doc_truth"] = check_doc_truth
SPEC.loader.exec_module(check_doc_truth)


class DetectorFiresTest(unittest.TestCase):
    """Every check must produce failures for a deliberately broken view."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        # Save and restore every function a case may replace; a leaked patch
        # would silently make later tests (including the live-repository test)
        # assert against a fake tree.
        self._saved = {
            name: getattr(check_doc_truth, name)
            for name in ("ROOT", "tracked_files", "tracked_markdown",
                         "tracked_entries")
        }
        check_doc_truth.ROOT = self.root

    def _with_tracked(self, paths: list[str]) -> None:
        """Point both tracked-path accessors at a fake tree."""
        check_doc_truth.tracked_files = lambda: list(paths)
        check_doc_truth.tracked_entries = lambda: list(paths)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_broken_relative_link_is_reported(self) -> None:
        self._write("docs/a.md", "see [missing](gone.md)\n")
        check_doc_truth.tracked_markdown = lambda: ["docs/a.md"]
        failures = check_doc_truth.check_markdown_links()
        self.assertTrue(any("gone.md" in f for f in failures), failures)

    def test_site_absolute_link_is_not_reported(self) -> None:
        self._write("docs/a.md", "see [upstream](/documentation/x.md)\n")
        check_doc_truth.tracked_markdown = lambda: ["docs/a.md"]
        self.assertEqual(check_doc_truth.check_markdown_links(), [])

    def test_resolvable_link_is_not_reported(self) -> None:
        self._write("docs/a.md", "see [b](b.md)\n")
        self._write("docs/b.md", "# b\n")
        check_doc_truth.tracked_markdown = lambda: ["docs/a.md", "docs/b.md"]
        self.assertEqual(check_doc_truth.check_markdown_links(), [])

    def test_missing_governed_path_is_reported(self) -> None:
        check_doc_truth.tracked_files = lambda: []
        failures = check_doc_truth.check_governed_paths()
        self.assertEqual(len(failures), len(check_doc_truth.GOVERNED_PATHS))

    def test_missing_dynamic_runtime_module_is_reported(self) -> None:
        failures = check_doc_truth.check_dynamic_requirements()
        self.assertEqual(len(failures),
                         len(check_doc_truth.DYNAMIC_REQUIREMENTS))
        self.assertTrue(all("runtime" in f for f in failures), failures)

    def test_missing_canonical_manifest_is_reported(self) -> None:
        failures = check_doc_truth.check_canonical_manifest_bindings()
        self.assertEqual(len(failures), 1)
        self.assertIn("canonical manifest missing", failures[0])

    def test_manifest_binding_a_missing_script_is_reported(self) -> None:
        self._write(check_doc_truth.CANONICAL_MANIFEST, json_text :=
                    '{"feature_artifacts": [{"path": "scripts/absent.py"}]}')
        self.assertIn("absent.py", json_text)
        failures = check_doc_truth.check_canonical_manifest_bindings()
        self.assertTrue(any("scripts/absent.py" in f for f in failures), failures)

    def test_missing_inventory_document_is_reported(self) -> None:
        failures = check_doc_truth.check_inventory_counts()
        self.assertEqual(len(failures), 1)
        self.assertIn("inventory document missing", failures[0])
        self.assertTrue(check_doc_truth.check_inventory_coverage())

    def test_inventory_count_mismatch_is_reported(self) -> None:
        # Correct values for the rows the fake tree can satisfy; 999 for every
        # other row, which must all be reported.
        correct = {
            "Tracked entries": 2,
            "Tracked regular files": 2,
            "Tracked Python files": 1,
            "Tracked Markdown files": 1,
        }
        rows = "\n".join(
            f"| {label} | {correct.get(label, 999)} |"
            for label in check_doc_truth.INVENTORY_LABELS
        )
        self._write(check_doc_truth.INVENTORY_DOC,
                    "## 1. Tracked surface\n\n" + rows + "\n")
        self._with_tracked(["a.py", "b.md"])
        failures = check_doc_truth.check_inventory_counts()
        self.assertTrue(failures, "wrong counts must be reported")
        self.assertTrue(all("says 999" in f for f in failures), failures)
        reported = {label for label in check_doc_truth.INVENTORY_LABELS
                    if any(f"'{label}'" in f for f in failures)}
        self.assertEqual(reported,
                         set(check_doc_truth.INVENTORY_LABELS) - set(correct))
        self.assertEqual(check_doc_truth.check_inventory_coverage(), [])

    def test_inventory_missing_a_required_row_is_reported(self) -> None:
        self._write(check_doc_truth.INVENTORY_DOC,
                    "## 1. Tracked surface\n\n| Tracked Python files | 1 |\n")
        self._with_tracked(["a.py"])
        self.assertEqual(check_doc_truth.check_inventory_counts(), [])
        coverage = check_doc_truth.check_inventory_coverage()
        self.assertTrue(coverage, "missing required rows must be reported")
        self.assertFalse(any("Tracked Python files" in f for f in coverage),
                         coverage)

    def test_inventory_historical_table_is_not_mistaken_for_measurements(self) -> None:
        """Rows outside section 1 quote historical counts and must be ignored."""
        self._write(check_doc_truth.INVENTORY_DOC,
                    "| Tracked Python files | 407 |\n\n"
                    "## 1. Tracked surface\n\n"
                    "| Tracked Python files | 1 |\n")
        self._with_tracked(["only.py"])
        failures = check_doc_truth.check_inventory_counts()
        self.assertFalse([f for f in failures if "'Tracked Python files'" in f],
                         failures)

    def test_the_byte_row_ignores_checkout_line_endings(self) -> None:
        """A CRLF checkout must not fail a total that is right for the content.

        The independent audit's fresh clone failed this check by 76,506 bytes
        across 531 files whose only difference was CRLF vs LF, while the mixed
        long-term workspace passed on the same commit.
        """
        bodies = {"a.py": "x = 1\n", "docs/b.md": "# b\n\ntext\n"}
        raw_total = 0
        for rel, body in bodies.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            raw = body.replace("\n", "\r\n").encode("utf-8")
            path.write_bytes(raw)
            raw_total += len(raw)
        lf_total = sum(len(body.encode("utf-8")) for body in bodies.values())
        self.assertGreater(raw_total, lf_total, "the fixture must differ on disk")
        self._with_tracked(sorted(bodies))

        def failures_for(total: int) -> list[str]:
            self._write(check_doc_truth.INVENTORY_DOC,
                        "## 1. Tracked surface\n\n"
                        f"| {check_doc_truth.BYTE_ROW} | {total:,} |\n")
            return check_doc_truth.check_inventory_counts()

        self.assertEqual(failures_for(lf_total), [],
                         "the LF-normalised total must be accepted")
        reported = failures_for(raw_total)
        self.assertTrue(any(check_doc_truth.BYTE_ROW in f for f in reported),
                        reported)

    def test_archive_separation_detects_duplicate_surface(self) -> None:
        files = ["scripts/backtest_x.py", "scripts/archive/research/backtest_x.py"]
        check_doc_truth.tracked_files = lambda: files
        failures = check_doc_truth.check_archive_separation()
        self.assertEqual(len(failures), 1)
        self.assertIn("scripts/backtest_x.py", failures[0])

    def test_an_unresolved_conflict_is_reported(self) -> None:
        """The measured rows are not comparable while a path appears per stage."""
        saved = check_doc_truth._unmerged_paths
        check_doc_truth._unmerged_paths = lambda: ["docs/x.md", "docs/y.md"]
        try:
            failures = check_doc_truth.check_unmerged_index()
        finally:
            check_doc_truth._unmerged_paths = saved
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("docs/x.md", failures[0])
        self.assertIn("docs/y.md", failures[0])

    def test_a_clean_index_passes(self) -> None:
        saved = check_doc_truth._unmerged_paths
        check_doc_truth._unmerged_paths = lambda: []
        try:
            self.assertEqual(check_doc_truth.check_unmerged_index(), [])
        finally:
            check_doc_truth._unmerged_paths = saved


class CanonicalCaveatTest(unittest.TestCase):
    """A document naming the frozen canonical artifact must carry the caveat.

    The artifact was found not to be reproducible on 2026-09-13; a reader who
    finds its numbers without the caveat would treat them as current.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {name: getattr(check_doc_truth, name)
                       for name in ("ROOT", "tracked_markdown")}
        check_doc_truth.ROOT = self.root

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _doc(self, rel: str, text: str, tracked: list[str]) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        check_doc_truth.tracked_markdown = lambda: tracked

    def test_naming_the_artifact_without_the_caveat_is_reported(self) -> None:
        self._doc("docs/spec.md",
                  "see artifacts/replay/canonical-2026-08-29/report.json\n",
                  ["docs/spec.md"])
        failures = check_doc_truth.check_canonical_baseline_caveat()
        self.assertEqual(len(failures), 1)
        self.assertIn("spec.md", failures[0])

    def test_naming_it_with_the_caveat_passes(self) -> None:
        self._doc("docs/spec.md",
                  "see CANONICAL_BASELINE_NOT_REPRODUCIBLE.md and "
                  "artifacts/replay/canonical-2026-08-29/report.json\n",
                  ["docs/spec.md"])
        self.assertEqual(check_doc_truth.check_canonical_baseline_caveat(), [])

    def test_a_document_not_naming_the_artifact_is_not_required(self) -> None:
        self._doc("docs/other.md", "mentions a baseline, but not the artifact\n",
                  ["docs/other.md"])
        self.assertEqual(check_doc_truth.check_canonical_baseline_caveat(), [])

    def test_exempt_documents_are_skipped(self) -> None:
        rel = "docs/CANONICAL_BASELINE_NOT_REPRODUCIBLE.md"
        self._doc(rel, "artifacts/replay/canonical-2026-08-29\n", [rel])
        self.assertEqual(check_doc_truth.check_canonical_baseline_caveat(), [])


class SupersededBannerTest(unittest.TestCase):
    """A superseded document must warn the reader on its own page.

    The registry knows which documents are superseded, but a reader opens the
    document, not the registry. Four superseded documents sat on the live
    surface with no on-page warning until this check was added.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {name: getattr(check_doc_truth, name) for name in ("ROOT",)}
        check_doc_truth.ROOT = self.root
        (self.root / "docs").mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _registry(self, entries: list[dict]) -> None:
        (self.root / "docs" / "document_status.json").write_text(
            json.dumps({"entries": entries}), encoding="utf-8")

    def _doc(self, rel: str, text: str) -> None:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def test_superseded_without_banner_is_reported(self) -> None:
        self._registry([{"path": "docs/old.md",
                         "status": "SUPERSEDED_GUIDANCE",
                         "replacement": "docs/new.md"}])
        self._doc("docs/old.md", "# Old Strategy\n\nUse this for everything.\n")
        failures = check_doc_truth.check_superseded_documents_are_flagged()
        self.assertEqual(len(failures), 1)
        self.assertIn("do not say so", failures[0])

    def test_superseded_with_banner_passes(self) -> None:
        self._registry([{"path": "docs/old.md",
                         "status": "SUPERSEDED_GUIDANCE",
                         "replacement": "docs/new.md"}])
        self._doc("docs/old.md",
                  "# Old Strategy\n\n> Superseded. Do not use.\n\nbody\n")
        self.assertEqual(
            check_doc_truth.check_superseded_documents_are_flagged(), [])

    def test_a_banner_far_down_the_page_does_not_count(self) -> None:
        """The warning has to be where a reader actually looks."""
        self._registry([{"path": "docs/old.md",
                         "status": "SUPERSEDED_GUIDANCE",
                         "replacement": "docs/new.md"}])
        body = "\n".join(f"line {i}" for i in range(40))
        self._doc("docs/old.md", f"# Old\n\n{body}\n\nSuperseded.\n")
        failures = check_doc_truth.check_superseded_documents_are_flagged()
        self.assertEqual(len(failures), 1)

    def test_non_superseded_documents_are_not_required_to_banner(self) -> None:
        self._registry([{"path": "docs/live.md",
                         "status": "CURRENT_AUTHORITY"}])
        self._doc("docs/live.md", "# Live\n\ncurrent rules\n")
        self.assertEqual(
            check_doc_truth.check_superseded_documents_are_flagged(), [])

    def test_missing_registry_is_reported(self) -> None:
        failures = check_doc_truth.check_superseded_documents_are_flagged()
        self.assertEqual(len(failures), 1)
        self.assertIn("missing", failures[0])


class RegistryCoverageTest(unittest.TestCase):
    """The truth map's quoted coverage figure must match the tool.

    The map's old hand-written status table drifted without anything noticing,
    which is why the surviving figure is checked in both directions.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {"ROOT": check_doc_truth.ROOT,
                       "TRUTH_MAP": check_doc_truth.TRUTH_MAP}
        check_doc_truth.ROOT = self.root
        check_doc_truth.TRUTH_MAP = "docs/TRUTH.md"

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _doc(self, text: str) -> None:
        path = self.root / "docs" / "TRUTH.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _real_summary(self) -> str:
        """Coverage of the real repository, which is what the check compares.

        The tool resolves its own tree from its file location, so redirecting
        ROOT at the detector does not move it.
        """
        return check_doc_truth._document_status_module().coverage_summary()

    def test_wrong_figure_is_reported(self) -> None:
        self._doc("# Truth\n\n999 registered documents: 1 assigned "
                  "individually, 998 derived from a path rule\n")
        failures = check_doc_truth.check_registry_coverage()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("does not quote the registry coverage figure",
                      failures[0])

    def test_correct_figure_passes(self) -> None:
        self._doc(f"# Truth\n\n{self._real_summary()}\n")
        self.assertEqual(check_doc_truth.check_registry_coverage(), [])

    def test_missing_quote_is_reported(self) -> None:
        self._doc("# Truth\n\nThe registry exists.\n")
        failures = check_doc_truth.check_registry_coverage()
        self.assertEqual(len(failures), 1, failures)

    def test_missing_truth_map_is_reported(self) -> None:
        failures = check_doc_truth.check_registry_coverage()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("truth map missing", failures[0])

    def test_crlf_truth_map_is_compared_correctly(self) -> None:
        """A CRLF checkout must not make the quote stop matching."""
        path = self.root / "docs" / "TRUTH.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            f"# Truth\r\n\r\n{self._real_summary()}\r\n".encode("utf-8"))
        self.assertEqual(check_doc_truth.check_registry_coverage(), [])


class RegistryDisagreementTest(unittest.TestCase):
    """The map must not contradict the registry about a dormant component."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "docs").mkdir(parents=True, exist_ok=True)
        self._saved = {"ROOT": check_doc_truth.ROOT,
                       "TRUTH_MAP": check_doc_truth.TRUTH_MAP}
        check_doc_truth.ROOT = self.root
        check_doc_truth.TRUTH_MAP = "docs/TRUTH.md"

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _registry(self, status: str) -> None:
        (self.root / "docs" / "document_status.json").write_text(
            json.dumps({"entries": [{"path": "pkg/README.md",
                                     "status": status}]}),
            encoding="utf-8")

    def _doc(self, status: str) -> None:
        (self.root / "docs" / "TRUTH.md").write_text(
            f"| Document | Status | Evidence |\n"
            f"| --- | --- | --- |\n"
            f"| `pkg/README.md` | `{status}` | gloss |\n",
            encoding="utf-8")

    def test_map_calling_a_dormant_component_authority_is_reported(self) -> None:
        """This is the real defect: the map invited running a dormant bot."""
        self._registry("DORMANT")
        self._doc("AUTHORITY")
        failures = check_doc_truth.check_registry_disagreements()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("while the registry says DORMANT", failures[0])

    def test_map_calling_a_dormant_component_verified_is_reported(self) -> None:
        self._registry("DORMANT")
        self._doc("VERIFIED")
        self.assertEqual(
            len(check_doc_truth.check_registry_disagreements()), 1)

    def test_agreeing_on_dormant_passes(self) -> None:
        self._registry("DORMANT")
        self._doc("DORMANT")
        self.assertEqual(check_doc_truth.check_registry_disagreements(), [])

    def test_a_document_absent_from_the_map_is_not_reported(self) -> None:
        """The map is curated, not complete; absence is not a disagreement."""
        self._registry("DORMANT")
        self._doc("HISTORICAL")
        (self.root / "docs" / "TRUTH.md").write_text(
            "| Document | Status | Evidence |\n| --- | --- | --- |\n",
            encoding="utf-8")
        self.assertEqual(check_doc_truth.check_registry_disagreements(), [])

    def test_a_non_dormant_registry_status_permits_map_authority(self) -> None:
        """The taxonomies differ on purpose, so only DORMANT is checked."""
        self._registry("CURRENT_SUPPORT")
        self._doc("AUTHORITY")
        self.assertEqual(check_doc_truth.check_registry_disagreements(), [])

    def test_missing_registry_is_reported(self) -> None:
        self._doc("DORMANT")
        failures = check_doc_truth.check_registry_disagreements()
        self.assertEqual(len(failures), 1, failures)

    def test_missing_truth_map_is_reported(self) -> None:
        self._registry("DORMANT")
        failures = check_doc_truth.check_registry_disagreements()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("truth map missing", failures[0])


class ProseCountTest(unittest.TestCase):
    """A count copied into prose must still match the tree.

    Five documents repeated "12 origin/phase3/* branches" when there were 14.
    These tests pin both halves of the fix: a wrong figure fails, and a claim
    whose pattern no longer matches anything also fails, because silence must not
    read as agreement.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {
            name: getattr(check_doc_truth, name)
            for name in ("ROOT", "PROSE_COUNT_CLAIMS", "tracked_files",
                         "tracked_markdown")
        }
        check_doc_truth.ROOT = self.root

    def tearDown(self) -> None:
        # tracked_files/tracked_markdown are patched per test; leaving them
        # patched made every later test in this module read a fake tree.
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _tracked(self, paths: list[str]) -> None:
        check_doc_truth.tracked_files = lambda: paths
        check_doc_truth.tracked_markdown = lambda: [p for p in paths
                                                    if p.endswith(".md")]

    def _doc(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_a_wrong_prose_count_is_reported(self) -> None:
        self._tracked(["docs/a.md", "vendored/x.js", "vendored/y.js"])
        check_doc_truth.PROSE_COUNT_CLAIMS = ((
            r"`vendored/`\s*\((\d+) files\)", "vendored files",
            lambda f: len([p for p in f if p.startswith("vendored/")])),)
        self._doc("docs/a.md", "| `vendored/` (7 files) | note |\n")
        failures = check_doc_truth.check_doc_prose_counts()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("says 7", failures[0])
        self.assertIn("has 2", failures[0])

    def test_a_correct_prose_count_passes(self) -> None:
        self._tracked(["docs/a.md", "vendored/x.js", "vendored/y.js"])
        check_doc_truth.PROSE_COUNT_CLAIMS = ((
            r"`vendored/`\s*\((\d+) files\)", "vendored files",
            lambda f: len([p for p in f if p.startswith("vendored/")])),)
        self._doc("docs/a.md", "| `vendored/` (2 files) | note |\n")
        self.assertEqual(check_doc_truth.check_doc_prose_counts(), [])

    def test_a_claim_matching_nothing_is_reported(self) -> None:
        """The failure mode this repository keeps hitting: a silent no-match."""
        self._tracked(["docs/a.md", "vendored/x.js"])
        check_doc_truth.PROSE_COUNT_CLAIMS = ((
            r"`vendored/`\s*\((\d+) files\)", "vendored files",
            lambda f: len([p for p in f if p.startswith("vendored/")])),)
        self._doc("docs/a.md", "the wording changed and no number is stated\n")
        failures = check_doc_truth.check_doc_prose_counts()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("verifies nothing", failures[0])

    def test_the_notice_phrasing_is_checked(self) -> None:
        """NOTICE is not Markdown, so it has to be scanned explicitly."""
        self._tracked(["NOTICE", "vendored/x.js", "vendored/y.js"])
        check_doc_truth.PROSE_COUNT_CLAIMS = ((
            r"all\s+\*\*(\d+) of (\d+)\*\*\s+files\s+match",
            "vendored files",
            lambda f: len([p for p in f if p.startswith("vendored/")])),)
        self._doc("NOTICE", "all **2 of 2** files match that commit\n")
        self.assertEqual(check_doc_truth.check_doc_prose_counts(), [])

    def test_a_crlf_document_is_counted_correctly(self) -> None:
        self._tracked(["docs/a.md", "vendored/x.js"])
        check_doc_truth.PROSE_COUNT_CLAIMS = ((
            r"`vendored/`\s*\((\d+) files\)", "vendored files",
            lambda f: len([p for p in f if p.startswith("vendored/")])),)
        path = self.root / "docs" / "a.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"| `vendored/` (1 files) | note |\r\n")
        self.assertEqual(check_doc_truth.check_doc_prose_counts(), [])


class LiveSurfaceImportTest(unittest.TestCase):
    """A crossing from the live path into research code must be declared.

    The real repository has ten such crossings and they are load-bearing:
    `live_trading/signals.py` imports `FEATURES` from `scripts/backtest_calm_ml.py`
    at module import time. The check turns "porous and invisible" into "porous and
    enumerated", so touching one of those files tells you what it is.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "live_trading").mkdir()
        (self.root / "scripts").mkdir()
        self._saved = {
            name: getattr(check_doc_truth, name)
            for name in ("ROOT", "tracked_files", "LIVE_SURFACE_IMPORTS")
        }
        check_doc_truth.ROOT = self.root

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _tree(self, files: dict[str, str], tracked: list[str]) -> None:
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        check_doc_truth.tracked_files = lambda: tracked

    def test_an_undeclared_crossing_is_reported(self) -> None:
        self._tree(
            {"live_trading/engine.py": "from backtest_secret import X\n",
             "scripts/backtest_secret.py": "X = 1\n"},
            ["live_trading/engine.py", "scripts/backtest_secret.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {}
        failures = check_doc_truth.check_live_surface_imports()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("backtest_secret", failures[0])
        self.assertIn("load-bearing", failures[0])

    def test_a_declared_crossing_passes(self) -> None:
        self._tree(
            {"live_trading/engine.py": "from backtest_secret import X\n",
             "scripts/backtest_secret.py": "X = 1\n"},
            ["live_trading/engine.py", "scripts/backtest_secret.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {
            "live_trading/engine.py": frozenset({"backtest_secret"})}
        self.assertEqual(check_doc_truth.check_live_surface_imports(), [])

    def test_a_declaration_that_no_longer_exists_is_reported(self) -> None:
        """Otherwise the allowlist stops describing the code."""
        self._tree({"live_trading/engine.py": "import os\n"},
                   ["live_trading/engine.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {
            "live_trading/engine.py": frozenset({"backtest_gone"})}
        failures = check_doc_truth.check_live_surface_imports()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("is gone", failures[0])

    def test_tools_imports_are_seen(self) -> None:
        self._tree(
            {"live_trading/wf.py": "from tools.experiment_runner import run\n",
             "tools/experiment_runner.py": "def run(): ...\n"},
            ["live_trading/wf.py", "tools/experiment_runner.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {}
        failures = check_doc_truth.check_live_surface_imports()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("tools.experiment_runner", failures[0])

    def test_tests_may_import_freely(self) -> None:
        """A test is not the live path, so its imports are not a boundary."""
        self._tree(
            {"live_trading/tests/test_x.py": "from backtest_secret import X\n",
             "scripts/backtest_secret.py": "X = 1\n"},
            ["live_trading/tests/test_x.py", "scripts/backtest_secret.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {}
        self.assertEqual(check_doc_truth.check_live_surface_imports(), [])

    def test_an_unparseable_live_file_is_reported_not_skipped(self) -> None:
        """A file that cannot be parsed must not read as 'imports nothing'."""
        self._tree({"live_trading/broken.py": "def (:\n"},
                   ["live_trading/broken.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {}
        failures = check_doc_truth.check_live_surface_imports()
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("could not be parsed", failures[0])

    def test_a_third_party_import_is_not_a_crossing(self) -> None:
        self._tree({"live_trading/engine.py": "import numpy\nimport pandas as pd\n"},
                   ["live_trading/engine.py"])
        check_doc_truth.LIVE_SURFACE_IMPORTS = {}
        self.assertEqual(check_doc_truth.check_live_surface_imports(), [])

    def test_the_live_surface_check_is_registered(self) -> None:
        names = [name for name, _ in check_doc_truth.CHECKS]
        self.assertIn("live_surface_imports", names)


class LiveRepositoryTest(unittest.TestCase):
    """The detector must be green on the real repository."""

    def test_every_check_passes_on_the_current_tree(self) -> None:
        results = check_doc_truth.run()
        failures = [(name, f) for name, fs in results for f in fs]
        self.assertEqual(failures, [], f"drift detected: {failures}")

    def test_the_registry_coverage_check_is_registered(self) -> None:
        """A check that is not in CHECKS never runs in CI."""
        names = [name for name, _ in check_doc_truth.CHECKS]
        self.assertIn("registry_coverage", names)

    def test_the_registry_disagreement_check_is_registered(self) -> None:
        names = [name for name, _ in check_doc_truth.CHECKS]
        self.assertIn("registry_disagreements", names)

    def test_the_prose_count_check_is_registered(self) -> None:
        names = [name for name, _ in check_doc_truth.CHECKS]
        self.assertIn("doc_prose_counts", names)


class LineEndingTest(unittest.TestCase):
    """CRLF is the real on-disk case and once silently disabled the counts."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {
            name: getattr(check_doc_truth, name)
            for name in ("ROOT", "tracked_files", "tracked_entries")
        }
        check_doc_truth.ROOT = self.root

    def _with_tracked(self, paths: list[str]) -> None:
        check_doc_truth.tracked_files = lambda: list(paths)
        check_doc_truth.tracked_entries = lambda: list(paths)

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(check_doc_truth, name, value)
        self._tmp.cleanup()

    def _write_crlf(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))

    def test_crlf_document_is_measured_correctly(self) -> None:
        self._write_crlf(
            check_doc_truth.INVENTORY_DOC,
            "## 1. Tracked surface\n\n"
            "| Tracked Python files | 1 |\n"
            "| Tracked Markdown files | 2 |\n")
        self._with_tracked(["a.py", "b.md", "c.md"])
        self.assertEqual(check_doc_truth.check_inventory_counts(), [])

    def test_crlf_document_reports_a_wrong_count(self) -> None:
        self._write_crlf(
            check_doc_truth.INVENTORY_DOC,
            "## 1. Tracked surface\n\n| Tracked Python files | 9 |\n")
        self._with_tracked(["a.py"])
        failures = check_doc_truth.check_inventory_counts()
        self.assertTrue(any("says 9" in f for f in failures), failures)


if __name__ == "__main__":
    unittest.main()
