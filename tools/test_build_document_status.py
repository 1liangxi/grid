"""Regression tests for tools/build_document_status.py.

The registry's whole value is that it fails when a document is unclassified, so
these tests inject each failure mode and assert the checker reports it. A test
that only asserted "the real repository passes" would not prove the check does
anything.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_document_status", ROOT / "tools" / "build_document_status.py")
assert SPEC and SPEC.loader
bds = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bds)


class CheckerFiresTest(unittest.TestCase):
    """Each defect must be reported."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        self._saved = {
            name: getattr(bds, name)
            for name in ("ROOT", "REGISTRY", "tracked_files", "build")
        }
        bds.ROOT = self.root

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(bds, name, value)
        self._tmp.cleanup()

    def _registry(self, entries: list[dict]) -> dict:
        return {"schema_version": "1.0", "statuses": bds.STATUS_DEFINITIONS,
                "covered_by_location": {
                    prefix: {"status": rule["status"], "reason": rule["reason"],
                             "count": 0}
                    for prefix, rule in bds.LOCATION_COVERED.items()},
                "entries": entries}

    def _with_tracked(self, paths: list[str]) -> None:
        """Stub build() with the same shape the real one returns.

        The coverage check reads `covered_by_location`, so a stub that omitted it
        would fail for the wrong reason -- and would also stop noticing if the
        real build() ever dropped the key.
        """
        bds.build = lambda: {
            "entries": [{"path": p, "status": "CURRENT_SUPPORT"} for p in paths],
            "covered_by_location": {
                prefix: {"status": rule["status"], "reason": rule["reason"],
                         "count": 0}
                for prefix, rule in bds.LOCATION_COVERED.items()},
        }

    def test_missing_document_is_reported(self) -> None:
        self._with_tracked(["docs/a.md", "docs/b.md"])
        failures = bds.check(self._registry(
            [{"path": "docs/a.md", "status": "CURRENT_SUPPORT"}]))
        self.assertTrue(any("missing from the registry" in f and "b.md" in f
                            for f in failures), failures)

    def test_ghost_document_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        failures = bds.check(self._registry([
            {"path": "docs/a.md", "status": "CURRENT_SUPPORT"},
            {"path": "docs/gone.md", "status": "CURRENT_SUPPORT"}]))
        self.assertTrue(any("not tracked" in f for f in failures), failures)

    def test_unclassified_status_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        failures = bds.check(self._registry(
            [{"path": "docs/a.md", "status": "UNCLASSIFIED"}]))
        self.assertTrue(any("UNCLASSIFIED" in f for f in failures), failures)

    def test_unknown_status_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        failures = bds.check(self._registry(
            [{"path": "docs/a.md", "status": "TOTALLY_FINE"}]))
        self.assertTrue(any("unknown status" in f for f in failures), failures)

    def test_a_stale_status_definition_is_reported(self) -> None:
        """Editing the wording without regenerating must not pass silently."""
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        registry["statuses"] = dict(bds.STATUS_DEFINITIONS)
        registry["statuses"]["CURRENT_SUPPORT"] = "an older wording"
        failures = bds.check(registry)
        self.assertEqual(len(failures), 1, failures)
        # Names the changed key, so the reader knows what to re-review, and says
        # the definitions differ. Asserted on behaviour rather than on the exact
        # sentence: coupling these to one implementation's wording is what made
        # three registries' messages have to stay compatible with each other.
        self.assertIn("CURRENT_SUPPORT", failures[0])
        self.assertIn("differ", failures[0])

    def test_a_missing_status_definition_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        registry["statuses"] = {k: v for k, v in bds.STATUS_DEFINITIONS.items()
                                if k != "DORMANT"}
        failures = bds.check(registry)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("DORMANT", failures[0])
        self.assertIn("differ", failures[0])

    def test_a_status_definition_the_tool_lacks_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        registry["statuses"] = dict(bds.STATUS_DEFINITIONS)
        registry["statuses"]["INVENTED"] = "not a real status"
        failures = bds.check(registry)
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("INVENTED", failures[0])
        self.assertIn("differ", failures[0])

    def test_superseded_without_replacement_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        failures = bds.check(self._registry(
            [{"path": "docs/a.md", "status": "SUPERSEDED_GUIDANCE"}]))
        self.assertTrue(any("requires a 'replacement'" in f for f in failures),
                        failures)

    def test_replacement_that_does_not_exist_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        failures = bds.check(self._registry([
            {"path": "docs/a.md", "status": "SUPERSEDED_GUIDANCE",
             "replacement": "docs/nope.md"}]))
        self.assertTrue(any("does not exist" in f for f in failures), failures)

    def test_a_wrong_location_count_is_reported(self) -> None:
        """Narrowing the registry traded rows for a class claim, so the claim is
        checked: the recorded count must match the tree."""
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        registry["covered_by_location"]["docs/archive/"] = {
            "status": "HISTORICAL_EVIDENCE", "reason": "x", "count": 99}
        failures = bds.check(registry)
        self.assertTrue(
            any("docs/archive/ count says 99" in f for f in failures), failures)

    def test_a_missing_location_rule_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        del registry["covered_by_location"]["scripts/archive/"]
        failures = bds.check(registry)
        self.assertTrue(
            any("does not record what covers scripts/archive/" in f
                for f in failures), failures)

    def test_an_unknown_location_rule_is_reported(self) -> None:
        self._with_tracked(["docs/a.md"])
        registry = self._registry([{"path": "docs/a.md",
                                    "status": "CURRENT_SUPPORT"}])
        registry["covered_by_location"]["docs/nowhere/"] = {
            "status": "HISTORICAL_EVIDENCE", "reason": "x", "count": 0}
        failures = bds.check(registry)
        self.assertTrue(
            any("docs/nowhere/" in f and "does not define" in f
                for f in failures), failures)

    def test_well_formed_registry_passes(self) -> None:
        self._with_tracked(["docs/a.md", "docs/b.md"])
        failures = bds.check(self._registry([
            {"path": "docs/a.md", "status": "CURRENT_AUTHORITY"},
            {"path": "docs/b.md", "status": "SUPERSEDED_GUIDANCE",
             "replacement": "docs/a.md"}]))
        self.assertEqual(failures, [])


class ClassificationRulesTest(unittest.TestCase):
    """The rules must not silently hand out authority."""

    def test_unknown_path_is_unclassified_not_authority(self) -> None:
        status, _ = bds.classify("docs/SOMETHING_BRAND_NEW.md")
        self.assertEqual(status, "UNCLASSIFIED")

    def test_archive_is_historical(self) -> None:
        status, _ = bds.classify("docs/archive/research/ANY.md")
        self.assertEqual(status, "HISTORICAL_EVIDENCE")

    def test_vendored_snapshot_is_not_authority(self) -> None:
        status, _ = bds.classify("repo_grid_fleet/grid-fleet-main/docs/API.md")
        self.assertEqual(status, "UNVERIFIED_EXTERNAL_REFERENCE")

    def test_sodex_reference_is_external(self) -> None:
        status, _ = bds.classify("docs/sodex/docs_rest.md")
        self.assertEqual(status, "UNVERIFIED_EXTERNAL_REFERENCE")

    def test_every_named_authority_is_a_known_status(self) -> None:
        for rel, status in bds.NAMED_AUTHORITY.items():
            self.assertIn(status, bds.STATUS_DEFINITIONS, rel)

    def test_superseded_entries_have_replacements(self) -> None:
        for rel in bds.NAMED_SUPERSEDED:
            status, replacement = bds.classify(rel)
            self.assertEqual(status, "SUPERSEDED_GUIDANCE", rel)
            self.assertTrue(replacement, rel)

    def test_no_named_rule_is_shadowed_by_another(self) -> None:
        """A path in two named tables is a contradiction the check order hides.

        weekend_grid_bot/README.md was listed as CURRENT_AUTHORITY while also
        being NAMED_DORMANT; the dormant branch ran first, so the authority
        entry was dead code that read as a live decision. The tables must not
        disagree about a path.
        """
        tables = {
            "NAMED_AUTHORITY": set(bds.NAMED_AUTHORITY),
            "NAMED_DORMANT": set(bds.NAMED_DORMANT),
            "NAMED_SUPERSEDED": set(bds.NAMED_SUPERSEDED),
        }
        names = sorted(tables)
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                overlap = tables[first] & tables[second]
                self.assertEqual(overlap, set(),
                                 f"{first} and {second} both claim {overlap}")

    def test_named_entries_are_reported_as_individually_assigned(self) -> None:
        named = (set(bds.NAMED_AUTHORITY) | set(bds.NAMED_DORMANT)
                 | set(bds.NAMED_SUPERSEDED))
        for rel in sorted(named):
            _, _, origin = bds.classify_with_origin(rel)
            self.assertTrue(origin.startswith(bds.ORIGIN_NAMED + ":"),
                            f"{rel} reported as {origin}")

    def test_path_derived_statuses_are_labelled_as_rule_derived(self) -> None:
        for rel in ("docs/archive/research/ANY.md",
                    "docs/sodex/docs_rest.md",
                    "repo_grid_fleet/grid-fleet-main/docs/API.md",
                    "docs/STRATEGY_RESEARCH_20260101_x.md",
                    "docs/SOMETHING_20260816.md",
                    "somewhere/README.md"):
            _, _, origin = bds.classify_with_origin(rel)
            self.assertTrue(origin.startswith(bds.ORIGIN_RULE + ":"),
                            f"{rel} reported as {origin}")

    def test_coverage_accounts_for_every_entry(self) -> None:
        entries = bds.build()["entries"]
        self.assertGreater(len(entries), 0)
        self.assertEqual(sum(n for _, n in bds.coverage()), len(entries))


class LiveRepositoryTest(unittest.TestCase):
    """The real registry must be in sync and fully classified."""

    def test_registry_matches_the_tree(self) -> None:
        registry = bds.load()
        self.assertIsNotNone(registry, "docs/document_status.json is missing")
        failures = bds.check(registry)
        self.assertEqual(failures, [], f"registry drift: {failures}")

    def test_registry_records_every_status_definition(self) -> None:
        registry = bds.load()
        assert registry is not None
        self.assertEqual(set(registry["statuses"]),
                         set(bds.STATUS_DEFINITIONS))

    def test_registry_definition_text_matches_the_tool(self) -> None:
        """The recorded definitions are how a reader interprets a status.

        They were unchecked, so editing STATUS_DEFINITIONS without re-running
        --init left the registry explaining the previous wording.
        """
        registry = bds.load()
        assert registry is not None
        self.assertEqual(registry["statuses"], bds.STATUS_DEFINITIONS)

    def test_no_document_is_unclassified(self) -> None:
        registry = bds.load()
        assert registry is not None
        bad = [e["path"] for e in registry["entries"]
               if e["status"] == "UNCLASSIFIED"]
        self.assertEqual(bad, [])

    def test_coverage_flag_runs_against_the_real_tree(self) -> None:
        """The flag is how the judged-vs-derived split is re-measured."""
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "build_document_status.py"),
             "--coverage"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("assigned individually", proc.stdout)
        self.assertIn(bds.ORIGIN_NAMED + ":", proc.stdout)
        self.assertIn(bds.ORIGIN_RULE + ":", proc.stdout)


if __name__ == "__main__":
    unittest.main()
