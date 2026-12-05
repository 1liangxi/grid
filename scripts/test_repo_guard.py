"""High-value unit tests for the read-only repository guard."""

from __future__ import annotations

import importlib.util
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).with_name("repo_guard.py")
SPEC = importlib.util.spec_from_file_location("repo_guard", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
repo_guard = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_guard
SPEC.loader.exec_module(repo_guard)


class RepoGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = repo_guard.discover_repo_root()

    def test_clean_fixture_has_no_forbidden_paths(self) -> None:
        self.assertEqual(
            repo_guard.forbidden_tracked_paths(
                ["docs/README.md", "scripts/repo_guard.py"]
            ),
            [],
        )

    def test_tracked_live_config_fails(self) -> None:
        self.assertEqual(
            repo_guard.forbidden_tracked_paths(["live_config.json"]),
            ["live_config.json"],
        )

    def test_tracked_market_db_fails(self) -> None:
        self.assertEqual(
            repo_guard.forbidden_tracked_paths(["data/market.db"]),
            ["data/market.db"],
        )

    def test_generated_cache_prefix_fails(self) -> None:
        self.assertEqual(
            repo_guard.forbidden_tracked_paths(
                ["output/live_models/sol_model.pkl", "output/dataset_cache/features.pkl"]
            ),
            [
                "output/dataset_cache/features.pkl",
                "output/live_models/sol_model.pkl",
            ],
        )

    def test_canonical_hash_mismatch_fails(self) -> None:
        result = repo_guard.identity_result("canonical_report", "expected", "actual")
        self.assertEqual(result.level, "FAIL")

    def test_ci_mode_allows_missing_local_asset(self) -> None:
        result = repo_guard.asset_presence_result(
            self.repo_root,
            "market_db_boundary",
            "missing-local-market.db",
            repo_guard.CANONICAL_DB_SHA,
            ci=True,
        )
        self.assertEqual(result.level, "SKIP")

    def test_gitlink_mode_mismatch_fails(self) -> None:
        # The expected set is empty as of 2026-09-13 (see repo_guard.py), so the
        # rule is exercised directly rather than through the set.
        result = repo_guard.gitlink_mode_result("some_gitlink", "100644")
        self.assertEqual(result.level, "FAIL")
        self.assertIn("expected mode 160000", result.detail)

    def test_gitlink_mode_pass_and_missing(self) -> None:
        self.assertEqual(
            repo_guard.gitlink_mode_result("g", "160000").level, "PASS")
        missing = repo_guard.gitlink_mode_result("g", None)
        self.assertEqual(missing.level, "FAIL")
        self.assertIn("missing", missing.detail)

    def test_no_gitlink_is_expected_after_the_2026_09_13_removal(self) -> None:
        """Guard against a silent re-introduction of the removed gitlinks."""
        self.assertEqual(repo_guard.EXPECTED_GITLINKS, set())
        for removed in ("repo_classic_grid", "tmp_bls", "tmp_cpi_schedule"):
            self.assertNotIn(removed, repo_guard.EXPECTED_GITLINKS)

    def test_gitlink_modes_query_is_safe_when_nothing_is_expected(self) -> None:
        """An empty expected set must not blow up the git query."""
        self.assertEqual(repo_guard.gitlink_modes(self.repo_root), {})

    def test_main_workspace_detection_is_advisory(self) -> None:
        main_result = repo_guard.workspace_result(True)
        task_result = repo_guard.workspace_result(False)
        self.assertEqual(main_result.level, "WARN")
        self.assertIn("read-only audit is allowed", main_result.detail)
        self.assertEqual(task_result.level, "PASS")
        self.assertIn("dedicated task worktree", task_result.detail)

    def test_main_workspace_allows_documentation_work(self) -> None:
        """The rule has to be livable, or it gets ignored instead of followed."""
        for path in ("docs/DECISIONS.md", "AGENTS.md", "README.md",
                     "scripts/repo_guard.py",
                     "tools/build_document_status.py",
                     "docs/CURRENT_STATE_INVENTORY.md"):
            result = repo_guard.workspace_result(True, [path])
            self.assertEqual(result.level, "WARN", path)

    def test_the_engine_tests_are_part_of_the_isolated_surface(self) -> None:
        """Tests of the engine describe its contract, so they are not 'just docs'."""
        result = repo_guard.workspace_result(
            True, ["live_trading/tests/test_engine.py"])
        self.assertEqual(result.level, "FAIL")

    def test_main_workspace_fails_on_a_strategy_surface_change(self) -> None:
        """This is the work that must not mix with long-lived local state."""
        for path in ("live_trading/engine.py", "weekend_grid_bot/grid.py",
                     "analysis/dashboard.py", "live_config.json"):
            result = repo_guard.workspace_result(True, [path])
            self.assertEqual(result.level, "FAIL", path)
            self.assertIn(path, result.detail)
            self.assertIn("dedicated worktree", result.detail)

    def test_main_workspace_failure_names_every_offending_path(self) -> None:
        result = repo_guard.workspace_result(
            True, ["docs/README.md", "live_trading/engine.py",
                   "weekend_grid_bot/bot.py"])
        self.assertEqual(result.level, "FAIL")
        self.assertIn("live_trading/engine.py", result.detail)
        self.assertIn("weekend_grid_bot/bot.py", result.detail)
        self.assertNotIn("docs/README.md", result.detail)

    def test_a_task_worktree_is_never_restricted(self) -> None:
        result = repo_guard.workspace_result(False, ["live_trading/engine.py"])
        self.assertEqual(result.level, "PASS")


class LocalScratchSurfaceTests(unittest.TestCase):
    """Untracked-and-unignored local state must fail, not warn.

    A warning is what this repository already had while it accumulated five probe
    directories, 43 scratch files and a dozen empty pytest scratch directories.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._saved = {"run_git": repo_guard.run_git}
        (self.root / "output").mkdir()

    def tearDown(self) -> None:
        for name, value in self._saved.items():
            setattr(repo_guard, name, value)
        self._tmp.cleanup()

    def _status(self, entries: list[str]) -> None:
        """Feed the guard the porcelain records git would print."""
        payload = "".join(f"?? {entry}\0" for entry in entries).encode("utf-8")
        repo_guard.run_git = lambda *a, **k: payload

    def test_unexplained_local_state_fails(self) -> None:
        self._status(["output/probe-junk/"])
        result = repo_guard.local_scratch_result(self.root)
        self.assertEqual(result.level, "FAIL")
        self.assertIn("output/probe-junk/", result.detail)
        # The message must name the three legitimate exits, or the failure is a
        # puzzle rather than an instruction.
        self.assertIn(".gitignore", result.detail)
        self.assertIn("LOCAL_SCRATCH_ALLOWLIST", result.detail)

    def test_allowlisted_evidence_passes_and_is_reported(self) -> None:
        self._status(["output/baseline-runs/"])
        result = repo_guard.local_scratch_result(self.root)
        self.assertEqual(result.level, "PASS")
        self.assertIn("output/baseline-runs/", result.detail)

    def test_a_new_sibling_of_an_allowed_path_still_fails(self) -> None:
        """Prefix matching must not become a loophole for new directories."""
        self._status(["output/baseline-runs-evil/"])
        result = repo_guard.local_scratch_result(self.root)
        self.assertEqual(result.level, "FAIL")
        self.assertIn("output/baseline-runs-evil/", result.detail)

    def test_clean_tree_passes_without_claiming_evidence(self) -> None:
        self._status([])
        result = repo_guard.local_scratch_result(self.root)
        self.assertEqual(result.level, "PASS")
        self.assertEqual(result.detail, "no unexplained local state")

    def test_the_allowlist_entries_all_carry_a_reason(self) -> None:
        """An allowlist without reasons is a list of exceptions nobody can review."""
        self.assertTrue(repo_guard.LOCAL_SCRATCH_ALLOWLIST)
        for path, reason in repo_guard.LOCAL_SCRATCH_ALLOWLIST.items():
            self.assertTrue(path.endswith("/"), path)
            self.assertGreater(len(reason), 30, path)

    def test_dirty_and_staged_counts_are_warnings(self) -> None:
        self.assertEqual(repo_guard.status_result("tracked_unstaged", 0).level, "PASS")
        self.assertEqual(repo_guard.status_result("tracked_unstaged", 1).level, "WARN")
        self.assertEqual(repo_guard.status_result("tracked_staged", 0).level, "PASS")
        self.assertEqual(repo_guard.status_result("tracked_staged", 2).level, "WARN")

    def test_existing_but_untracked_governance_file_fails(self) -> None:
        result = repo_guard.governance_path_result(
            "AGENTS.md", exists=True, tracked=False
        )
        self.assertEqual(result.level, "FAIL")
        self.assertIn("not tracked", result.detail)


class MarketInputIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "data" / "market.db"
        self.path.parent.mkdir()
        self.path.write_bytes(b"synthetic noncanonical database fixture")
        self.registry = self.root / repo_guard.MARKET_INPUT_REGISTRY
        self.registry.parent.mkdir()
        self.document = {
            "schema_version": "1.0",
            "logical_path": "data/market.db",
            "noncanonical_snapshots": [{
                "snapshot_id": "test-protected-input",
                "classification": "PROTECT_LOCAL",
                "canonical": False,
                "sha256": repo_guard.sha256_file(self.path),
                "size_bytes": self.path.stat().st_size,
            }],
        }
        self.write_registry()
        self.tracked = patch.object(repo_guard, "tracked_paths", return_value=[repo_guard.MARKET_INPUT_REGISTRY])
        self.tracked.start()
        self.addCleanup(self.tracked.stop)

    def write_registry(self) -> None:
        self.registry.write_text(json.dumps(self.document), encoding="utf-8")

    def test_registered_noncanonical_snapshot_passes_without_mutation(self) -> None:
        before = self.path.read_bytes(), self.path.stat().st_mtime_ns
        result = repo_guard.market_database_result(self.root)
        self.assertEqual(result.level, "PASS")
        self.assertIn("registered noncanonical", result.detail)
        self.assertIn("NOT the frozen Phase 2 canonical", result.detail)
        self.assertEqual(before, (self.path.read_bytes(), self.path.stat().st_mtime_ns))

    def test_registration_never_satisfies_strict_canonical_check(self) -> None:
        for ci in (False, True):
            result = repo_guard.market_database_result(self.root, require_canonical_db=True, ci=ci)
            self.assertEqual(result.level, "FAIL")
            self.assertIn("frozen Phase 2 canonical", result.detail)

    def test_canonical_identity_passes_both_modes(self) -> None:
        canonical = b"synthetic canonical database fixture"
        self.path.write_bytes(canonical)
        with (
            patch.object(repo_guard, "CANONICAL_DB_SHA", repo_guard.sha256_bytes(canonical)),
            patch.object(repo_guard, "CANONICAL_DB_SIZE", len(canonical)),
        ):
            for strict in (False, True):
                result = repo_guard.market_database_result(self.root, require_canonical_db=strict)
                self.assertEqual(result.level, "PASS")
                self.assertIn("matches frozen", result.detail)

    def test_same_size_content_drift_is_rejected(self) -> None:
        old = self.path.read_bytes()
        self.path.write_bytes(b"X" + old[1:])
        self.assertEqual(repo_guard.market_database_result(self.root).level, "FAIL")

    def test_wrong_registered_size_is_rejected(self) -> None:
        self.document["noncanonical_snapshots"][0]["size_bytes"] += 1
        self.write_registry()
        self.assertEqual(repo_guard.market_database_result(self.root).level, "FAIL")

    def test_missing_default_skips_but_strict_or_explicit_input_fails(self) -> None:
        empty_root = self.root / "empty"
        (empty_root / "docs").mkdir(parents=True)
        (empty_root / repo_guard.MARKET_INPUT_REGISTRY).write_text(json.dumps(self.document), encoding="utf-8")
        self.assertEqual(repo_guard.market_database_result(empty_root, ci=True).level, "SKIP")
        self.assertEqual(repo_guard.market_database_result(empty_root, require_canonical_db=True, ci=True).level, "FAIL")
        self.assertEqual(repo_guard.market_database_result(empty_root, market_db=Path("missing.db")).level, "FAIL")

    def test_tracked_market_db_is_rejected_even_when_hash_matches(self) -> None:
        with patch.object(repo_guard, "tracked_paths", return_value=["data/market.db"]):
            self.assertEqual(repo_guard.market_database_result(self.root).level, "FAIL")

    def test_external_input_can_be_verified_without_copying_it(self) -> None:
        other_root = self.root / "worktree"
        (other_root / "docs").mkdir(parents=True)
        (other_root / repo_guard.MARKET_INPUT_REGISTRY).write_text(json.dumps(self.document), encoding="utf-8")
        self.assertEqual(repo_guard.market_database_result(other_root, market_db=self.path).level, "PASS")
        self.assertFalse((other_root / "data").exists())

    def test_nonempty_sqlite_journals_fail_without_touching_them(self) -> None:
        for suffix in ("-wal", "-journal"):
            with self.subTest(suffix=suffix):
                sidecar = Path(str(self.path) + suffix)
                sidecar.write_bytes(b"unbound pending changes")
                self.assertEqual(repo_guard.market_database_result(self.root).level, "FAIL")
                self.assertEqual(sidecar.read_bytes(), b"unbound pending changes")
                sidecar.write_bytes(b"")
        self.assertEqual(repo_guard.market_database_result(self.root).level, "PASS")

    def test_mutation_during_hashing_fails(self) -> None:
        original_hash = repo_guard.sha256_file

        def racing_hash(path: Path) -> str:
            digest = original_hash(path)
            path.write_bytes(path.read_bytes() + b"changed")
            return digest

        with patch.object(repo_guard, "sha256_file", side_effect=racing_hash):
            result = repo_guard.market_database_result(self.root)
        self.assertEqual(result.level, "FAIL")
        self.assertIn("changed during verification", result.detail)

    def test_unreadable_database_fails(self) -> None:
        with patch.object(repo_guard, "sha256_file", side_effect=PermissionError):
            self.assertEqual(repo_guard.market_database_result(self.root).level, "FAIL")

    def test_invalid_registry_cannot_approve_an_input(self) -> None:
        valid = json.loads(json.dumps(self.document))
        variants = [[], {**valid, "schema_version": "unknown"}]
        for field, value in (("canonical", True), ("classification", "UNKNOWN"), ("size_bytes", True), ("sha256", repo_guard.CANONICAL_DB_SHA)):
            variant = json.loads(json.dumps(valid))
            variant["noncanonical_snapshots"][0][field] = value
            variants.append(variant)
        duplicate = json.loads(json.dumps(valid))
        duplicate["noncanonical_snapshots"] *= 2
        variants.append(duplicate)
        for variant in variants:
            with self.subTest(variant=variant):
                self.registry.write_text(json.dumps(variant), encoding="utf-8")
                with self.assertRaises(repo_guard.GuardError):
                    repo_guard.market_database_result(self.root)

    def test_cli_strict_mode_keeps_nonzero_exit(self) -> None:
        def only_database(root: Path, **kwargs):
            kwargs.pop("as_json", None)
            return [repo_guard.market_database_result(root, **kwargs)]

        with (
            patch.object(repo_guard, "discover_repo_root", return_value=self.root),
            patch.object(repo_guard, "preflight", side_effect=only_database),
            patch.object(repo_guard, "check", side_effect=only_database),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            for mode in ("preflight", "check"):
                self.assertEqual(repo_guard.main([mode, "--market-db", str(self.path)]), 0)
                self.assertEqual(repo_guard.main([mode, "--market-db", str(self.path), "--require-canonical-db", "--ci"]), 1)

    def test_committed_record_remains_explicitly_noncanonical(self) -> None:
        records = repo_guard.registered_market_inputs(MODULE_PATH.parent.parent)
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0]["canonical"])
        self.assertEqual(records[0]["sha256"], "b3622420cef2798a2f3313b69f777cdf46066c1742d785e07c31d91927ecfd89")
        self.assertEqual(repo_guard.CANONICAL_DB_SHA, "a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e")


if __name__ == "__main__":
    unittest.main()

def test_current_authority_is_guarded_governance() -> None:
    assert "docs/CURRENT_AUTHORITY.md" in repo_guard.GOVERNANCE_PATHS
