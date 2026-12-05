from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from live_trading import walkforward_eval as walkforward_module
from live_trading.walkforward_eval import (
    EvaluationWindow,
    aggregate_windows,
    build_non_overlapping_windows,
    preserve_files,
    summarize_window,
)
from tools.experiment_provenance import build_config_identity
from tools.replay_provenance import canonical_json_bytes


class WalkforwardEvalTests(unittest.TestCase):
    def test_build_non_overlapping_windows_drops_partial_by_default(self) -> None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        end = datetime(2025, 9, 15, tzinfo=timezone.utc)
        windows = build_non_overlapping_windows(start, end, window_days=120)
        self.assertEqual(len(windows), 2)
        self.assertEqual(windows[0].start, start)
        self.assertEqual(windows[0].end, datetime(2025, 5, 1, tzinfo=timezone.utc))
        self.assertEqual(windows[1].end, datetime(2025, 8, 29, tzinfo=timezone.utc))

    def test_build_non_overlapping_windows_can_keep_partial(self) -> None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        end = datetime(2025, 9, 15, tzinfo=timezone.utc)
        windows = build_non_overlapping_windows(
            start,
            end,
            window_days=120,
            keep_partial=True,
        )
        self.assertEqual(len(windows), 3)
        self.assertEqual(windows[-1].end, end)

    def test_preserve_files_restores_existing_and_removes_temporary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "baseline.json"
            temporary = root / "selective.json"
            existing.write_bytes(b"authoritative-baseline")
            with preserve_files([existing, temporary]):
                existing.write_bytes(b"research-window")
                temporary.write_bytes(b"temporary-result")
            self.assertEqual(existing.read_bytes(), b"authoritative-baseline")
            self.assertFalse(temporary.exists())

    def test_preserve_files_restores_on_exception(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_bytes(b"original")
            with self.assertRaises(RuntimeError):
                with preserve_files([path]):
                    path.write_bytes(b"overwritten")
                    raise RuntimeError("boom")
            self.assertEqual(path.read_bytes(), b"original")

    def test_summarize_window_calculates_structural_and_shadow_deltas(self) -> None:
        window = EvaluationWindow(
            datetime(2025, 1, 1, tzinfo=timezone.utc),
            datetime(2025, 5, 1, tzinfo=timezone.utc),
        )
        baseline = {
            "performance": {
                "return_pct": 5.0,
                "max_drawdown_pct": -10.0,
                "fills": 100,
                "turnover": 10000.0,
            }
        }
        selective = {
            "performance": {
                "return_pct": 7.5,
                "max_drawdown_pct": -8.0,
                "fills": 90,
                "turnover": 9000.0,
            }
        }
        shadow = {
            "score_version": "v1",
            "hysteresis": 0.1,
            "actual_preemptions": 2,
            "recommendations": {"hold": 1, "switch": 1},
            "decisions": [
                {"candidate_coin": "BTC", "recommendation": "switch", "score_delta": 0.2},
                {"candidate_coin": "ETH", "recommendation": "hold", "score_delta": -0.7},
            ],
        }
        row = summarize_window(
            window=window,
            baseline=baseline,
            eth_selective=selective,
            shadow=shadow,
        )
        self.assertEqual(row["delta"]["return_pct_points"], 2.5)
        self.assertEqual(row["delta"]["max_drawdown_pct_points"], 2.0)
        self.assertEqual(row["delta"]["fills"], -10)
        self.assertEqual(row["shadow"]["by_candidate_coin"]["ETH"]["mean_score_delta"], -0.7)

    def test_aggregate_windows_reports_direction_without_optimizing(self) -> None:
        rows = [
            {
                "delta": {"return_pct_points": 2.0, "max_drawdown_pct_points": 1.0},
                "shadow": {"actual_preemptions": 2},
            },
            {
                "delta": {"return_pct_points": -1.0, "max_drawdown_pct_points": -2.0},
                "shadow": {"actual_preemptions": 1},
            },
            {
                "delta": {"return_pct_points": 0.0, "max_drawdown_pct_points": 0.5},
                "shadow": {"actual_preemptions": 0},
            },
        ]
        summary = aggregate_windows(rows)
        self.assertEqual(summary["windows"], 3)
        self.assertEqual(summary["eth_selective_return_better"], 1)
        self.assertEqual(summary["eth_selective_return_worse"], 1)
        self.assertEqual(summary["eth_selective_return_tied"], 1)
        self.assertEqual(summary["eth_selective_drawdown_better"], 2)
        self.assertEqual(summary["mean_return_delta_pct_points"], 0.3333)
        self.assertEqual(summary["median_return_delta_pct_points"], 0.0)
        self.assertEqual(summary["total_actual_preemptions"], 3)

    def test_invalid_window_arguments_fail_closed(self) -> None:
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        with self.assertRaises(ValueError):
            build_non_overlapping_windows(start, start, window_days=120)
        with self.assertRaises(ValueError):
            build_non_overlapping_windows(
                start,
                datetime(2025, 2, 1, tzinfo=timezone.utc),
                window_days=0,
            )


if __name__ == "__main__":
    unittest.main()


def _batch_inputs(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    config_path = tmp_path / "experiment-config.json"
    config_path.write_text(
        json.dumps(
            {
                "exchange": "synthetic",
                "trend_leg": {"risk": {"stop_atr_mult": 2.0}},
                "runtime": {"dry_run": True},
            }
        ),
        encoding="utf-8",
    )
    market_db_path = tmp_path / "market.db"
    market_db_path.write_bytes(b"synthetic-market-input")
    dependency_lock_path = tmp_path / "requirements.lock"
    dependency_lock_path.write_text("synthetic-lock\n", encoding="utf-8")
    return config_path, market_db_path, dependency_lock_path, tmp_path / "batch-artifacts"


@pytest.fixture(autouse=True)
def _allow_synthetic_batch_worktree(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(walkforward_module, "_assert_clean_worktree", lambda: None)


@pytest.mark.parametrize(
    ("context", "accepted"),
    [
        ("DISCOVERY_REUSE", True),
        ("CROSS_WINDOW_ROBUSTNESS", True),
        ("OOS", False),
    ],
)
def test_research_context_is_conservative(context: str, accepted: bool) -> None:
    if accepted:
        assert walkforward_module.validate_research_context(context) == context
    else:
        with pytest.raises(walkforward_module.WalkforwardEvaluationError):
            walkforward_module.validate_research_context(context)


def test_artifact_root_must_be_outside_every_registered_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    current_worktree = (tmp_path / "feature-worktree").resolve()
    other_worktree = (tmp_path / "main-worktree").resolve()
    monkeypatch.setattr(
        walkforward_module,
        "_registered_worktree_roots",
        lambda: (current_worktree, other_worktree),
    )

    with pytest.raises(walkforward_module.WalkforwardEvaluationError):
        walkforward_module._prepare_artifact_root(current_worktree / "batch-artifacts")
    with pytest.raises(walkforward_module.WalkforwardEvaluationError):
        walkforward_module._prepare_artifact_root(other_worktree)
    with pytest.raises(walkforward_module.WalkforwardEvaluationError):
        walkforward_module._prepare_artifact_root(other_worktree / "batch-artifacts")

    nonempty = tmp_path / "nonempty"
    nonempty.mkdir()
    (nonempty / "existing.json").write_text("{}", encoding="utf-8")
    with pytest.raises(walkforward_module.WalkforwardEvaluationError):
        walkforward_module._prepare_artifact_root(nonempty)

    fresh = walkforward_module._prepare_artifact_root(tmp_path / "fresh")
    assert fresh.is_dir()
    assert not any(fresh.iterdir())


def test_artifact_root_worktree_query_failure_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_query() -> tuple[Path, ...]:
        raise walkforward_module.WalkforwardEvaluationError("query failed")

    monkeypatch.setattr(walkforward_module, "_registered_worktree_roots", fail_query)
    with pytest.raises(walkforward_module.WalkforwardEvaluationError):
        walkforward_module._prepare_artifact_root(tmp_path / "external")


def _synthetic_report(return_pct: float) -> dict[str, object]:
    return {
        "errors": 0,
        "performance": {
            "return_pct": return_pct,
            "max_drawdown_pct": -5.0 + return_pct,
            "fills": 100,
            "turnover": 1000.0,
        },
    }


def _synthetic_shadow() -> dict[str, object]:
    return {
        "score_version": "weakest_normalized_margin_v1",
        "hysteresis": 0.1,
        "actual_preemptions": 1,
        "recommendations": {"switch": 1, "hold": 0, "indeterminate": 0, "observe_only": 0},
        "decisions": [
            {"candidate_coin": "ETH", "recommendation": "switch", "score_delta": 0.2}
        ],
    }


def test_batch_freezes_plan_before_canonical_windows_and_records_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, market_db_path, dependency_lock_path, artifact_root = _batch_inputs(tmp_path)
    runner_calls: list[dict[str, object]] = []
    shadow_calls: list[Path] = []

    def fake_run_experiment(planned: dict[str, object], **kwargs: object) -> dict[str, object]:
        runner_calls.append({"planned": planned, **kwargs})
        assert (artifact_root / "batch.planned.json").is_file()
        run_dir = Path(kwargs["run_dir"])
        (run_dir / "baseline").mkdir(parents=True, exist_ok=True)
        (run_dir / "baseline" / "report.json").write_text(
            json.dumps(_synthetic_report(1.0)), encoding="utf-8"
        )
        (run_dir / "report.json").write_text(
            json.dumps(_synthetic_report(2.0)), encoding="utf-8"
        )
        (run_dir / "baseline" / "model-usage.json").write_text("{}", encoding="utf-8")
        (run_dir / "model-usage.json").write_text("{}", encoding="utf-8")
        completed = deepcopy(planned)
        completed["status"] = "COMPLETED"
        (run_dir / "manifest.completed.json").write_text(
            json.dumps(completed), encoding="utf-8"
        )
        return completed

    def fake_shadow(
        baseline_report_path: Path, *, config_path: Path, market_db_path: Path
    ) -> dict[str, object]:
        del config_path, market_db_path
        shadow_calls.append(baseline_report_path)
        return _synthetic_shadow()

    monkeypatch.setattr(walkforward_module, "run_experiment", fake_run_experiment)
    monkeypatch.setattr(walkforward_module, "_run_shadow_audit", fake_shadow)

    completed = walkforward_module.run_batch(
        batch_id="eth-batch",
        start="2025-01-01",
        end="2025-01-21",
        window_days=10,
        research_context="CROSS_WINDOW_ROBUSTNESS",
        config_path=config_path,
        market_db_path=market_db_path,
        dependency_lock_path=dependency_lock_path,
        artifact_root=artifact_root,
        execution_profile="default_mock",
    )

    plan_path = artifact_root / "batch.planned.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["status"] == "PLANNED"
    assert plan["oos_claim"] is False
    assert [item["experiment_id"] for item in plan["windows"]] == [
        "eth-batch.w000",
        "eth-batch.w001",
    ]
    plan_projection = dict(plan)
    plan_identity = plan_projection.pop("batch_plan_identity")
    assert plan_identity == hashlib.sha256(
        canonical_json_bytes(plan_projection)
    ).hexdigest()
    assert len(runner_calls) == 2
    assert runner_calls[0]["planned"]["status"] == "PLANNED"
    assert runner_calls[0]["baseline_config_path"] == config_path.resolve()
    assert runner_calls[0]["config_path"] == config_path.resolve()
    assert runner_calls[0]["legacy_live"] is False
    assert runner_calls[0]["disable_grid"] == []
    assert runner_calls[0]["no_grid_preempt_trend"] is False
    assert runner_calls[0]["no_grid_preempt_trend_for"] == ["ETH"]
    assert runner_calls[0]["start"] == plan["windows"][0]["start"]
    assert runner_calls[0]["end"] == plan["windows"][0]["end"]
    assert [call["planned"]["experiment_id"] for call in runner_calls] == [
        "eth-batch.w000",
        "eth-batch.w001",
    ]
    assert shadow_calls == [
        artifact_root / "windows" / "000__2025-01-01__2025-01-11" / "baseline" / "report.json",
        artifact_root / "windows" / "001__2025-01-11__2025-01-21" / "baseline" / "report.json",
    ]
    assert all("output" not in str(call["run_dir"]) for call in runner_calls)

    completed_path = artifact_root / "batch.completed.json"
    assert completed_path.is_file()
    assert completed["status"] == "COMPLETED"
    assert completed["batch_plan_identity"] == plan["batch_plan_identity"]
    assert completed["window_results"]
    first_row = completed["window_results"][0]
    assert first_row["intent_identity"] == runner_calls[0]["planned"]["intent_identity"]
    assert first_row["completed_manifest_path"] == (
        "windows/000__2025-01-01__2025-01-11/manifest.completed.json"
    )
    shadow_identity = first_row["shadow_artifact_identity"]
    shadow_bytes = (artifact_root / shadow_identity["path"]).read_bytes()
    assert shadow_identity["sha256"] == hashlib.sha256(shadow_bytes).hexdigest()
    assert shadow_identity["size_bytes"] == len(shadow_bytes)
    assert completed["aggregate"]["windows"] == 2


def test_canonical_manifest_contains_frozen_eth_execution_projection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, market_db_path, dependency_lock_path, artifact_root = _batch_inputs(tmp_path)
    observed: list[dict[str, object]] = []

    def fake_run_experiment(planned: dict[str, object], **kwargs: object) -> dict[str, object]:
        observed.append({"planned": planned, **kwargs})
        run_dir = Path(kwargs["run_dir"])
        (run_dir / "baseline").mkdir(parents=True, exist_ok=True)
        (run_dir / "baseline" / "report.json").write_text(
            json.dumps(_synthetic_report(1.0)), encoding="utf-8"
        )
        (run_dir / "report.json").write_text(json.dumps(_synthetic_report(2.0)), encoding="utf-8")
        completed = deepcopy(planned)
        completed["status"] = "COMPLETED"
        return completed

    monkeypatch.setattr(walkforward_module, "run_experiment", fake_run_experiment)
    monkeypatch.setattr(walkforward_module, "_run_shadow_audit", lambda *args, **kwargs: _synthetic_shadow())
    walkforward_module.run_batch(
        batch_id="projection",
        start="2025-02-01",
        end="2025-02-11",
        window_days=10,
        research_context="DISCOVERY_REUSE",
        config_path=config_path,
        market_db_path=market_db_path,
        dependency_lock_path=dependency_lock_path,
        artifact_root=artifact_root,
        execution_profile="default_mock",
    )
    manifest = observed[0]["planned"]
    assert manifest["changed_variable"] == [
        {
            "scope": "execution",
            "locator": "no_grid_preempt_trend_for.ETH",
            "baseline_value": False,
            "experiment_value": True,
        }
    ]
    assert manifest["determinism_policy"] == {
        "mode": "DETERMINISTIC_NO_RNG",
        "ordering": "canonical",
    }
    assert manifest["seed"] is None
    assert observed[0]["execution_profile"] == "default_mock"
    assert observed[0]["start"] == "2025-02-01T00:00:00Z"
    assert observed[0]["end"] == "2025-02-11T00:00:00Z"


def test_canonical_failure_stops_later_windows_and_preserves_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, market_db_path, dependency_lock_path, artifact_root = _batch_inputs(tmp_path)
    calls: list[int] = []

    def fake_run_experiment(planned: dict[str, object], **kwargs: object) -> dict[str, object]:
        calls.append(int(planned["experiment_id"].split(".w")[1]))
        if len(calls) == 2:
            raise RuntimeError("synthetic canonical failure")
        run_dir = Path(kwargs["run_dir"])
        (run_dir / "baseline").mkdir(parents=True, exist_ok=True)
        (run_dir / "baseline" / "report.json").write_text(
            json.dumps(_synthetic_report(1.0)), encoding="utf-8"
        )
        (run_dir / "report.json").write_text(json.dumps(_synthetic_report(2.0)), encoding="utf-8")
        completed = deepcopy(planned)
        completed["status"] = "COMPLETED"
        return completed

    monkeypatch.setattr(walkforward_module, "run_experiment", fake_run_experiment)
    monkeypatch.setattr(walkforward_module, "_run_shadow_audit", lambda *args, **kwargs: _synthetic_shadow())
    with pytest.raises(RuntimeError):
        walkforward_module.run_batch(
            batch_id="stop-canonical",
            start="2025-03-01",
            end="2025-03-31",
            window_days=10,
            research_context="CROSS_WINDOW_ROBUSTNESS",
            config_path=config_path,
            market_db_path=market_db_path,
            dependency_lock_path=dependency_lock_path,
            artifact_root=artifact_root,
            execution_profile="default_mock",
        )
    assert calls == [0, 1]
    assert (artifact_root / "batch.planned.json").is_file()
    assert not (artifact_root / "batch.completed.json").exists()


def test_shadow_failure_stops_later_windows_and_preserves_canonical_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path, market_db_path, dependency_lock_path, artifact_root = _batch_inputs(tmp_path)
    runner_calls: list[int] = []

    def fake_run_experiment(planned: dict[str, object], **kwargs: object) -> dict[str, object]:
        runner_calls.append(int(planned["experiment_id"].split(".w")[1]))
        run_dir = Path(kwargs["run_dir"])
        (run_dir / "baseline").mkdir(parents=True, exist_ok=True)
        (run_dir / "baseline" / "report.json").write_text(
            json.dumps(_synthetic_report(1.0)), encoding="utf-8"
        )
        (run_dir / "report.json").write_text(json.dumps(_synthetic_report(2.0)), encoding="utf-8")
        completed = deepcopy(planned)
        completed["status"] = "COMPLETED"
        return completed

    monkeypatch.setattr(walkforward_module, "run_experiment", fake_run_experiment)
    monkeypatch.setattr(
        walkforward_module,
        "_run_shadow_audit",
        Mock(side_effect=RuntimeError("synthetic shadow failure")),
    )
    with pytest.raises(RuntimeError):
        walkforward_module.run_batch(
            batch_id="stop-shadow",
            start="2025-04-01",
            end="2025-05-01",
            window_days=10,
            research_context="DISCOVERY_REUSE",
            config_path=config_path,
            market_db_path=market_db_path,
            dependency_lock_path=dependency_lock_path,
            artifact_root=artifact_root,
            execution_profile="default_mock",
        )
    assert runner_calls == [0]
    assert (artifact_root / "batch.planned.json").is_file()
    assert not (artifact_root / "batch.completed.json").exists()
    assert (artifact_root / "windows" / "000__2025-04-01__2025-04-11").is_dir()
