"""Regression tests for scripts/update_inventory.py.

Three bugs live in this script's history, all of them a number that did not mean
what the row said it meant.

1. The byte total once included the inventory document itself, so rewriting the
   row changed the file's own size and the number could never hold still.
2. The byte total is measured before the truth map is repaired, but the truth
   map is one of the counted files -- so a repair of a different-length figure
   left the byte row stale in the same run.
3. The byte total was summed from worktree file sizes, so it measured the
   checkout's line endings rather than the tracked content: a fresh clone
   measured 76,506 bytes more than the documented total across 531 files whose
   only difference was CRLF vs LF.

These tests pin the measurement order, the drift that gets reported, and the
invariance of the byte total to line endings.
"""

from __future__ import annotations

import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "update_inventory", ROOT / "scripts" / "update_inventory.py")
assert SPEC and SPEC.loader
ui = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ui)

CURRENT = "121 registered documents: 43 assigned individually, " \
          "78 derived from a path rule"
STALE = "9 registered documents: 1 assigned individually, " \
        "8 derived from a path rule"


class ContentBytesPortabilityTest(unittest.TestCase):
    """The byte row must not change with the checkout's line endings.

    The row is a claim about tracked content, and git materialises the same blob
    as CRLF or LF depending on `core.autocrlf`, so a worktree-size total is a
    property of the machine that ran the measurement.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _materialise(self, variant: str, newline: str) -> dict[str, int]:
        """Write the same three files with one convention; return their sizes."""
        bodies = {
            "a.py": "x = 1\ny = 2\n",
            "docs/b.md": "# b\n\nsome text\n",
            "docs/c.md": "no trailing newline",
        }
        sizes = {}
        for rel, body in bodies.items():
            path = self.root / variant / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.replace("\n", newline).encode("utf-8"))
            sizes[rel] = ui.content_bytes(path)
        return sizes

    def test_the_same_text_measures_the_same_as_lf_or_crlf(self) -> None:
        text = "# note\n\nline one\nline two\n"
        (self.root / "lf.md").write_bytes(text.encode("utf-8"))
        (self.root / "crlf.md").write_bytes(
            text.replace("\n", "\r\n").encode("utf-8"))
        lf, crlf = self.root / "lf.md", self.root / "crlf.md"
        self.assertNotEqual(lf.stat().st_size, crlf.stat().st_size,
                            "the fixture must actually differ on disk")
        self.assertEqual(ui.content_bytes(lf), len(text.encode("utf-8")))
        self.assertEqual(ui.content_bytes(lf), ui.content_bytes(crlf))

    def test_a_crlf_checkout_totals_the_same_as_an_lf_checkout(self) -> None:
        """Whole row, not one file: this is the sum the check compares."""
        totals = {
            variant: sum(self._materialise(variant, newline).values())
            for variant, newline in (("lf", "\n"), ("crlf", "\r\n"))
        }
        self.assertEqual(totals["crlf"], totals["lf"], totals)

    def test_mixed_line_endings_are_normalised_too(self) -> None:
        """The long-term workspace is mixed: edited files are LF, others CRLF."""
        path = self.root / "mixed.md"
        path.write_bytes(b"a\r\nb\nc\r\n")
        self.assertEqual(ui.content_bytes(path), len(b"a\nb\nc\n"))

    def test_multibyte_content_is_counted_in_bytes_not_characters(self) -> None:
        text = "中文\n"          # 7 bytes, 3 characters
        path = self.root / "cjk.md"
        path.write_bytes(text.encode("utf-8"))
        self.assertEqual(ui.content_bytes(path), len(text.encode("utf-8")))
        self.assertNotEqual(ui.content_bytes(path), len(text))

    def test_the_byte_row_is_not_measured_from_worktree_sizes(self) -> None:
        """Both sides of the check must go through the normalising helper.

        `update_inventory` writes the row and `check_doc_truth` verifies it; a
        raw-size measurement on either side reintroduces the portability failure
        on the machine whose line endings it happens to disagree with.
        """
        for rel in ("scripts/update_inventory.py", "scripts/check_doc_truth.py"):
            source = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn(".stat().st_size", source, rel)
            self.assertIn("content_bytes", source, rel)


class CoverageSyncTest(unittest.TestCase):
    """The truth-map figure must be reported, and its size delta accounted for."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "docs").mkdir(parents=True, exist_ok=True)
        self._saved = {
            name: getattr(ui, name)
            for name in ("ROOT", "TRUTH_MAP", "coverage_summary")
        }
        ui.ROOT = self.root
        ui.TRUTH_MAP = self.root / "docs" / "TRUTH_MAP.md"
        ui.coverage_summary = lambda: CURRENT

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(ui, name, value)
        self._tmp.cleanup()

    def _write(self, body: str, crlf: bool = False) -> None:
        text = f"# Truth map\n\n{body}\n"
        if crlf:
            text = text.replace("\n", "\r\n")
        ui.TRUTH_MAP.write_text(text, encoding="utf-8", newline="")

    def test_up_to_date_figure_reports_no_drift(self) -> None:
        self._write(CURRENT)
        self.assertEqual(ui.sync_truth_map_coverage(check_only=True), ([], 0))

    def test_stale_figure_is_reported_with_its_size_delta(self) -> None:
        self._write(STALE)
        drift, delta = ui.sync_truth_map_coverage(check_only=True)
        self.assertEqual(len(drift), 1, drift)
        self.assertIn("registry coverage", drift[0])
        # The repair lengthens the line, so the byte total must grow by exactly
        # that much or the row written in the same run is stale.
        self.assertEqual(delta, len(CURRENT) - len(STALE))
        self.assertGreater(delta, 0)

    def test_a_shorter_repair_reports_a_negative_delta(self) -> None:
        """The delta is a difference, not a growth assumption."""
        self._write(CURRENT)
        ui.coverage_summary = lambda: STALE
        _, delta = ui.sync_truth_map_coverage(check_only=True)
        self.assertEqual(delta, len(STALE) - len(CURRENT))
        self.assertLess(delta, 0)

    def test_check_mode_does_not_write(self) -> None:
        self._write(STALE)
        before = ui.TRUTH_MAP.read_bytes()
        ui.sync_truth_map_coverage(check_only=True)
        self.assertEqual(ui.TRUTH_MAP.read_bytes(), before)

    def test_write_mode_rewrites_the_line_and_clears_the_delta(self) -> None:
        self._write(STALE)
        drift, delta = ui.sync_truth_map_coverage(check_only=False)
        self.assertEqual(len(drift), 1, drift)
        # Nothing left to account for: the file on disk already has the new
        # length when the caller measures bytes.
        self.assertEqual(delta, 0)
        self.assertIn(CURRENT, ui.TRUTH_MAP.read_text(encoding="utf-8"))

    def test_write_mode_preserves_crlf(self) -> None:
        self._write(STALE, crlf=True)
        ui.sync_truth_map_coverage(check_only=False)
        raw = ui.TRUTH_MAP.read_bytes()
        crlf = raw.count(b"\r\n")
        self.assertGreater(crlf, 0)
        self.assertEqual(raw.count(b"\n") - crlf, 0, "mixed line endings")
        self.assertEqual(raw.count(b"\r") - crlf, 0, "lone CR")

    def test_a_missing_quote_is_reported(self) -> None:
        self._write("the registry exists")
        drift, delta = ui.sync_truth_map_coverage(check_only=True)
        self.assertEqual(len(drift), 1, drift)
        self.assertIn("does not quote", drift[0])
        self.assertEqual(delta, 0)

    def test_a_missing_file_is_reported(self) -> None:
        drift, _ = ui.sync_truth_map_coverage(check_only=True)
        self.assertEqual(len(drift), 1, drift)
        self.assertIn("missing", drift[0])

    def test_the_byte_row_is_compared_not_silently_rewritten(self) -> None:
        """update_inventory once substituted this row without ever checking it."""
        source = (ROOT / "scripts" / "update_inventory.py").read_text(
            encoding="utf-8")
        self.assertIn("BYTE_ROW", source)
        # The comparison that reports drift must exist, not just the rewrite.
        self.assertRegex(source, r"drift\.append\(\s*\n?\s*f?\"\{BYTE_ROW\}")

    def test_the_truth_map_is_repaired_before_bytes_are_measured(self) -> None:
        """Source order, because ``main`` is a side-effecting script entry point.

        The byte total counts the truth map, so measuring it before the repair is
        exactly what left the row written by that run stale. ``main`` performs git
        and file I/O with no seam to inject, so the order it must keep is pinned
        here rather than exercised.
        """
        source = (ROOT / "scripts" / "update_inventory.py").read_text(
            encoding="utf-8")
        body = source[source.index("def main()"):]
        sync_at = body.index("sync_truth_map_coverage(check_only=check_only)")
        measure_at = body.index("total_bytes = sum(")
        self.assertLess(sync_at, measure_at,
                        "the byte total is measured before the truth map repair")


class NewlineDetectionTest(unittest.TestCase):
    """Preserving the file's own convention keeps a one-line fix a one-line diff."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_detects_lf(self) -> None:
        path = self.root / "a.md"
        path.write_bytes(b"one\ntwo\n")
        self.assertEqual(ui._detect_newline(path), "\n")

    def test_detects_crlf(self) -> None:
        path = self.root / "b.md"
        path.write_bytes(b"one\r\ntwo\r\n")
        self.assertEqual(ui._detect_newline(path), "\r\n")

    def test_round_trips_each_convention(self) -> None:
        for name, newline in (("lf.md", "\n"), ("crlf.md", "\r\n")):
            path = self.root / name
            path.write_bytes(f"one{newline}two{newline}".encode("utf-8"))
            ui._write_preserving_newlines(path, "one\ntwo\nthree\n")
            raw = path.read_bytes()
            self.assertEqual(raw, f"one{newline}two{newline}three{newline}"
                             .encode("utf-8"), name)


class UnmergedIndexTest(unittest.TestCase):
    """A conflicted index must stop the measurement, not be measured.

    `git ls-files` lists a path once per stage, so an edited-but-not-added
    conflict inflates every count and the byte total while the writer and the
    checker agree with each other (3 documents counted as 9 entries and 11,576,247
    bytes on 2026-09-17).
    """

    def test_unmerged_paths_are_listed_once_each(self) -> None:
        staged = (
            "100644 aaaa 1\tdocs/x.md\n"
            "100644 bbbb 2\tdocs/x.md\n"
            "100644 cccc 3\tdocs/x.md\n"
            "100644 dddd 2\tlive_trading/y.py\n"
            "100644 eeee 3\tlive_trading/y.py\n"
        )
        saved = ui.git
        ui.git = lambda *args: staged if args == ("ls-files", "-u") else ""
        try:
            self.assertEqual(ui.unmerged_paths(),
                             ["docs/x.md", "live_trading/y.py"])
        finally:
            ui.git = saved

    def test_a_clean_index_reports_nothing(self) -> None:
        saved = ui.git
        ui.git = lambda *args: ""
        try:
            self.assertEqual(ui.unmerged_paths(), [])
        finally:
            ui.git = saved

    def test_main_refuses_to_measure_or_write_during_a_conflict(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        inventory = pathlib.Path(self._tmp.name) / "INVENTORY.md"
        inventory.write_text("| Tracked entries | 1 |\n", encoding="utf-8")
        saved_inventory, saved_unmerged = ui.INVENTORY, ui.unmerged_paths
        ui.INVENTORY = inventory
        ui.unmerged_paths = lambda: ["docs/x.md"]
        try:
            self.assertEqual(ui.main(), 2)
        finally:
            ui.INVENTORY, ui.unmerged_paths = saved_inventory, saved_unmerged
        self.assertEqual(inventory.read_text(encoding="utf-8"),
                         "| Tracked entries | 1 |\n",
                         "nothing may be rewritten while the index is conflicted")


if __name__ == "__main__":
    unittest.main()
