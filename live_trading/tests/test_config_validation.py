"""A misconfiguration must refuse to trade, not trade differently.

The configuration is authoritative (`docs/DECISIONS.md` D11), which makes every
typo in it a trading decision nobody made. Two of those were measured rather
than imagined: `margin_mode` that is not exactly `"isolated"` silently means
cross margin, and an enabled-but-unusable gate section used to switch the ETH
gate **off** and deploy the grid ungated (findings §37.3). `validate_live_config`
turns both into a refusal to start, and `run_live.main` returns exit code 2
before it constructs anything that can connect.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from live_trading.config import LiveConfig
from live_trading.config_validation import validate_live_config


def valid_raw() -> dict:
    """A complete configuration of the shipped shape, with no real secrets."""
    return {
        "strategy_version": "test",
        "exchange": "sodex",
        "margin_mode": "isolated",
        "leverage": 1,
        "risk_budget": {"liquidation_safety_fraction": 0.5, "note": "test"},
        "pool": {
            "mode": "single_pool_fcfs",
            "grid_priority": True,
            "trend_forced_exit": True,
            "trend_forced_exit_approximation": "next_tick",
        },
        "fees": {"maker": 0.0001, "taker": 0.0004, "funding_baseline_hourly": 0.0001},
        "symbols": {
            "BTC": {
                "binance_symbol": "BTCUSDT",
                "sodex_symbol": "BTC-USDT",
                "grid": {
                    "scale": "B0",
                    "entry": {"type": "weekly"},
                    "levels": 10,
                    "width_clip": [0.02, 0.12],
                    "lock_levels": 0,
                    "disaster_stop": 0.06,
                    "stop_cooldown_weeks": 2,
                    "stop_distance_recover": 0.5,
                },
            },
            "ETH": {
                "binance_symbol": "ETHUSDT",
                "sodex_symbol": "ETH-USDT",
                "grid": {
                    "scale": "C9",
                    "entry": {"type": "causal"},
                    "levels": 10,
                    "width_clip": [0.02, 0.12],
                    "lock_levels": 0,
                    "disaster_stop": 0.06,
                    "slowvol_gate": {
                        "enabled": True,
                        "trailing": 1500,
                        "min_obs": 120,
                        "vol_window": 90,
                        "quantile": 0.6666666666666666,
                    },
                },
            },
            "SOL": {
                "binance_symbol": "SOLUSDT",
                "sodex_symbol": "SOL-USDT",
                "grid": {"enabled": False, "scale": "C7", "levels": 10,
                         "width_clip": [0.02, 0.12], "lock_levels": 0,
                         "disaster_stop": 0.06},
            },
        },
        "trend_leg": {
            "scale": "D20/D5",
            "entry_exit": {
                "entry_donchian": 20,
                "exit_donchian": 5,
                "ma_filter": 200,
                "long_only": False,
            },
            "risk": {"risk_per_trade": 0.04, "stop_atr_mult": 2.0},
        },
        "data_sources": {},
        "data_freshness_seconds": {
            "price_1m": 300,
            "price_1h": 7200,
            "price_1d": 90000,
            "funding": 28800,
            "taker_1h": 7200,
            "dvol_daily": 172800,
        },
        "runtime": {
            "mode": "low_freq",
            "dry_run": True,
            "live_confirm": False,
            "tick_ms": 15000,
            "log_leg_pnl": True,
            "alert_on_degrated": True,
            "wechat_webhook": "",
            "dashboard_host": "127.0.0.1",
            "dashboard_port": 8080,
        },
        "capital": {"initial_total_usd": 1000, "note": "test"},
    }


def config_with(**mutations) -> LiveConfig:
    raw = copy.deepcopy(valid_raw())
    for path, value in mutations.items():
        node = raw
        parts = path.split(".")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]] = value
    return LiveConfig(raw)


class TestValidConfigurations:
    def test_a_complete_configuration_has_no_problems(self):
        assert validate_live_config(config_with()) == []

    def test_an_absent_gate_section_is_valid_because_absent_means_off(self):
        raw = valid_raw()
        del raw["symbols"]["ETH"]["grid"]["slowvol_gate"]
        assert validate_live_config(LiveConfig(raw)) == []

    def test_a_configuration_that_is_not_an_object_is_refused(self):
        assert validate_live_config(LiveConfig([])) != []

    def test_the_shipped_configuration_on_this_machine_validates(self):
        """The real frozen file, when this checkout has one (CI clones do not)."""
        path = Path(__file__).resolve().parents[2] / "live_config.json"
        if not path.exists():
            pytest.skip("live_config.json is local-only and absent in this checkout")
        assert validate_live_config(LiveConfig.load(path)) == []


class TestFailClosed:
    def test_a_margin_mode_typo_is_refused_instead_of_silently_meaning_cross(self):
        problems = validate_live_config(config_with(margin_mode="Isolated"))
        assert any("margin_mode" in problem for problem in problems)

    def test_leverage_must_be_a_whole_number_in_range(self):
        for value in (0, -1, 11, 1.5, "1"):
            problems = validate_live_config(config_with(leverage=value))
            assert any(problem.startswith("leverage:") for problem in problems), value

    def test_a_missing_coin_is_refused_because_the_pool_loop_indexes_it(self):
        raw = valid_raw()
        del raw["symbols"]["SOL"]
        problems = validate_live_config(LiveConfig(raw))
        assert any("symbols.SOL" in problem for problem in problems)

    def test_an_unknown_top_level_key_is_refused(self):
        raw = valid_raw()
        raw["runtim"] = {"dry_run": True}
        problems = validate_live_config(LiveConfig(raw))
        assert any("runtim" in problem for problem in problems)

    def test_an_unknown_grid_key_is_refused(self):
        raw = valid_raw()
        raw["symbols"]["BTC"]["grid"]["srop_cooldown_weeks"] = 2
        problems = validate_live_config(LiveConfig(raw))
        assert any("srop_cooldown_weeks" in problem for problem in problems)

    def test_risk_per_trade_must_be_a_fraction(self):
        for value in (0.0, 0.75, -0.1):
            problems = validate_live_config(config_with(**{"trend_leg.risk.risk_per_trade": value}))
            assert any("risk_per_trade" in problem for problem in problems), value

    def test_disaster_stop_must_be_a_fraction(self):
        for value in (0.0, 0.6, -0.05):
            problems = validate_live_config(
                config_with(**{"symbols.ETH.grid.disaster_stop": value})
            )
            assert any("disaster_stop" in problem for problem in problems), value

    def test_an_unusable_gate_section_is_refused(self):
        problems = validate_live_config(
            config_with(**{"symbols.ETH.grid.slowvol_gate.quantile": 1.5})
        )
        assert any("slowvol_gate" in problem for problem in problems)

    def test_a_gate_that_is_not_an_object_is_refused(self):
        problems = validate_live_config(
            config_with(**{"symbols.ETH.grid.slowvol_gate": "on"})
        )
        assert any("slowvol_gate" in problem for problem in problems)

    def test_an_exit_wider_than_its_entry_is_refused(self):
        problems = validate_live_config(
            config_with(**{"trend_leg.entry_exit.exit_donchian": 30})
        )
        assert any("exit_donchian" in problem for problem in problems)

    def test_capital_must_be_positive(self):
        problems = validate_live_config(config_with(**{"capital.initial_total_usd": 0}))
        assert any("initial_total_usd" in problem for problem in problems)

    def test_a_boolean_is_not_a_number(self):
        problems = validate_live_config(config_with(leverage=True))
        assert any(problem.startswith("leverage:") for problem in problems)

    def test_a_bad_dashboard_port_is_refused(self):
        problems = validate_live_config(
            config_with(**{"runtime.dashboard_port": 70000})
        )
        assert any("dashboard_port" in problem for problem in problems)

    def test_flags_must_be_booleans(self):
        problems = validate_live_config(config_with(**{"runtime.live_confirm": "yes"}))
        assert any("live_confirm" in problem for problem in problems)

    def test_reported_problems_never_echo_configuration_values(self):
        """Messages name keys and shapes; a failure must not leak the file."""
        secret = "https://example.invalid/hook?key=SUPERSECRET"
        raw = valid_raw()
        raw["runtime"]["wechat_webhook"] = secret
        raw["runtime"]["dashboard_port"] = 70000
        rendered = json.dumps(validate_live_config(LiveConfig(raw)), ensure_ascii=False)
        assert secret not in rendered


class TestEntryPointRefusal:
    def test_run_live_refuses_an_invalid_config_before_connecting(self, tmp_path, capsys):
        from live_trading import run_live

        raw = valid_raw()
        raw["leverage"] = 0
        path = tmp_path / "bad_config.json"
        path.write_text(json.dumps(raw), encoding="utf-8")

        code = run_live.main(["--dry-run", "--run-once", "--config", str(path)])

        assert code == 2, "an invalid configuration must refuse to start"
        captured = capsys.readouterr()
        assert "config_invalid" in captured.err
        assert "leverage" in captured.err
