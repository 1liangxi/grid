"""Tests for the range-weekly strategy additions (D4 detector, weekly cadence,
cooldown/distance recovery, weekly grid builder)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from ..config import Config, _load_dotenv, load_config
from ..grid import build_range_weekly_grid
from ..risk import compute_d4_signal, distance_recovered, in_stop_cooldown
from ..state import default_state
from ..bot import WeekendGridBot, next_monday_after, weekly_boundaries
from ..bot import CN_TZ


def make_klines(prices: list[float], spread: float = 0.001) -> list[dict]:
    klines = []
    # deterministic reference: bars end at Sunday 23:00 CN before 2024-01-01
    # (Monday), so the prior complete week + day before are always covered
    monday_ref = datetime(2024, 1, 1, 0, 0, tzinfo=CN_TZ)
    last_bar_ms = int((monday_ref - timedelta(hours=1)).timestamp() * 1000)
    for i, p in enumerate(prices):
        klines.append(
            {
                "open_time_ms": last_bar_ms - (len(prices) - 1 - i) * 3_600_000,
                "open": p,
                "high": p * (1 + spread),
                "low": p * (1 - spread),
                "close": p,
            }
        )
    return klines


def test_compute_d4_signal_insufficient() -> None:
    klines = make_klines([100.0] * 72)
    assert compute_d4_signal(klines) is None


def test_compute_d4_signal_flat_range_deploys() -> None:
    prices = [100.0 + (i % 5) * 0.5 for i in range(300)]
    sig = compute_d4_signal(make_klines(prices), 0.005, 0.10, 0.45)
    assert sig is not None
    assert sig["deploy"] is True
    assert 0.0 < sig["rng72"] < 0.10
    assert sig["pw_er"] < 0.45


def test_compute_d4_signal_trend_skips() -> None:
    prices = [100.0 + i * 0.2 for i in range(300)]
    sig = compute_d4_signal(make_klines(prices), 0.01, 0.10, 0.45)
    assert sig is not None
    assert sig["deploy"] is False
    assert sig["pw_er"] > 0.45


def test_weekly_boundaries_monday() -> None:
    now = datetime(2026, 8, 10, 0, 0, tzinfo=CN_TZ)  # Monday 00:00
    start, end = weekly_boundaries(now)
    assert start == now
    assert end == now + timedelta(days=7)


def test_weekly_boundaries_midweek() -> None:
    now = datetime(2026, 8, 12, 15, 30, tzinfo=CN_TZ)  # Wednesday
    start, end = weekly_boundaries(now)
    assert start.weekday() == 0 and start.hour == 0
    assert start <= now < end
    assert (end - start) == timedelta(days=7)


def test_next_monday_after() -> None:
    now = datetime(2026, 8, 12, 15, 30, tzinfo=CN_TZ)
    monday = next_monday_after(now)
    assert monday.weekday() == 0 and monday.hour == 0
    assert monday > now
    # exactly Monday 00:00 -> the following Monday
    m0 = datetime(2026, 8, 10, 0, 0, tzinfo=CN_TZ)
    assert next_monday_after(m0) == m0 + timedelta(days=7)


def test_cooldown_and_distance() -> None:
    assert in_stop_cooldown(1_000, 2_000) is True
    assert in_stop_cooldown(3_000, 2_000) is False
    assert in_stop_cooldown(1_000, 0) is False
    assert distance_recovered(105_000, 100_000, 0.05) is True
    assert distance_recovered(102_000, 100_000, 0.05) is False
    assert distance_recovered(95_000, 100_000, 0.05) is True
    assert distance_recovered(100_000, 0, 0.05) is True


def test_build_range_weekly_grid() -> None:
    g = build_range_weekly_grid(100_000.0, 0.04, 10)
    assert g.count == 10
    assert len(g.levels) == 10
    assert abs(g.levels[-1] - g.levels[0]) / 100_000.0 == pytest.approx(0.04, abs=0.001)
    mid = (g.levels[0] + g.levels[-1]) / 2
    assert abs(mid - 100_000) / 100_000.0 < 0.001


def test_config_range_weekly_validation(tmp_path, monkeypatch) -> None:
    env = tmp_path / ".env"
    env.write_text("SODEX_PRIVATE_KEY=0x01\nSODEX_ACCOUNT_ID=1\n", encoding="utf-8")
    monkeypatch.setenv("GRID_MODE", "range_weekly")
    monkeypatch.setenv("GRID_LEVELS", "10")
    cfg = load_config(env)
    assert cfg.grid_mode == "range_weekly"
    assert cfg.grid_levels == 10
    assert cfg.detector_rng72_lo == 0.03
    assert cfg.detector_rng72_hi == 0.06
    assert cfg.detector_pw_er_thr == 0.45
    assert cfg.stop_cooldown_weeks == 1
    assert cfg.validate() == []


def test_settings_env_keeps_legal_strategy_setting(tmp_path, monkeypatch) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text("GRID_MODE=range_weekly\nGRID_LEVELS=10\n", encoding="utf-8")
    monkeypatch.delenv("GRID_MODE", raising=False)
    monkeypatch.delenv("GRID_LEVELS", raising=False)

    _load_dotenv(settings, override=True, reject_secrets=True)

    assert os.environ["GRID_MODE"] == "range_weekly"
    assert os.environ["GRID_LEVELS"] == "10"


def test_settings_env_rejects_private_key_atomically(tmp_path, monkeypatch) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text(
        "GRID_LEVELS=10\nSODEX_PRIVATE_KEY=test-private-key\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GRID_LEVELS", raising=False)
    monkeypatch.delenv("SODEX_PRIVATE_KEY", raising=False)

    with pytest.raises(ValueError, match="^SODEX_PRIVATE_KEY is not allowed in settings\\.env; use \\.env$"):
        _load_dotenv(settings, override=True, reject_secrets=True)
    assert "GRID_LEVELS" not in os.environ
    assert "SODEX_PRIVATE_KEY" not in os.environ


@pytest.mark.parametrize(
    "key",
    [
        "BINANCE_API_KEY",
        "SERVICE_TOKEN",
        "CLIENT_SECRET",
        "PROXY_PASSWORD",
        "SODEX_PRIVATE_KEY",
        "WECHAT_WEBHOOK",
    ],
)
def test_settings_env_rejects_generic_secret_keys(tmp_path, key) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text(f"{key}=test-secret-value\n", encoding="utf-8")

    with pytest.raises(ValueError, match=rf"^{key} is not allowed in settings\.env; use \.env$") as exc_info:
        _load_dotenv(settings, override=True, reject_secrets=True)
    assert "test-secret-value" not in str(exc_info.value)


def test_settings_env_allows_api_key_header(tmp_path, monkeypatch) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text("SODEX_API_KEY_HEADER=X-SODEX-API-KEY\n", encoding="utf-8")
    monkeypatch.delenv("SODEX_API_KEY_HEADER", raising=False)

    _load_dotenv(settings, override=True, reject_secrets=True)

    assert os.environ["SODEX_API_KEY_HEADER"] == "X-SODEX-API-KEY"


def test_settings_env_rejects_credential_bearing_proxy_url(tmp_path) -> None:
    settings = tmp_path / "settings.env"
    settings.write_text(
        "SODEX_PROXY_URL=socks5://user:pass@example.invalid:1080\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="^SODEX_PROXY_URL is not allowed in settings\\.env; use \\.env$") as exc_info:
        _load_dotenv(settings, override=True, reject_secrets=True)
    assert "socks5://user:pass@example.invalid:1080" not in str(exc_info.value)


def test_dotenv_still_loads_private_key(tmp_path, monkeypatch) -> None:
    env = tmp_path / ".env"
    env.write_text("SODEX_PRIVATE_KEY=test-private-key\n", encoding="utf-8")
    monkeypatch.delenv("SODEX_PRIVATE_KEY", raising=False)

    _load_dotenv(env)

    assert os.environ["SODEX_PRIVATE_KEY"] == "test-private-key"


def test_state_has_weekly_fields() -> None:
    s = default_state()
    assert "weekly_decision" in s
    assert "cooldown_until_ms" in s
    assert "stop_week_close" in s


class _FakeClient:
    """Minimal client stub for the range_weekly dry-run deploy path."""

    def __init__(self, prices: list[float]):
        self._prices = prices
        self._mid = prices[-1]

    def fetch_closed_klines(self, interval: str, limit: int) -> list[dict]:
        if interval == "1h":
            return [
                {
                    "open_time_ms": 1_700_000_000_000 + i * 3_600_000,
                    "open": p,
                    "high": p * 1.001,
                    "low": p * 0.999,
                    "close": p,
                }
                for i, p in enumerate(self._prices)  # full history for prior-week ER
            ]
        return [{"open_time_ms": 1, "open": self._mid, "high": self._mid, "low": self._mid, "close": self._mid}]

    def get_ticker(self) -> dict:
        return {"mid": self._mid, "last": self._mid}

    def available_balance(self) -> float:
        return 10_000.0

    def position_info(self, symbol_id: int) -> dict | None:
        return None

    def get_open_orders(self):
        return []

    def _unwrap_list(self, payload):
        return payload or []

    def normalize_order(self, o):
        return o


def _make_bot(**overrides) -> WeekendGridBot:
    cfg = SimpleNamespace(
        grid_mode="range_weekly",
        dry_run=True,
        grid_levels=10,
        grid_notional=10_000.0,
        range_width_min=0.02,
        range_width_max=0.06,
        detector_rng72_lo=0.03,
        detector_rng72_hi=0.06,
        detector_pw_er_thr=0.45,
        stop_cooldown_weeks=1,
        stop_dist_recover=0.05,
        grid_side="neutral",
        skip_band=0.25,
        maker_fee=0.0001,
        taker_fee=0.0004,
        lock_levels=6,
        min_margin_factor=1.1,
        margin_reserve_levels=2,
        symbol="BTC-USD",
        fill_missing=0,
        fill_offset=10,
        weekly_eval_day=0,
        weekly_eval_hour=0,
        **overrides,
    )
    bot = WeekendGridBot.__new__(WeekendGridBot)
    bot.cfg = cfg
    bot.state = default_state()
    bot.store = SimpleNamespace(save=lambda s=None: None)
    bot.events = SimpleNamespace(append=lambda *a, **k: None)
    bot.notifier = SimpleNamespace(send=lambda *a, **k: None)
    bot.session_start = datetime(2026, 8, 10, 0, 0, tzinfo=CN_TZ)
    bot.session_end = bot.session_start + timedelta(days=7)
    bot.phase = "idle"
    return bot


def test_deploy_range_weekly_deploys_10_levels() -> None:
    # flat range prices -> detector passes -> 10 levels seeded
    prices = [100_000.0 + (i % 5) * 1000.0 for i in range(400)]
    bot = _make_bot()
    bot.client = _FakeClient(prices)
    bot.symbol_info = {}
    bot.deploy()
    assert bot.phase == "active"
    assert bot.state["weekly_decision"] == "deploy"
    assert len(bot.state["levels"]) == 10
    width = (bot.state["upper"] - bot.state["lower"]) / bot.state["anchor_mid"]
    assert 0.02 <= width <= 0.06


def test_deploy_range_weekly_trend_skips() -> None:
    prices = [100_000.0 + i * 500.0 for i in range(200)]
    bot = _make_bot()
    bot.client = _FakeClient(prices)
    bot.symbol_info = {}
    bot.deploy()
    assert bot.phase == "skipped"
    assert bot.state["weekly_decision"] == "skip_detector"
    assert not bot.state["levels"]


def test_deploy_range_weekly_cooldown_skips() -> None:
    prices = [100_000.0 + (i % 5) * 300.0 for i in range(200)]
    bot = _make_bot()
    bot.state["cooldown_until_ms"] = int(
        (datetime.now(CN_TZ) + timedelta(days=3)).timestamp() * 1000
    )
    bot.client = _FakeClient(prices)
    bot.symbol_info = {}
    bot.deploy()
    assert bot.phase == "skipped"
    assert bot.state["weekly_decision"] == "skip_cooldown"


def test_deploy_range_weekly_distance_not_recovered() -> None:
    prices = [100_000.0 + (i % 5) * 300.0 for i in range(200)]
    bot = _make_bot()
    bot.state["stop_week_close"] = 100_000.0  # current price ~101k -> 1% < 5%
    bot.client = _FakeClient(prices)
    bot.symbol_info = {}
    bot.deploy()
    assert bot.phase == "skipped"
    assert bot.state["weekly_decision"] == "skip_distance"


def test_flatten_session_preserves_cooldown_state() -> None:
    """After week-end flatten, cooldown/stop fields must survive the reset."""
    bot = _make_bot()
    bot.state["cooldown_until_ms"] = 1_234_567_890_000
    bot.state["stop_week_close"] = 100_000.0
    bot.state["weekly_decision"] = "deploy"
    bot.client = _FakeClient([100_000.0] * 100)
    bot.symbol_id = 0
    bot.notifier = SimpleNamespace(send=lambda *a, **k: None, session_end=lambda *a, **k: None)
    bot.ledger = SimpleNamespace(add=lambda *a, **k: None)
    bot.events = SimpleNamespace(append=lambda *a, **k: None)
    bot.store = SimpleNamespace(save=lambda s=None: None)
    bot.session_end = bot.session_start + timedelta(days=7)
    bot.flatten_session()
    assert bot.phase == "done"
    assert bot.state["cooldown_until_ms"] == 1_234_567_890_000
    assert bot.state["stop_week_close"] == 100_000.0
