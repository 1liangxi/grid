"""Validate the configuration a live process is about to trade with.

Why this exists: the configuration is authoritative (`docs/DECISIONS.md` D11).
A *typo* in it is therefore not a cosmetic problem — `margin_mode` that is not
exactly `"isolated"` silently means cross margin, an unknown top-level key
silently disables the section it was meant to configure, and an enabled but
unusable gate section used to switch protection **off** (findings §37.3, since
fixed to fail closed inside the gate itself).

Nothing here is a strategy judgement. Every check is one of:

* a value the engine reads must be present and of a usable type;
* a value used in arithmetic must be inside the range where the arithmetic means
  something (`risk_per_trade` in `(0, 0.5]`, `disaster_stop` in `(0, 0.5)`);
* a value the engine indexes or branches on must be inside its documented set
  (the three coins, the margin modes, the pool mode);
* a key that no code reads is either a typo or a leftover, and both are worth
  stopping for.

The result is a list of human-readable problems. A caller that trades must treat
a non-empty list as "refuse to start", which is what `run_live.py` does.
"""

from __future__ import annotations

from typing import Any

#: Coins the engine's pool loop indexes directly (`low_freq_tick`).
REQUIRED_COINS = ("BTC", "ETH", "SOL")
MARGIN_MODES = ("isolated", "cross")
POOL_MODES = ("single_pool_fcfs",)
#: Measured band is 1-2 (`docs/..._RANGE_TREND_DISCRIMINATOR.md` §30/§35). Above
#: 5 the venue stop sits inside the measured liquidation distance, so this is a
#: sanity rail rather than a preference.
LEVERAGE_MIN = 1
LEVERAGE_MAX = 10
FRESHNESS_KEYS = (
    "price_1m",
    "price_1h",
    "price_1d",
    "funding",
    "taker_1h",
    "dvol_daily",
)
TOP_LEVEL_KEYS = {
    "strategy_version",
    "exchange",
    "margin_mode",
    "leverage",
    "risk_budget",
    "pool",
    "fees",
    "symbols",
    "trend_leg",
    "data_sources",
    "data_freshness_seconds",
    "runtime",
    "capital",
}
SYMBOL_KEYS = {"binance_symbol", "sodex_symbol", "grid"}
GRID_KEYS = {
    "scale",
    "enabled",
    "entry",
    "levels",
    "width_clip",
    "lock_levels",
    "disaster_stop",
    "stop_cooldown_weeks",
    "stop_distance_recover",
    "early_stop",
    "slowvol_gate",
}
TREND_LEG_KEYS = {"scale", "entry_exit", "risk"}
ENTRY_EXIT_KEYS = {
    "entry_donchian",
    "exit_donchian",
    "ma_filter",
    "long_only",
}
TREND_RISK_KEYS = {"risk_per_trade", "stop_atr_mult"}
RUNTIME_KEYS = {
    "mode",
    "dry_run",
    "live_confirm",
    "tick_ms",
    "log_leg_pnl",
    "alert_on_degrated",
    "wechat_webhook",
    "dashboard_host",
    "dashboard_port",
}
CAPITAL_KEYS = {"initial_total_usd", "note"}
FEES_KEYS = {"maker", "taker", "funding_baseline_hourly"}
RISK_BUDGET_KEYS = {"liquidation_safety_fraction", "note"}
POOL_KEYS = {
    "mode",
    "grid_priority",
    "trend_forced_exit",
    "trend_forced_exit_approximation",
}


def _field(raw: Any) -> str:
    return "config" if not isinstance(raw, dict) else "section"


def _unknown_keys(raw: Any, path: str, allowed: set[str], problems: list[str]) -> None:
    if not isinstance(raw, dict):
        problems.append(f"{path}: must be an object")
        return
    for key in sorted(set(raw) - allowed):
        problems.append(
            f"{path}.{key}: no code reads this key; remove it or add it to "
            f"config_validation.py deliberately"
        )


def _number(
    raw: Any,
    path: str,
    problems: list[str],
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    maximum_exclusive: float | None = None,
    minimum_exclusive: float | None = None,
    integer: bool = False,
) -> float | None:
    value = raw
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        problems.append(f"{path}: must be a number, got {type(value).__name__}")
        return None
    if integer and float(value) != int(value):
        problems.append(f"{path}: must be a whole number, got {value!r}")
        return None
    number = float(value)
    if minimum is not None and number < minimum:
        problems.append(f"{path}: {number!r} is below the minimum {minimum!r}")
    if maximum is not None and number > maximum:
        problems.append(f"{path}: {number!r} is above the maximum {maximum!r}")
    if minimum_exclusive is not None and number <= minimum_exclusive:
        problems.append(f"{path}: {number!r} must be greater than {minimum_exclusive!r}")
    if maximum_exclusive is not None and number >= maximum_exclusive:
        problems.append(f"{path}: {number!r} must be less than {maximum_exclusive!r}")
    return number


def _string(raw: Any, path: str, problems: list[str]) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        problems.append(f"{path}: must be a non-empty string")
        return None
    return raw


def _choice(raw: Any, path: str, options: tuple[str, ...], problems: list[str]) -> None:
    if raw not in options:
        problems.append(
            f"{path}: must be one of {options}, got {raw!r} "
            f"(an unrecognised value silently changes behaviour)"
        )


def _boolean(raw: Any, path: str, problems: list[str]) -> None:
    if not isinstance(raw, bool):
        problems.append(f"{path}: must be true or false, got {type(raw).__name__}")


def validate_live_config(config: Any) -> list[str]:
    """Return every reason this configuration must not be traded, or `[]`."""
    problems: list[str] = []
    raw = getattr(config, "raw", None)
    if not isinstance(raw, dict):
        return ["config: could not be read as a JSON object"]

    _unknown_keys(raw, "config", TOP_LEVEL_KEYS, problems)

    _string(raw.get("exchange"), "exchange", problems)
    _string(raw.get("strategy_version"), "strategy_version", problems)
    _choice(raw.get("margin_mode"), "margin_mode", MARGIN_MODES, problems)
    _number(
        raw.get("leverage"),
        "leverage",
        problems,
        minimum=LEVERAGE_MIN,
        maximum=LEVERAGE_MAX,
        integer=True,
    )

    _unknown_keys(raw.get("risk_budget"), "risk_budget", RISK_BUDGET_KEYS, problems)
    risk_budget = raw.get("risk_budget") or {}
    if isinstance(risk_budget, dict):  # pragma: no branch - reported above when not
        _number(
            risk_budget.get("liquidation_safety_fraction"),
            "risk_budget.liquidation_safety_fraction",
            problems,
            minimum_exclusive=0.0,
            maximum_exclusive=1.0,
        )

    _unknown_keys(raw.get("pool"), "pool", POOL_KEYS, problems)
    pool = raw.get("pool") or {}
    if isinstance(pool, dict):  # pragma: no branch
        _choice(pool.get("mode"), "pool.mode", POOL_MODES, problems)
        _boolean(pool.get("grid_priority"), "pool.grid_priority", problems)
        _boolean(pool.get("trend_forced_exit"), "pool.trend_forced_exit", problems)

    _unknown_keys(raw.get("fees"), "fees", FEES_KEYS, problems)
    fees = raw.get("fees") or {}
    if isinstance(fees, dict):  # pragma: no branch
        for key in ("maker", "taker"):
            _number(
                fees.get(key), f"fees.{key}", problems,
                minimum=0.0, maximum_exclusive=0.01,
            )
        _number(
            fees.get("funding_baseline_hourly"), "fees.funding_baseline_hourly",
            problems, minimum_exclusive=-0.01, maximum_exclusive=0.01,
        )

    capital = raw.get("capital") or {}
    _unknown_keys(capital, "capital", CAPITAL_KEYS, problems)
    if isinstance(capital, dict):  # pragma: no branch
        _number(
            capital.get("initial_total_usd"),
            "capital.initial_total_usd",
            problems,
            minimum_exclusive=0.0,
        )

    symbols = raw.get("symbols")
    if not isinstance(symbols, dict):
        problems.append("symbols: must be an object with BTC, ETH and SOL")
        symbols = {}
    for coin in REQUIRED_COINS:
        section = symbols.get(coin)
        if not isinstance(section, dict):
            problems.append(f"symbols.{coin}: missing (the pool loop indexes it directly)")
            continue
        _unknown_keys(section, f"symbols.{coin}", SYMBOL_KEYS, problems)
        _string(section.get("sodex_symbol"), f"symbols.{coin}.sodex_symbol", problems)
        _string(section.get("binance_symbol"), f"symbols.{coin}.binance_symbol", problems)
        grid = section.get("grid")
        if not isinstance(grid, dict):
            problems.append(f"symbols.{coin}.grid: must be an object")
            continue
        _unknown_keys(grid, f"symbols.{coin}.grid", GRID_KEYS, problems)
        if "enabled" in grid:
            _boolean(grid.get("enabled"), f"symbols.{coin}.grid.enabled", problems)
        _number(
            grid.get("levels"), f"symbols.{coin}.grid.levels", problems,
            minimum=2, integer=True,
        )
        _number(
            grid.get("lock_levels"), f"symbols.{coin}.grid.lock_levels", problems,
            minimum=0, integer=True,
        )
        _number(
            grid.get("disaster_stop"), f"symbols.{coin}.grid.disaster_stop", problems,
            minimum_exclusive=0.0, maximum_exclusive=0.5,
        )
        clip = grid.get("width_clip")
        if (
            not isinstance(clip, list)
            or len(clip) != 2
            or not all(isinstance(value, (int, float)) and not isinstance(value, bool) for value in clip)
        ):
            problems.append(
                f"symbols.{coin}.grid.width_clip: must be [min, max] numbers"
            )
        elif not (0 < float(clip[0]) < float(clip[1])):
            problems.append(
                f"symbols.{coin}.grid.width_clip: must satisfy 0 < min < max"
            )
    # BTC is the only coin whose grid reads a stop cooldown.
    btc_grid = (symbols.get("BTC") or {}).get("grid") if isinstance(symbols.get("BTC"), dict) else None
    if isinstance(btc_grid, dict):
        _number(
            btc_grid.get("stop_cooldown_weeks"),
            "symbols.BTC.grid.stop_cooldown_weeks",
            problems,
            minimum=0,
            integer=True,
        )

    # The ETH gate is protection, not decoration: an enabled-but-unusable
    # section must stop the process here rather than deploy the grid ungated.
    eth_grid = (symbols.get("ETH") or {}).get("grid") if isinstance(symbols.get("ETH"), dict) else None
    if isinstance(eth_grid, dict) and "slowvol_gate" in eth_grid:
        try:
            from .signals import slowvol_gate_config

            _gate, error = slowvol_gate_config({"grid_slowvol_gate": eth_grid["slowvol_gate"]})
        except Exception as exc:  # noqa: BLE001 - an unreadable gate cannot be trusted
            problems.append(f"symbols.ETH.grid.slowvol_gate: unusable ({type(exc).__name__}: {exc})")
        else:
            if error:
                problems.append(f"symbols.ETH.grid.slowvol_gate: unusable ({error})")

    trend = raw.get("trend_leg")
    if not isinstance(trend, dict):
        problems.append("trend_leg: must be an object")
    else:
        _unknown_keys(trend, "trend_leg", TREND_LEG_KEYS, problems)
        entry_exit = trend.get("entry_exit")
        _unknown_keys(entry_exit, "trend_leg.entry_exit", ENTRY_EXIT_KEYS, problems)
        if isinstance(entry_exit, dict):
            entry = _number(
                entry_exit.get("entry_donchian"),
                "trend_leg.entry_exit.entry_donchian", problems,
                minimum=2, integer=True,
            )
            exit_ = _number(
                entry_exit.get("exit_donchian"),
                "trend_leg.entry_exit.exit_donchian", problems,
                minimum=2, integer=True,
            )
            if entry is not None and exit_ is not None and exit_ >= entry:
                problems.append(
                    "trend_leg.entry_exit: exit_donchian must be shorter than "
                    "entry_donchian (a break-out exit wider than its entry "
                    "cannot travel)"
                )
            _number(
                entry_exit.get("ma_filter"),
                "trend_leg.entry_exit.ma_filter", problems,
                minimum=2, integer=True,
            )
            _boolean(entry_exit.get("long_only"), "trend_leg.entry_exit.long_only", problems)
        risk = trend.get("risk")
        _unknown_keys(risk, "trend_leg.risk", TREND_RISK_KEYS, problems)
        if isinstance(risk, dict):
            _number(
                risk.get("risk_per_trade"), "trend_leg.risk.risk_per_trade", problems,
                minimum_exclusive=0.0, maximum=0.5,
            )
            _number(
                risk.get("stop_atr_mult"), "trend_leg.risk.stop_atr_mult", problems,
                minimum_exclusive=0.0, maximum=20.0,
            )

    freshness = raw.get("data_freshness_seconds")
    if not isinstance(freshness, dict):
        problems.append("data_freshness_seconds: must be an object")
    else:
        for key in FRESHNESS_KEYS:
            _number(
                freshness.get(key), f"data_freshness_seconds.{key}", problems,
                minimum_exclusive=0.0, integer=True,
            )

    runtime = raw.get("runtime")
    if not isinstance(runtime, dict):
        problems.append("runtime: must be an object")
    else:
        _unknown_keys(runtime, "runtime", RUNTIME_KEYS, problems)
        for key in ("dry_run", "live_confirm"):
            _boolean(runtime.get(key), f"runtime.{key}", problems)
        _number(
            runtime.get("tick_ms"), "runtime.tick_ms", problems,
            minimum_exclusive=0.0, integer=True,
        )
        _number(
            runtime.get("dashboard_port"), "runtime.dashboard_port", problems,
            minimum=0, maximum=65535, integer=True,
        )

    return problems
