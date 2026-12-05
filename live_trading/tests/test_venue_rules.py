"""Sizing an account from the venue's own minimums, not from leverage.

The grid splits its notional across levels, so the binding constraint is *per
level*. Every number in these tests comes from the venue metadata, and the tests
hold three things that matter operationally:

* the required capital is computed at the **configured** leverage, and the
  leverage-1 number is reported beside it, because the tempting fix for "it does
  not fit" is the one §35 measured as loading the drawdown leg;
* a grid level smaller than the market minimum quantity is flagged: the flatten
  and stop paths use reduce-only market orders, so such inventory could not be
  closed in one order;
* a missing venue read is never reported as sufficient.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from live_trading.config import LiveConfig
from live_trading.venue_rules import coin_requirement, symbol_rules_report


def config(*, capital=1000.0, leverage=1, levels=10, eth_levels=None, enabled=None) -> LiveConfig:
    def section(coin_levels, *, on=None):
        grid = {"levels": coin_levels}
        if on is not None:
            grid["enabled"] = on
        return {"sodex_symbol": f"{coin_levels}", "grid": grid}

    symbols = {
        "BTC": {"sodex_symbol": "BTC-USDT", "grid": {"levels": levels}},
        "ETH": {"sodex_symbol": "ETH-USDT", "grid": {"levels": eth_levels or levels}},
        "SOL": {"sodex_symbol": "SOL-USDT", "grid": {"levels": levels, "enabled": enabled if enabled is not None else False}},
    }
    return LiveConfig(
        {
            "capital": {"initial_total_usd": capital},
            "leverage": leverage,
            "symbols": symbols,
        }
    )


def execution(*, eth=None, btc=None) -> SimpleNamespace:
    def state(info):
        return SimpleNamespace(symbol_info=info)

    return SimpleNamespace(
        states={
            "BTC": state(btc if btc is not None else {"minNotional": "5", "minQuantity": "0.001", "stepSize": "0.001", "tickSize": "0.1", "lastTradePrice": "60000"}),
            "ETH": state(eth if eth is not None else {"minNotional": "5", "minQuantity": "0.001", "stepSize": "0.001", "tickSize": "0.01", "lastTradePrice": "3000"}),
            "SOL": state({"minNotional": "5", "minQuantity": "0.01", "stepSize": "0.01", "tickSize": "0.001", "lastTradePrice": "150"}),
        }
    )


class TestRequiredCapital:
    def test_the_requirement_is_per_level_not_in_total(self):
        """1000 USDT over 10 levels is 100 per level, so a 5 USDT minimum is met."""
        report = symbol_rules_report(config(capital=1000.0), execution(), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["per_level_notional"] == pytest.approx(100.0)
        assert eth["required_capital_usd"] == pytest.approx(50.0)
        assert eth["sufficient"] is True
        assert eth["binding"] == "min_notional"

    def test_a_capital_below_the_requirement_is_reported_as_insufficient(self):
        report = symbol_rules_report(config(capital=30.0), execution(), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["sufficient"] is False
        assert report["sufficient"] is False
        assert eth["per_level_notional"] == pytest.approx(3.0)

    def test_the_requirement_scales_the_other_way_with_leverage(self):
        """Higher leverage needs less capital, which is exactly why it is not a fix."""
        report = symbol_rules_report(config(capital=30.0, leverage=3), execution(), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["required_capital_usd"] == pytest.approx(50.0 / 3.0)
        assert eth["sufficient"] is True
        assert eth["required_capital_at_leverage_1"] == pytest.approx(50.0)
        assert any("leverage" in warning for warning in eth["warnings"])

    def test_a_quantity_minimum_can_bind_instead_of_the_notional(self):
        """A 1 ETH minimum at 3000 makes quantity, not notional, the constraint."""
        info = {"minNotional": "5", "minQuantity": "1", "stepSize": "0.001", "tickSize": "0.01", "lastTradePrice": "3000"}
        report = symbol_rules_report(config(capital=1000.0), execution(eth=info), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["binding"] == "min_quantity"
        assert eth["required_capital_usd"] == pytest.approx(30000.0)
        assert eth["sufficient"] is False

    def test_the_levels_of_one_coin_do_not_apply_to_another(self):
        report = symbol_rules_report(
            config(capital=1000.0, levels=10, eth_levels=20), execution(), enabled_only=False
        )
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["levels"] == 20
        assert eth["per_level_notional"] == pytest.approx(50.0)
        assert eth["required_capital_usd"] == pytest.approx(100.0)


class TestWarnings:
    def test_a_level_below_the_market_minimum_is_flagged_because_flatten_uses_market_orders(self):
        info = {
            "minNotional": "5",
            "minQuantity": "0.001",
            "marketMinQuantity": "0.5",
            "stepSize": "0.001",
            "tickSize": "0.01",
            "lastTradePrice": "3000",
        }
        report = symbol_rules_report(config(capital=1000.0), execution(eth=info), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert any("flattened in one market order" in warning for warning in eth["warnings"])

    def test_a_disabled_coin_can_be_left_out(self):
        report = symbol_rules_report(config(), execution(), enabled_only=True)
        coins = {coin["coin"] for coin in report["coins"]}
        assert "SOL" not in coins, "a disabled grid must not make the account look too small"
        assert {"BTC", "ETH"} <= coins

    def test_a_missing_reference_price_says_the_size_check_could_not_be_made(self):
        info = {"minNotional": "5", "minQuantity": "0.001"}
        report = symbol_rules_report(config(), execution(eth=info), enabled_only=False)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert any("reference price" in warning for warning in eth["warnings"])
        assert eth["per_level_quantity"] is None

    def test_a_price_can_be_supplied_when_the_metadata_has_none(self):
        info = {"minNotional": "5", "minQuantity": "0.001"}
        report = symbol_rules_report(
            config(), execution(eth=info), reference_prices={"ETH": 2500.0}, enabled_only=False
        )
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["reference_price"] == pytest.approx(2500.0)
        assert eth["per_level_quantity"] == pytest.approx(100.0 / 2500.0)


class TestFailClosed:
    def test_no_connection_means_unknown_rules_and_not_sufficient(self):
        report = symbol_rules_report(config(), execution=None, enabled_only=False)
        assert report["sufficient"] is False
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["min_notional"] == 0.0
        assert eth["sufficient"] is False
        assert any("connect first" in warning for warning in eth["warnings"])

    def test_zero_capital_is_not_sufficient(self):
        report = symbol_rules_report(config(capital=0.0), execution(), enabled_only=False)
        assert report["sufficient"] is False

    def test_a_coin_without_venue_metadata_is_flagged(self):
        report = symbol_rules_report(config(), SimpleNamespace(states={}), enabled_only=False)
        assert report["sufficient"] is False
        assert all(
            any("no venue metadata" in warning for warning in coin["warnings"])
            for coin in report["coins"]
        )


class TestCoinRequirement:
    def test_garbage_venue_numbers_do_not_raise(self):
        requirement = coin_requirement(
            "ETH",
            {"sodex_symbol": "ETH-USDT", "grid": {"levels": 10}},
            {"minNotional": "not-a-number", "minQuantity": None, "stepSize": "x"},
            capital_usd=100.0,
            leverage=1,
        )
        assert requirement.min_notional == 0.0
        assert requirement.sufficient is True, "no reported minimum cannot make an account too small"

    def test_unread_venue_metadata_is_insufficient_not_unknown_but_fine(self):
        requirement = coin_requirement(
            "ETH", {"sodex_symbol": "ETH-USDT", "grid": {"levels": 10}}, {},
            capital_usd=100.0, leverage=1, venue_metadata_known=False,
        )
        assert requirement.sufficient is False
        assert any("never read" in warning for warning in requirement.warnings)

    def test_a_missing_levels_key_falls_back_to_the_documented_default(self):
        requirement = coin_requirement(
            "ETH", {"sodex_symbol": "ETH-USDT", "grid": {}}, {"minNotional": "5"},
            capital_usd=100.0, leverage=1,
        )
        assert requirement.levels == 10


class FakeLayer:
    """The smallest thing `--symbols` needs, and it records every write."""

    writes: list = []

    def __init__(self, config):
        self.config = config
        self.clients = {
            coin: SimpleNamespace(get_ticker=lambda coin=coin: {"mid": 3000.0 if coin == "ETH" else 60000.0})
            for coin in ("BTC", "ETH", "SOL")
        }
        self.states: dict[str, SimpleNamespace] = {}
        FakeLayer.writes = []

    def connect(self, set_leverage: bool = False) -> None:
        assert set_leverage is False, "the read-only command must never set leverage"
        info = {
            "minNotional": "5",
            "minQuantity": "0.001",
            "stepSize": "0.001",
            "tickSize": "0.01",
        }
        self.states = {coin: SimpleNamespace(symbol_info=dict(info)) for coin in self.clients}

    def place_orders(self, *args, **kwargs):  # pragma: no cover - must never be called
        FakeLayer.writes.append((args, kwargs))
        raise AssertionError("--symbols must not place orders")


def write_config(tmp_path, *, capital):
    """A complete configuration (the validator runs first) with one number changed."""
    from live_trading.tests.test_config_validation import valid_raw

    complete = copy.deepcopy(valid_raw())
    complete["capital"]["initial_total_usd"] = capital
    complete["leverage"] = 1
    path = tmp_path / "live_config.json"
    path.write_text(json.dumps(complete), encoding="utf-8")
    return path


class TestSymbolsCommand:
    def test_it_reports_the_requirement_and_places_nothing(self, tmp_path, monkeypatch, capsys):
        from live_trading import run_live

        monkeypatch.setattr(run_live, "SodexExecutionLayer", FakeLayer)
        path = write_config(tmp_path, capital=1000)

        code = run_live.main(["--symbols", "--config", str(path)])

        assert code == 0
        report = json.loads(capsys.readouterr().out)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["per_level_notional"] == pytest.approx(100.0)
        assert eth["required_capital_usd"] == pytest.approx(50.0)
        assert report["sufficient"] is True
        assert FakeLayer.writes == []

    def test_an_account_below_the_minimum_exits_with_its_own_code(self, tmp_path, monkeypatch, capsys):
        from live_trading import run_live

        monkeypatch.setattr(run_live, "SodexExecutionLayer", FakeLayer)
        path = write_config(tmp_path, capital=20)

        code = run_live.main(["--symbols", "--config", str(path)])

        assert code == 3, "too small is a different answer from a failed read"
        report = json.loads(capsys.readouterr().out)
        assert report["sufficient"] is False
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["required_capital_usd"] == pytest.approx(50.0)

    def test_a_high_priced_coin_can_be_bound_by_the_quantity_minimum(self, tmp_path, monkeypatch, capsys):
        """0.001 BTC at 60000 is 60 USDT per level, so 10 levels need 600 USDT.

        This is the case that makes the command worth having: the notional
        minimum (5 USDT) says 50 USDT is enough, the quantity minimum says 600,
        and only the venue's own numbers can settle it.
        """
        from live_trading import run_live

        monkeypatch.setattr(run_live, "SodexExecutionLayer", FakeLayer)
        path = write_config(tmp_path, capital=1000)

        run_live.main(["--symbols", "--config", str(path)])

        report = json.loads(capsys.readouterr().out)
        btc = next(coin for coin in report["coins"] if coin["coin"] == "BTC")
        assert btc["binding"] == "min_quantity"
        assert btc["required_capital_usd"] == pytest.approx(600.0)
        assert btc["per_level_quantity"] == pytest.approx(100.0 / 60000.0)
        eth = next(coin for coin in report["coins"] if coin["coin"] == "ETH")
        assert eth["binding"] == "min_notional"
        assert eth["required_capital_usd"] == pytest.approx(50.0)

    def test_it_cannot_be_combined_with_a_trading_mode(self, tmp_path, capsys):
        from live_trading import run_live

        path = write_config(tmp_path, capital=1000)
        with pytest.raises(SystemExit) as excinfo:
            run_live.main(["--symbols", "--live", "--config", str(path)])
        assert excinfo.value.code == 2
        assert "只读" in capsys.readouterr().err

    def test_an_invalid_configuration_still_refuses_before_the_read(self, tmp_path, capsys):
        import json as jsonlib

        from live_trading import run_live

        path = write_config(tmp_path, capital=1000)
        raw = jsonlib.loads(path.read_text(encoding="utf-8"))
        raw["leverage"] = 0
        path.write_text(jsonlib.dumps(raw), encoding="utf-8")

        assert run_live.main(["--symbols", "--config", str(path)]) == 2
        assert "config_invalid" in capsys.readouterr().err
