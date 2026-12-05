"""Recheck 2026-09-18 (R6): every backend accepts the execution contract.

`replay_engine` constructs its backend as ``EXECUTION_FACTORY(cfg,
funding_mode=...)``. When `funding_mode` was added to the plain factory only, the
stress factory was still ``lambda cfg: ...``, so *every* non-none
``--execution-stress-profile`` failed at construction with

    TypeError: main.<locals>.<lambda>() got an unexpected keyword argument 'funding_mode'

This is a CLI-to-factory contract, so the tests check the contract rather than a
single call site: both factories accept the keyword, the stress backend forwards it
to the execution layer, and the call in `main` is the one the factories are built
for.
"""

from __future__ import annotations

import pathlib
from types import SimpleNamespace

import pytest

from live_trading.execution_comparison import ComparisonMockExecution
from live_trading.execution_stress import StressComparisonMockExecution
from live_trading.mock_execution import MockExecution
from live_trading.replay_engine import (
    execution_factory_for_profile,
    stress_execution_factory,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]


def config() -> SimpleNamespace:
    return SimpleNamespace(
        capital_total_usd=400.0,
        raw={"fees": {"maker": 0.0002, "taker": 0.0005, "funding_baseline_hourly": 0.0001}},
    )


class TestFactoryContract:
    def test_the_plain_factory_accepts_the_keyword(self):
        factory = execution_factory_for_profile("legacy_mock_compatible")
        execution = factory(config(), funding_mode="legacy_absolute")

        assert isinstance(execution, MockExecution)
        assert execution.funding_mode == "legacy_absolute"

    def test_the_stress_factory_accepts_and_forwards_the_keyword(self):
        factory = stress_execution_factory("moderate_combined")
        execution = factory(config(), funding_mode="legacy_absolute")

        assert isinstance(execution, StressComparisonMockExecution)
        assert isinstance(execution, ComparisonMockExecution)
        assert execution.funding_mode == "legacy_absolute", (
            "the stress backend must run the same funding model as the runs it "
            "is compared with, not the default"
        )

    def test_the_stress_factory_still_refuses_none_and_unknown_profiles(self):
        with pytest.raises(ValueError):
            stress_execution_factory("none")(config())
        with pytest.raises(ValueError):
            stress_execution_factory("not_a_profile")(config())

    def test_the_default_keyword_matches_the_replay_default(self):
        execution = stress_execution_factory("moderate_combined")(config())
        assert execution.funding_mode == "directional"

    def test_main_constructs_the_backend_the_way_the_factories_expect(self):
        """The call site is the contract these factories are written against."""
        source = (ROOT / "live_trading" / "replay_engine.py").read_text(
            encoding="utf-8")
        assert "EXECUTION_FACTORY(cfg, funding_mode=args.funding_mode)" in source
        assert "EXECUTION_FACTORY = stress_execution_factory(" in source, (
            "the stress branch must build a factory with the shared signature"
        )
