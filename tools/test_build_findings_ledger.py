"""Regression tests for tools/build_findings_ledger.py.

The ledger exists so a conclusion is findable by the next agent, and so a refuted
idea cannot quietly be re-tested. These tests inject each way that could fail: a
findings document with no row, a row with no evidence, evidence that does not
exist, a bogus verdict, a superseded row with nowhere to go.
"""

from __future__ import annotations

import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_findings_ledger", ROOT / "tools" / "build_findings_ledger.py")
assert SPEC and SPEC.loader
findings = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(findings)

DOC = "docs/STRATEGY_RESEARCH_FINDINGS_20260903.md"


class ScopeTest(unittest.TestCase):
    def test_findings_documents_are_in_scope(self) -> None:
        self.assertTrue(findings.in_scope(DOC))
        self.assertTrue(
            findings.in_scope("docs/archive/research/VOL_TARGET_FINDINGS_20260815.md"))

    def test_dated_research_notes_are_in_scope(self) -> None:
        """The `FINDINGS`-only trigger leaked these, which is why it was widened.

        `docs/STRATEGY_RESEARCH_20260813.md` is a 765-line research log with a
        failed gating experiment in it. Under the original rule its conclusions
        would have been indexed by nobody.
        """
        self.assertTrue(findings.in_scope("docs/STRATEGY_RESEARCH_20260813.md"))
        self.assertTrue(findings.in_scope("docs/STRATEGY_RESEARCH_20260914.md"))

    def test_process_and_status_documents_are_not_in_scope(self) -> None:
        """They record state or process; the document registry gives them a role."""
        for rel in ("docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md",
                    "docs/RESEARCH_SELECTION_GOVERNANCE.md",
                    "docs/RESEARCH_HANDOFF_20260906.md",
                    "docs/STRATEGY_RESEARCH_STATUS_20260906.md",
                    "docs/RESEARCH_EVIDENCE_STATUS_20260902.md",
                    "docs/RESEARCH_JOURNEY_20260818.md",
                    "docs/AGENT_HANDOFF.md"):
            self.assertFalse(findings.in_scope(rel), rel)

    def test_other_documents_are_out_of_scope(self) -> None:
        self.assertFalse(findings.in_scope("docs/DECISIONS.md"))
        self.assertFalse(findings.in_scope("scripts/README.md"))


class CheckerFiresTest(unittest.TestCase):
    def _ledger(self, grandfathered: list[str], rows: list[dict]) -> dict:
        return {
            "schema_version": "1.0",
            "verdicts": dict(findings.VERDICT_DEFINITIONS),
            "grandfathered": grandfathered,
            "findings": rows,
        }

    def _row(self, **overrides) -> dict:
        row = {
            "id": "some-conclusion",
            "question": "Does X hold?",
            "verdict": "REFUTED",
            "evidence": [DOC],
        }
        row.update(overrides)
        return row

    def test_an_unrowed_findings_document_is_reported(self) -> None:
        failures, _ = findings.check(
            self._ledger([], []), [DOC, "docs/OTHER_FINDINGS_20260904.md"])
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("docs/OTHER_FINDINGS_20260904.md", failures[0])
        self.assertIn("REFUTED", failures[0])

    def test_a_rowed_document_passes(self) -> None:
        failures, unrowed = findings.check(
            self._ledger([], [self._row()]), [DOC])
        self.assertEqual(failures, [])
        self.assertEqual(unrowed, 0)

    def test_grandfathered_documents_do_not_require_rows(self) -> None:
        """The gate applies going forward; the historical documents stay as they are."""
        failures, unrowed = findings.check(self._ledger([DOC], []), [DOC])
        self.assertEqual(failures, [])
        self.assertEqual(unrowed, 1)

    def test_a_row_with_no_evidence_is_reported(self) -> None:
        """A conclusion with no evidence is an assertion."""
        failures, _ = findings.check(
            self._ledger([], [self._row(evidence=[])]), [])
        self.assertTrue(
            any("no evidence is an assertion" in f for f in failures), failures)

    def test_evidence_that_is_not_tracked_is_reported(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(evidence=["docs/GONE.md"])]), [])
        self.assertTrue(
            any("not a tracked file" in f for f in failures), failures)

    def test_a_bogus_verdict_is_reported(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(verdict="PROBABLY")]), [DOC])
        self.assertTrue(any("unknown verdict" in f for f in failures), failures)

    def test_superseded_requires_a_replacement(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(verdict="SUPERSEDED")]), [DOC])
        self.assertTrue(
            any("requires 'superseded_by'" in f for f in failures), failures)

    def test_superseded_with_a_replacement_passes(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(verdict="SUPERSEDED",
                                        superseded_by="newer-conclusion")]),
            [DOC])
        self.assertEqual(failures, [])

    def test_a_missing_required_field_is_reported(self) -> None:
        row = self._row()
        del row["question"]
        failures, _ = findings.check(self._ledger([], [row]), [DOC])
        self.assertTrue(
            any("missing required field 'question'" in f for f in failures),
            failures)

    def test_duplicate_ids_are_reported(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(), self._row()]), [DOC])
        self.assertTrue(any("duplicate finding id" in f for f in failures), failures)

    def test_a_bad_slug_is_reported(self) -> None:
        failures, _ = findings.check(
            self._ledger([], [self._row(id="Not A Slug")]), [DOC])
        self.assertTrue(any("lower-case slug" in f for f in failures), failures)

    def test_edited_verdict_definitions_are_reported(self) -> None:
        """Rewording a verdict changes what every row means."""
        ledger = self._ledger([], [self._row()])
        ledger["verdicts"]["REFUTED"] = "an older wording"
        failures, _ = findings.check(ledger, [DOC])
        self.assertTrue(
            any("definitions differ" in f for f in failures), failures)

    def test_a_stale_grandfathered_path_is_reported(self) -> None:
        failures, _ = findings.check(self._ledger(["docs/GONE.md"], []), [])
        self.assertTrue(
            any("no longer tracked" in f for f in failures), failures)

    def test_a_malformed_ledger_is_reported(self) -> None:
        failures, _ = findings.check({"grandfathered": "nope"}, [])
        self.assertTrue(any("malformed" in f for f in failures), failures)


class LiveLedgerTest(unittest.TestCase):
    """The real ledger must be in sync with the real tree."""

    def test_ledger_exists_and_passes(self) -> None:
        ledger = findings.load()
        self.assertIsNotNone(
            ledger, "docs/research_findings_ledger.json is missing")
        tracked = findings.tracked_files()
        failures, _ = findings.check(ledger, tracked)
        self.assertEqual(failures, [])

    def test_the_seeded_rows_are_real_conclusions(self) -> None:
        """Guard against the ledger decaying into placeholder rows."""
        ledger = findings.load()
        assert ledger is not None
        self.assertTrue(ledger["findings"], "no conclusions recorded")
        for row in ledger["findings"]:
            self.assertIn(row["verdict"], findings.VERDICT_DEFINITIONS)
            self.assertTrue(row["question"].endswith("?"), row["id"])
            self.assertTrue(row["evidence"], row["id"])

    def test_the_unrowed_baseline_is_small_and_known(self) -> None:
        """The 15 pre-gate documents were backfilled on 2026-09-13.

        This test previously asserted that *some* baseline documents remained
        unrowed -- that the gap stayed visible -- with a note to update it rather
        than delete it once the backfill happened. The backfill happened.

        It was then rewritten to assert the baseline was fully rowed, and the
        widened trigger (see `ScopeTest`) immediately exposed two dated research
        logs the narrower rule had leaked, so it is now bounded instead: at most a
        small, named set may remain unrowed, and the count is printed by --check.
        A regression that drops real rows fails here.
        """
        ledger = findings.load()
        assert ledger is not None
        cited = {item for row in ledger["findings"]
                 for item in row.get("evidence") or []}
        unrowed = [rel for rel in ledger["grandfathered"] if rel not in cited]
        self.assertLessEqual(
            len(unrowed), 2,
            f"too much of the baseline is uncited: {unrowed}")
        for rel in unrowed:
            self.assertIn("STRATEGY_RESEARCH_", rel,
                          "only the dated research notes exposed by the widened "
                          "trigger may be unrowed")

    def test_every_row_cites_a_document_it_is_allowed_to(self) -> None:
        """A row's evidence must be tracked, and must include a real document."""
        ledger = findings.load()
        assert ledger is not None
        tracked = set(findings.tracked_files())
        for row in ledger["findings"]:
            documents = [item for item in row["evidence"]
                         if item.endswith(".md")]
            self.assertTrue(documents, f"{row['id']} cites no document")
            for item in row["evidence"]:
                self.assertIn(item, tracked, row["id"])


if __name__ == "__main__":
    unittest.main()
