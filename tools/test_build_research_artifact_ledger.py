"""Regression tests for tools/build_research_artifact_ledger.py.

The ledger's whole value is that a new script cannot be added without someone
saying what becomes of it, so these tests inject each way that could fail to
happen: an undeclared file, a laundered one, a ghost entry, a bogus disposition.
A test that only asserted "the real ledger passes" would not prove the gate does
anything.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_research_artifact_ledger",
    ROOT / "tools" / "build_research_artifact_ledger.py")
assert SPEC and SPEC.loader
ledger_tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ledger_tool)


class ScopeTest(unittest.TestCase):
    """What the gate considers a hand-written artifact."""

    def test_current_surface_scripts_are_in_scope(self) -> None:
        self.assertTrue(ledger_tool.in_scope("scripts/backtest_foo.py"))
        self.assertTrue(ledger_tool.in_scope("tools/build_thing.py"))

    def test_tests_are_out_of_scope(self) -> None:
        """pytest collects every one of them, so they are bound by construction."""
        self.assertFalse(ledger_tool.in_scope("scripts/test_repo_guard.py"))
        self.assertFalse(ledger_tool.in_scope("tools/test_build_document_status.py"))

    def test_archived_and_nested_files_are_out_of_scope(self) -> None:
        self.assertFalse(ledger_tool.in_scope("scripts/archive/research/x.py"))
        self.assertFalse(ledger_tool.in_scope("live_trading/engine.py"))

    def test_non_python_is_out_of_scope(self) -> None:
        self.assertFalse(ledger_tool.in_scope("scripts/README.md"))


class CheckerFiresTest(unittest.TestCase):
    """Each defect must be reported."""

    def _ledger(self, pre_gate: list[str], entries: list[dict]) -> dict:
        return {
            "schema_version": "1.0",
            "dispositions": dict(ledger_tool.DISPOSITION_DEFINITIONS),
            "pre_gate_surface": pre_gate,
            "entries": entries,
        }

    def test_an_undeclared_script_is_reported(self) -> None:
        failures = ledger_tool.check(
            self._ledger(["scripts/old.py"], []),
            ["scripts/old.py", "scripts/new.py"],
        )
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("scripts/new.py", failures[0])
        self.assertIn("UNKNOWN is a valid answer", failures[0])

    def test_a_declared_script_passes(self) -> None:
        failures = ledger_tool.check(
            self._ledger(["scripts/old.py"],
                         [{"path": "scripts/new.py",
                           "disposition": "CURRENT_TOOL"}]),
            ["scripts/old.py", "scripts/new.py"],
        )
        self.assertEqual(failures, [])

    def test_unknown_is_a_legal_disposition(self) -> None:
        """Recording 'nobody has looked' beats guessing or staying silent."""
        failures = ledger_tool.check(
            self._ledger([], [{"path": "scripts/x.py", "disposition": "UNKNOWN"}]),
            ["scripts/x.py"],
        )
        self.assertEqual(failures, [])

    def test_a_bogus_disposition_is_reported(self) -> None:
        failures = ledger_tool.check(
            self._ledger([], [{"path": "scripts/x.py", "disposition": "PROBABLY_FINE"}]),
            ["scripts/x.py"],
        )
        self.assertTrue(any("unknown disposition" in f for f in failures), failures)

    def test_a_path_cannot_be_grandfathered_and_declared(self) -> None:
        """The two lists are alternatives; overlap means the ledger is ambiguous."""
        failures = ledger_tool.check(
            self._ledger(["scripts/x.py"],
                         [{"path": "scripts/x.py", "disposition": "CURRENT_TOOL"}]),
            ["scripts/x.py"],
        )
        self.assertTrue(any("both" in f for f in failures), failures)

    def test_a_ghost_entry_is_reported(self) -> None:
        failures = ledger_tool.check(
            self._ledger([], [{"path": "scripts/gone.py",
                               "disposition": "CURRENT_TOOL"}]),
            [],
        )
        self.assertTrue(any("not a tracked file" in f for f in failures), failures)

    def test_a_stale_grandfathered_path_is_reported(self) -> None:
        failures = ledger_tool.check(
            self._ledger(["scripts/gone.py"], []), []
        )
        self.assertTrue(
            any("no longer tracked" in f for f in failures), failures)

    def test_edited_disposition_definitions_are_reported(self) -> None:
        """The recorded definitions are how a reader interprets a disposition."""
        ledger = self._ledger([], [])
        ledger["dispositions"]["CURRENT_TOOL"] = "an older wording"
        failures = ledger_tool.check(ledger, [])
        self.assertTrue(
            any("definitions differ" in f for f in failures), failures)

    def test_a_malformed_ledger_is_reported(self) -> None:
        failures = ledger_tool.check({"grandfathered": "not-a-list"}, [])
        self.assertTrue(any("malformed" in f for f in failures), failures)


class LiveLedgerTest(unittest.TestCase):
    """The real ledger must be in sync with the real tree."""

    def test_ledger_exists_and_passes(self) -> None:
        ledger = ledger_tool.load()
        self.assertIsNotNone(
            ledger, "docs/research_artifact_ledger.json is missing")
        present = sorted(p for p in ledger_tool.tracked_files()
                         if ledger_tool.in_scope(p))
        self.assertGreater(len(present), 0)
        self.assertEqual(ledger_tool.check(ledger, present), [])

    def test_every_disposition_used_is_defined(self) -> None:
        ledger = ledger_tool.load()
        assert ledger is not None
        defined = set(ledger_tool.DISPOSITION_DEFINITIONS)
        for entry in ledger["entries"]:
            self.assertIn(entry["disposition"], defined, entry["path"])

    def test_the_pre_gate_surface_is_a_boundary_not_a_review(self) -> None:
        """The key was renamed because "reviewed baseline" overstated what happened.

        Nothing reviewed those 185 files. They are recorded so that "new" is
        decidable, and the ledger says so in `pre_gate_note` rather than leaving a
        reader to assume the list means judgement. This test pins the honesty, not
        the mechanism.
        """
        ledger = ledger_tool.load()
        assert ledger is not None
        self.assertIn("pre_gate_surface", ledger)
        self.assertNotIn("grandfathered", ledger,
                         "the renamed key must not come back by accident")
        note = ledger.get("pre_gate_note", "")
        self.assertIn("BOUNDARY, not a review", note)
        self.assertTrue(ledger["pre_gate_surface"])

    def test_a_declared_path_leaves_the_boundary_list(self) -> None:
        """Otherwise the ledger contradicts itself and `check` rejects it."""
        ledger = ledger_tool.load()
        assert ledger is not None
        declared = {e["path"] for e in ledger["entries"]}
        overlap = declared & set(ledger["pre_gate_surface"])
        self.assertEqual(overlap, set(), overlap)

    def test_the_binding_measurement_is_recorded_with_its_caveat(self) -> None:
        """The measurement is evidence, and it is deliberately not the criterion.

        The reference scan behind it was wrong three times before it was right, so
        the ledger records the numbers *and* says they are not what the gate acts
        on. A future reader must not mistake it for a rule.
        """
        ledger = ledger_tool.load()
        assert ledger is not None
        measurement = ledger.get("binding_measurement")
        self.assertIsInstance(measurement, dict)
        self.assertEqual(measurement["in_scope"],
                         measurement["strongly_bound"]
                         + measurement["bookkeeping_bound_only"]
                         + measurement["bound_by_nothing"])
        self.assertIn("NOT the gates criterion", measurement["caveat"])


if __name__ == "__main__":
    unittest.main()
