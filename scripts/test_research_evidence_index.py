from __future__ import annotations

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs" / "research_evidence_index.json"
AUTHORITY = ROOT / "docs" / "CURRENT_AUTHORITY.md"


class ResearchEvidenceIndexTests(unittest.TestCase):
    def test_authority_and_index_exist(self) -> None:
        self.assertTrue(AUTHORITY.is_file())
        self.assertTrue(INDEX.is_file())

    def test_index_separates_location_reproducibility_and_execution_status(self) -> None:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], "1.1")
        self.assertEqual(
            set(data["status_fields"]),
            {"location_status", "historical_reproducibility", "current_execution_status"},
        )

        seen = set()
        for entry in data["entries"]:
            self.assertNotIn(entry["id"], seen)
            seen.add(entry["id"])
            self.assertTrue(entry.get("source_document"))
            self.assertTrue(entry.get("location_status"))
            self.assertTrue(entry.get("historical_reproducibility"))
            self.assertTrue(entry.get("current_execution_status"))
            self.assertNotIn("reproduction_ready", entry)

            if entry["location_status"] == "repository":
                self.assertTrue(entry.get("artifact_path"))
                self.assertTrue((ROOT / entry["artifact_path"]).is_file())
            else:
                self.assertTrue(entry.get("blocker"))

    def test_partial_historical_replay_is_not_presented_as_currently_executable(self) -> None:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
        entries = {entry["id"]: entry for entry in data["entries"]}
        accepted = entries["accepted-historical-replay-2026-08-16"]
        self.assertEqual(accepted["location_status"], "repository")
        self.assertEqual(
            accepted["historical_reproducibility"], "B_PARTIALLY_RECONSTRUCTABLE"
        )
        self.assertEqual(accepted["current_execution_status"], "not_claimed")
        self.assertTrue(accepted["blocker"])

    def test_external_recovered_input_keeps_recorded_path_without_claiming_readiness(self) -> None:
        data = json.loads(INDEX.read_text(encoding="utf-8"))
        entries = {entry["id"]: entry for entry in data["entries"]}
        eth = entries["canonical-recovered-ETHUSDT"]
        self.assertEqual(eth["location_status"], "external_local")
        self.assertTrue(eth["artifact_path"].endswith("dataset-cache\\ETHUSDT.pkl"))
        self.assertNotEqual(eth["current_execution_status"], "ready")
        self.assertTrue(eth["blocker"])


if __name__ == "__main__":
    unittest.main()
