"""F10: funding must follow the position's direction, not just its size.

`MockClient.accrue_funding` charged `abs(quantity) x rate`, so **both** sides paid
a positive rate. The audit's L probe: 10,000 notional at +0.01 %/8 h pays 1 on the
long *and* 1 on the short, where the usual settlement has the short receive. It
also used the configured baseline hourly rate for the whole window, ignoring the
real per-period series, which changes sign.

The legacy model is kept behind `funding_mode="legacy_absolute"` so the stored
reports stay reproducible, and it is recorded in the report either way.
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from live_trading.mock_execution import MockClient, MockExecution


def client(*, quantity: float, mid: float = 10_000.0) -> MockClient:
    instance = MockClient("BTC", 1, tick_size=1.0, maker_fee=0.0, taker_fee=0.0)
    instance.current_mid = mid
    instance.position = {"quantity": quantity, "entry_price": mid}
    return instance


HOURLY_POSITIVE = 0.0001 / 8.0  # +0.01 % per 8 h, as an hourly rate
EIGHT_HOURS = 8 * 60  # set_bar runs per simulated minute


class TestFundingDirection:
    def test_the_legacy_model_charges_both_sides(self):
        """The audit's probe, preserved: this is what the stored reports did."""
        long_client = client(quantity=1.0)
        short_client = client(quantity=-1.0)
        for _ in range(EIGHT_HOURS):  # the audit probe is an 8-hour window
            long_client.accrue_funding(HOURLY_POSITIVE, directional=False)
            short_client.accrue_funding(HOURLY_POSITIVE, directional=False)
        assert long_client.funding == pytest.approx(1.0, rel=1e-6)
        assert short_client.funding == pytest.approx(1.0, rel=1e-6), (
            "the legacy model charges the side that should be paid"
        )

    def test_directional_funding_pays_the_short_and_charges_the_long(self):
        long_client = client(quantity=1.0)
        short_client = client(quantity=-1.0)
        for _ in range(EIGHT_HOURS):  # the audit probe is an 8-hour window
            long_client.accrue_funding(HOURLY_POSITIVE, directional=True)
            short_client.accrue_funding(HOURLY_POSITIVE, directional=True)
        assert long_client.funding == pytest.approx(1.0, rel=1e-6)
        assert short_client.funding == pytest.approx(-1.0, rel=1e-6), (
            "a positive rate is a rebate for a short"
        )

    def test_a_negative_rate_reverses_both(self):
        long_client = client(quantity=2.0)
        short_client = client(quantity=-2.0)
        for _ in range(EIGHT_HOURS):  # the audit probe is an 8-hour window
            long_client.accrue_funding(-HOURLY_POSITIVE, directional=True)
            short_client.accrue_funding(-HOURLY_POSITIVE, directional=True)
        assert long_client.funding == pytest.approx(-2.0, rel=1e-6)
        assert short_client.funding == pytest.approx(2.0, rel=1e-6)

    def test_a_flat_position_accrues_nothing(self):
        flat = client(quantity=0.0)
        flat.accrue_funding(HOURLY_POSITIVE, directional=True)
        assert flat.funding == 0.0


def execution(*, mode: str) -> MockExecution:
    config = SimpleNamespace(
        capital_total_usd=1000.0,
        raw={"fees": {"maker": 0.0, "taker": 0.0, "funding_baseline_hourly": 0.0001}},
    )
    return MockExecution(config, funding_mode=mode)


class TestSeriesWiring:
    def test_an_unknown_mode_is_refused(self):
        with pytest.raises(ValueError):
            execution(mode="whatever")

    def test_the_report_can_say_which_model_ran(self):
        assert execution(mode="directional").funding_mode == "directional"
        assert execution(mode="legacy_absolute").funding_mode == "legacy_absolute"

    def test_the_real_series_is_exposed_as_an_hourly_equivalent(self):
        """Series entries are per settlement (8 h here), not per hour.

        The first version of this wiring returned the entry unchanged, and the
        replay then charged an 8-hourly rate every hour: window A's funding cost
        came out at 408.90 USD against the legacy model's 34.62, which is what
        exposed it (measured 2026-09-17).
        """
        ex = execution(mode="directional")
        index = pd.date_range("2026-01-01", periods=3, freq="8h", tz="UTC")
        ex.set_funding_series("BTC", pd.Series([0.0008, -0.0008, 0.0016], index=index))
        assert ex._funding_hourly_at("BTC", pd.Timestamp("2026-01-01 04:00", tz="UTC")) == pytest.approx(0.0001)
        assert ex._funding_hourly_at("BTC", pd.Timestamp("2026-01-01 12:00", tz="UTC")) == pytest.approx(-0.0001)
        assert ex._funding_hourly_at("BTC", pd.Timestamp("2025-12-31 23:00", tz="UTC")) == 0.0

    def test_without_a_series_the_baseline_rate_still_applies(self):
        ex = execution(mode="directional")
        assert ex._funding_hourly_at("ETH", pd.Timestamp("2026-01-01", tz="UTC")) == pytest.approx(0.0001)

    def test_the_legacy_mode_ignores_the_series(self):
        ex = execution(mode="legacy_absolute")
        index = pd.date_range("2026-01-01", periods=2, freq="8h", tz="UTC")
        ex.set_funding_series("BTC", pd.Series([-0.0005, -0.0005], index=index))
        ex.replay_time = pd.Timestamp("2026-01-01 09:00", tz="UTC")
        ex.set_bar("BTC", {"close": 100.0, "high": 100.0, "low": 100.0})
        client_state = ex.clients["BTC"]
        client_state.position = {"quantity": 1.0, "entry_price": 100.0}
        ex.set_bar("BTC", {"close": 100.0, "high": 100.0, "low": 100.0})
        expected = 1.0 * 100.0 * ex.funding_hourly / 60.0
        assert client_state.funding == pytest.approx(expected, rel=1e-6)


BAR = {"open": 10_000.0, "high": 10_000.0, "low": 10_000.0, "close": 10_000.0}


def settlement_execution(*, rates: list[float], mode: str = "directional"):
    """One coin, a real funding series whose entries are 8 hours apart."""
    ex = execution(mode=mode)
    index = pd.date_range("2026-01-01", periods=len(rates), freq="8h", tz="UTC")
    ex.set_funding_series("BTC", pd.Series(rates, index=index))
    return ex


def tick_minutes(ex, count: int, from_stamp: str) -> None:
    """Run `count` simulated minutes through `set_bar`, as the replay loop does."""
    start = pd.Timestamp(from_stamp, tz="UTC")
    for offset in range(count):
        ex.replay_time = start + pd.Timedelta(minutes=offset)
        ex.set_bar("BTC", BAR)


class TestSettlementSemantics:
    """A per-settlement rate must be charged once per settlement, in full."""

    def test_eight_hours_of_ticks_charge_one_settlement_not_eight(self):
        """The defect the measurement caught: entry charged as if it were hourly."""
        ex = settlement_execution(rates=[0.0001, 0.0001])
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, EIGHT_HOURS, "2026-01-01 00:00")
        # One settlement (at 00:00, the first entry reached on the first tick),
        # not eight hourly charges and not eight settlements.
        assert ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)

    def test_the_audit_probe_pays_the_short_and_charges_the_long(self):
        long_ex = settlement_execution(rates=[0.0001])
        long_ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(long_ex, 60, "2026-01-01 00:00")
        assert long_ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)

        short_ex = settlement_execution(rates=[0.0001])
        short_ex.clients["BTC"].position = {"quantity": -1.0, "entry_price": 10_000.0}
        tick_minutes(short_ex, 60, "2026-01-01 00:00")
        assert short_ex.clients["BTC"].funding == pytest.approx(-1.0, rel=1e-9), (
            "a positive rate is a rebate for a short"
        )

    def test_a_flat_position_owes_nothing_at_settlement(self):
        ex = settlement_execution(rates=[0.0001, 0.0001])
        tick_minutes(ex, EIGHT_HOURS + 60, "2026-01-01 00:00")
        assert ex.clients["BTC"].funding == 0.0

    def test_a_position_opened_after_a_settlement_is_not_charged_for_it(self):
        ex = settlement_execution(rates=[0.0001, 0.0001])
        # First settlement (00:00) passes flat; the position appears at 04:00.
        ex.replay_time = pd.Timestamp("2026-01-01 00:00", tz="UTC")
        ex.set_bar("BTC", BAR)
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, 60 * 8, "2026-01-01 04:00")
        # Only the 08:00 settlement is owed: 1 USD, not 2.
        assert ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)

    def test_repeated_ticks_at_the_same_minute_do_not_double_charge(self):
        ex = settlement_execution(rates=[0.0001])
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        ex.replay_time = pd.Timestamp("2026-01-01 00:00", tz="UTC")
        for _ in range(5):
            ex.set_bar("BTC", BAR)
        assert ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)

    def test_events_before_the_first_tick_are_not_charged(self):
        """The series carries the provider's 240-day warm-up."""
        ex = settlement_execution(rates=[0.0001] * 20)
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, 60, "2026-01-04 01:00")  # long after the first entries
        assert ex.clients["BTC"].funding == pytest.approx(0.0, abs=1e-12), (
            "settlements from before the run began are not this run's cash flow"
        )

    def test_an_event_exactly_at_the_first_tick_is_charged(self):
        ex = settlement_execution(rates=[0.0001])
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, 1, "2026-01-01 00:00")
        assert ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)

    def test_a_changed_series_restarts_the_settlement_tracking(self):
        ex = settlement_execution(rates=[0.0001])
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, 1, "2026-01-01 00:00")
        assert ex.clients["BTC"].funding == pytest.approx(1.0, rel=1e-9)
        index = pd.date_range("2026-01-05", periods=1, freq="8h", tz="UTC")
        ex.set_funding_series("BTC", pd.Series([0.0002], index=index))
        tick_minutes(ex, 1, "2026-01-05 00:00")
        assert ex.clients["BTC"].funding == pytest.approx(1.0 + 2.0, rel=1e-9)

    def test_without_a_series_the_baseline_rate_is_still_charged_hourly(self):
        ex = execution(mode="directional")
        ex.clients["BTC"].position = {"quantity": 1.0, "entry_price": 10_000.0}
        tick_minutes(ex, 60, "2026-01-01 00:00")
        assert ex.clients["BTC"].funding == pytest.approx(
            1.0 * 10_000.0 * ex.funding_hourly, rel=1e-6)
