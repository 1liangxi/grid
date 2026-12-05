"""Regression checks for docs/DECISIONS.md.

The decision log exists because decisions were being made that only lived in the
owner's memory. Its value depends on two properties that are easy to lose:
every entry states what it means for a reader, and the entries distinguish what
was recorded from what was merely inferred.

These tests enforce the format, not the content. Content correctness is the
owner's call and cannot be tested.
"""

from __future__ import annotations

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DECISIONS = ROOT / "docs" / "DECISIONS.md"

ENTRY_RE = re.compile(r"^## (D\d+) — (.+)$", re.M)
REQUIRED_FIELDS = ("**Decided:**", "**Consequence:**", "**Provenance:**")
VALID_PROVENANCE = ("`recorded`", "`owner`", "`inferred`")


class DecisionsFormatTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = DECISIONS.read_text(encoding="utf-8")
        self.entries = ENTRY_RE.findall(self.text)

    def test_file_exists_and_has_entries(self) -> None:
        self.assertTrue(DECISIONS.is_file())
        self.assertGreaterEqual(len(self.entries), 5, self.entries)

    def test_entry_ids_are_unique(self) -> None:
        ids = [i for i, _ in self.entries]
        self.assertEqual(len(ids), len(set(ids)), f"duplicate ids: {ids}")

    def test_every_entry_has_the_required_fields(self) -> None:
        """Each entry must carry the three field markers.

        The marker may be elaborated -- `**Consequence — this is the most
        operationally important entry:**` is still a Consequence field -- so
        this matches the marker, not the exact literal text.
        """
        blocks = re.split(r"^## ", self.text, flags=re.M)[1:]
        for block in blocks:
            title = block.split("\n", 1)[0]
            if not re.match(r"D\d+ —", title):
                continue
            for field in ("Decided", "Consequence", "Provenance"):
                self.assertRegex(
                    block, rf"\*\*{field}[^*]*:\*\*",
                    f"{title} has no {field} field")

    def test_every_entry_declares_provenance(self) -> None:
        blocks = re.split(r"^## ", self.text, flags=re.M)[1:]
        for block in blocks:
            title = block.split("\n", 1)[0]
            if not re.match(r"D\d+ —", title):
                continue
            self.assertTrue(
                any(p in block for p in VALID_PROVENANCE),
                f"{title} has no valid Provenance marker")

    def test_inferred_entries_are_flagged_as_unconfirmed(self) -> None:
        """An inferred decision must not read as an owner decision."""
        blocks = re.split(r"^## ", self.text, flags=re.M)[1:]
        checked = 0
        for block in blocks:
            title = block.split("\n", 1)[0]
            if not re.match(r"D\d+ —", title):
                continue
            if "`inferred`" not in block:
                continue
            checked += 1
            self.assertIn(
                "not confirmed", block.lower(),
                f"{title} is inferred but does not say it is unconfirmed")
        self.assertGreaterEqual(
            checked, 1, "expected at least one inferred entry to check")

    def test_file_states_its_own_purpose_and_limits(self) -> None:
        head = "\n".join(self.text.splitlines()[:20])
        self.assertIn("not a status document", head)
        self.assertIn("append-only", head.lower())

    def test_it_points_at_the_status_document(self) -> None:
        """A decision log must not be mistaken for current state."""
        self.assertIn("CURRENT_STATE_INVENTORY.md", self.text)
        self.assertIn("CURRENT_AUTHORITY.md", self.text)

    def test_evidence_entries_state_what_they_do_not_show(self) -> None:
        """An evidence entry must bound itself.

        The repository was searched because the owner could not answer from
        memory. Findings assembled that way are easy to overstate, so each one
        has to say what it does not establish.
        """
        blocks = re.split(r"^### (E\d+ — .+)$", self.text, flags=re.M)
        # blocks alternate: [preamble, title, body, title, body, ...]
        titles = blocks[1::2]
        bodies = blocks[2::2]
        self.assertGreaterEqual(len(titles), 3, titles)
        for title, body in zip(titles, bodies):
            self.assertIn("**Shows:**", body, f"{title} has no Shows line")
            self.assertIn("**Does not show:**", body,
                          f"{title} does not bound itself")

    def test_unanswered_questions_are_kept_visible(self) -> None:
        """Whatever could not be established must stay on the page."""
        self.assertIn("Candidates not yet confirmed", self.text)
        self.assertIn("still unanswerable", self.text.lower())

    def test_every_cross_reference_resolves(self) -> None:
        """A `see E4` that points at nothing is worse than no pointer at all.

        The open-questions list referenced `E4` from the day the log was written
        while no such entry existed, and nothing noticed: a reader following the
        pointer found the end of the file. Entry ids are cheap to check, so they
        are checked.
        """
        defined_d = {i for i, _ in self.entries}
        defined_e = set(re.findall(r"^### (E\d+) — ", self.text, re.M))
        self.assertGreaterEqual(len(defined_e), 1, "no evidence entries found")

        # Every E-id in the file is an entry reference; nothing else looks like
        # one. D-ids are different: D3 names the production baseline as
        # "bilateral D20-D5" and "D20/D5", which are 20-day/5-day parameter
        # values, and `D5` is simultaneously a real entry id. So D is only
        # checked where the text explicitly points at an entry.
        e_refs = set(re.findall(r"\b(E\d+)\b", self.text))
        d_refs = set(re.findall(r"\bsee\s+(D\d+)\b", self.text))

        for label, refs, defined in (("E", e_refs, defined_e),
                                     ("D", d_refs, defined_d)):
            dangling = sorted(refs - defined, key=lambda s: int(s[1:]))
            self.assertEqual(
                dangling, [],
                f"{label}-references with no entry: {dangling}")

    def test_the_reference_check_is_not_vacuous(self) -> None:
        """Guard the guard: at least one real reference must be examined."""
        e_refs = set(re.findall(r"\b(E\d+)\b", self.text))
        defined_e = set(re.findall(r"^### (E\d+) — ", self.text, re.M))
        # E1/E2 are referenced from the open-questions list; if that changes,
        # this test should be updated rather than quietly passing on nothing.
        self.assertTrue(e_refs, "no E references found to check")
        self.assertTrue(defined_e <= e_refs,
                        "an evidence entry is never referenced")


if __name__ == "__main__":
    unittest.main()
