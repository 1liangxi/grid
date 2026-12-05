"""Live data freshness guard and snapshot fetcher."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import requests

from .slowvol_gate import required_daily_bars


FAPI = "https://fapi.binance.com"
DVOL_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
# Binance fapi caps `limit` at 1500, so this is the longest history one call returns; the gate paginates on
# top of it (`daily_klines_for_gate`) because the rule needs more than 1500 prices.
SLOWVOL_GATE_DAILY_BARS = 1500
# Hourly bars for the ETH semantic-history backfill: the cached session grid can be up to ~60 days behind,
# and one session's features need the 72-hour channel that ends an hour before its start.
ETH_SEMANTIC_HOURLY_BARS = 1500


def _klines_frame(raw: Any) -> pd.DataFrame:
    """Binance kline arrays to a frame, in one place so every fetch parses identically."""
    rows = []
    for k in raw or []:
        rows.append(
            {
                "ts_utc": _ms_to_dt(int(k[0])),
                "close_time": _ms_to_dt(int(k[6])),
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5]),
                "quote_volume": float(k[7]),
                "taker_buy_volume": float(k[9]),
                "taker_buy_quote_volume": float(k[10]),
            }
        )
    return pd.DataFrame(rows)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ms_to_dt(ms: int) -> datetime:
    return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)


@dataclass
class DataStatus:
    status: str = "OK"
    stale: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "stale": self.stale,
            "missing": self.missing,
        }


class LiveDataGuard:
    """Fetch live data needed by the frozen strategy and check freshness."""

    def __init__(self, config: dict[str, Any], timeout: float = 20.0):
        self.config = config
        self.freshness = config.get("data_freshness_seconds", {})
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "live-grid-bot/0.1"})

    def _get_json(self, url: str, params: dict[str, Any] | None = None) -> Any:
        resp = self.session.get(url, params=params, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def fetch_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 500,
        *,
        end_time_ms: int | None = None,
    ) -> pd.DataFrame:
        # Binance fapi klines limit max is 1500 for ALL intervals (1m included);
        # requesting more returns HTTP 400, which broke trend risk checks.
        limit = min(limit, 1500)
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": limit}
        if end_time_ms is not None:
            params["endTime"] = int(end_time_ms)
        raw = self._get_json(f"{FAPI}/fapi/v1/klines", params)
        return _klines_frame(raw)

    def fetch_klines_paginated(
        self,
        symbol: str,
        interval: str,
        *,
        needed: int,
        page: int = 1500,
        max_pages: int = 12,
        end_time_ms: int | None = None,
    ) -> pd.DataFrame:
        """Fetch at least `needed` bars, walking backwards with `endTime`.

        `fetch_klines` caps `limit` at 1500, so any requirement deeper than that
        needs pagination or it silently arrives short. Two callers need this: the
        deployable gate (audit finding, 2026-09-16) and the ETH semantic rebuild,
        which must reach back to the earliest session the frozen cache is missing
        -- months, once the cache has been frozen for a while (audit finding F08,
        2026-09-17).
        """
        wanted = max(0, int(needed))
        page = min(int(page), 1500)
        frames: list[pd.DataFrame] = []
        collected = 0
        cursor = end_time_ms
        for _ in range(max(1, int(max_pages))):
            frame = self.fetch_klines(symbol, interval, page, end_time_ms=cursor)
            if frame.empty:
                break
            frames.append(frame)
            collected += len(frame)
            if collected >= wanted or len(frame) < page:
                break
            cursor = int(frame["ts_utc"].iloc[0].timestamp() * 1000) - 1
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        out = out.drop_duplicates(subset="ts_utc", keep="first").sort_values("ts_utc")
        return out.reset_index(drop=True)

    def daily_klines_for_gate(self, symbol: str, *, needed: int | None = None) -> pd.DataFrame:
        """Daily klines deep enough for the gate's trailing volatility window, paginated.

        `fetch_klines` caps `limit` at 1500, and the rule needs `trailing + vol_window + 1` PRICES to produce
        `trailing` volatility observations. A single capped call therefore leaves the window short by
        `vol_window` and silently changes the percentile (audit finding, 2026-09-16: 1,408 observations
        against 1,499, and 4 of 927 checkpoints took a different decision). This walks back with `endTime`
        until it has enough, so live and replay compute the rule over the same number of observations.

        The source difference from the replay is recorded in the findings document: the measured CSV used the
        local market DB's daily candles for BOTH markets with perp preferred (spot reaches 2017-08), while
        this returns perp only (from 2019-01-01). With enough depth that no longer matters for any live
        decision -- the trailing window reaches only ~4.4 years back, where the merged source is perp too.
        """
        wanted = int(needed if needed is not None else required_daily_bars())
        frames: list[pd.DataFrame] = []
        collected = 0
        end_time_ms: int | None = None
        for _ in range(6):  # 6 x 1500 days is far more than any trailing window here
            frame = self.fetch_klines(symbol, "1d", SLOWVOL_GATE_DAILY_BARS, end_time_ms=end_time_ms)
            if frame.empty:
                break
            frames.append(frame)
            collected += len(frame)
            if collected >= wanted or len(frame) < SLOWVOL_GATE_DAILY_BARS:
                break
            end_time_ms = int(frame["ts_utc"].iloc[0].timestamp() * 1000) - 1
        if not frames:
            return pd.DataFrame()
        out = pd.concat(frames, ignore_index=True)
        out = out.drop_duplicates(subset="ts_utc", keep="first").sort_values("ts_utc")
        return out.reset_index(drop=True)

    def fetch_closed_klines(self,
        symbol: str,
        interval: str,
        limit: int = 500,
        before: datetime | None = None,
    ) -> pd.DataFrame:
        """Fetch klines and return only bars whose close_time is <= before."""
        df = self.fetch_klines(symbol, interval, limit)
        if before is None:
            before = _utcnow()
        return df[df["close_time"] <= before].reset_index(drop=True)

    def fetch_funding(self, symbol: str, limit: int = 200) -> pd.Series:
        raw = self._get_json(
            f"{FAPI}/fapi/v1/fundingRate",
            {"symbol": symbol, "limit": limit},
        )
        idx = [_ms_to_dt(int(x["fundingTime"])) for x in raw]
        vals = [float(x["fundingRate"]) for x in raw]
        return pd.Series(vals, index=pd.DatetimeIndex(idx), name="funding_rate")

    def fetch_dvol(self, currency: str, days: int = 60) -> pd.Series:
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - days * 86_400_000
        raw = self._get_json(
            DVOL_URL,
            {
                "currency": currency,
                "start_timestamp": start_ms,
                "end_timestamp": end_ms,
                "resolution": "1D",
            },
        )
        data = raw.get("result", {}).get("data", [])
        idx = [_ms_to_dt(int(x[0])) for x in data]
        vals = [float(x[4]) for x in data]
        return pd.Series(vals, index=pd.DatetimeIndex(idx), name=f"dvol_{currency}")

    def _check(self, name: str, last_ts: datetime | None, max_age_s: int) -> str | None:
        if last_ts is None:
            self.missing.append(name)
            return "missing"
        age = (_utcnow() - last_ts).total_seconds()
        if age > max_age_s:
            self.stale.append(f"{name}({int(age)}s)")
            return "stale"
        return "ok"

    def snapshot(self, *, semantic_hourly_bars: int | None = None) -> dict[str, Any]:
        """Build the signal snapshot.

        `semantic_hourly_bars` is how deep the ETH semantic rebuild needs the
        hourly frame to be; the caller computes it from how far behind the frozen
        cache is (`signals.required_semantic_hourly_bars`). Without it the rebuild
        only reaches `ETH_SEMANTIC_HOURLY_BARS` bars back, which is enough while
        the cache is recent and permanently insufficient once it is months behind
        (audit finding F08).
        """
        self.stale: list[str] = []
        self.missing: list[str] = []
        snap: dict[str, Any] = {}

        for coin, info in self.config["symbols"].items():
            bsym = info["binance_symbol"]
            k1 = self.fetch_klines(bsym, "1m", 500)
            k1h = self.fetch_klines(bsym, "1h", 500)
            k1d = self.fetch_klines(bsym, "1d", 500)
            fund = self.fetch_funding(bsym, 200)
            snap[coin] = {
                "binance_symbol": bsym,
                "sodex_symbol": info["sodex_symbol"],
                "klines_1m": k1,
                "klines_1h": k1h,
                "klines_1d": k1d,
                "funding": fund,
            }
            self._check(
                f"{coin}.price_1m",
                k1["ts_utc"].iloc[-1] if len(k1) else None,
                self.freshness.get("price_1m", 300),
            )
            self._check(
                f"{coin}.price_1h",
                k1h["ts_utc"].iloc[-1] if len(k1h) else None,
                self.freshness.get("price_1h", 7200),
            )
            self._check(
                f"{coin}.price_1d",
                k1d["ts_utc"].iloc[-1] if len(k1d) else None,
                self.freshness.get("price_1d", 86400),
            )
            self._check(
                f"{coin}.funding",
                fund.index[-1] if len(fund) else None,
                self.freshness.get("funding", 57600),
            )

        dvol_btc = self.fetch_dvol("BTC", 60)
        dvol_eth = self.fetch_dvol("ETH", 60)
        snap["dvol"] = {"BTC": dvol_btc, "ETH": dvol_eth}
        self._check(
            "DVOL.BTC",
            dvol_btc.index[-1] if len(dvol_btc) else None,
            self.freshness.get("dvol_daily", 108000),
        )
        self._check(
            "DVOL.ETH",
            dvol_eth.index[-1] if len(dvol_eth) else None,
            self.freshness.get("dvol_daily", 108000),
        )

        if self.missing:
            status = "DOWN"
        elif self.stale:
            status = "STALE"
        else:
            status = "OK"
        snap["data_status"] = DataStatus(status, self.stale, self.missing).as_dict()
        return snap

    def minimal_snapshot_for_event(
        self, kind: str, coin: str, *, semantic_hourly_bars: int | None = None
    ) -> dict[str, Any]:
        """Fetch only the data required by one scheduled decision event.

        `semantic_hourly_bars` is how deep the ETH semantic rebuild needs the
        hourly frame; the caller computes it from how far behind the frozen cache
        is (`signals.required_semantic_hourly_bars`). Without it the rebuild only
        reaches `ETH_SEMANTIC_HOURLY_BARS` bars back, which is enough while the
        cache is recent and permanently insufficient once it is months behind
        (audit finding F08).
        """
        self.stale: list[str] = []
        self.missing: list[str] = []
        snap: dict[str, Any] = {}

        def put_coin(symbol: str, sodex_symbol: str) -> None:
            if symbol not in snap:
                snap[symbol] = {
                    "binance_symbol": self.config["symbols"][symbol]["binance_symbol"],
                    "sodex_symbol": self.config["symbols"][symbol]["sodex_symbol"],
                }

        if kind == "grid":
            info = self.config["symbols"][coin]
            if coin == "BTC":
                snap["BTC"] = {
                    "binance_symbol": info["binance_symbol"],
                    "sodex_symbol": info["sodex_symbol"],
                    "klines_1h": self.fetch_klines(info["binance_symbol"], "1h", 500),
                }
                self._check(
                    f"{coin}.price_1h",
                    snap["BTC"]["klines_1h"]["ts_utc"].iloc[-1] if len(snap["BTC"]["klines_1h"]) else None,
                    self.freshness.get("price_1h", 7200),
                )
            elif coin == "ETH":
                snap["ETH"] = {
                    "binance_symbol": info["binance_symbol"],
                    "sodex_symbol": info["sodex_symbol"],
                    "klines_1h": self.fetch_klines(info["binance_symbol"], "1h", 500),
                    # Deeper hourly history for the semantic-rank backfill, which has to rebuild any session
                    # rows the frozen cache is missing: one session's features need the 72-hour channel that
                    # ends an hour before its start, and the cache can be months behind. Paginated, because a
                    # single capped fetch cannot reach that far (audit finding F08).
                    "klines_1h_semantic": self.fetch_klines_paginated(
                        info["binance_symbol"],
                        "1h",
                        needed=max(ETH_SEMANTIC_HOURLY_BARS, int(semantic_hourly_bars or 0)),
                    ),
                }
                self._check(
                    f"{coin}.price_1h",
                    snap["ETH"]["klines_1h"]["ts_utc"].iloc[-1] if len(snap["ETH"]["klines_1h"]) else None,
                    self.freshness.get("price_1h", 7200),
                )
            elif coin == "SOL":
                btc_info = self.config["symbols"]["BTC"]
                sol_h = self.fetch_klines(info["binance_symbol"], "1h", 500)
                btc_h = self.fetch_klines(btc_info["binance_symbol"], "1h", 500)
                sol_fund = self.fetch_funding(info["binance_symbol"], 200)
                btc_fund = self.fetch_funding(btc_info["binance_symbol"], 200)
                dvol_btc = self.fetch_dvol("BTC", 60)
                dvol_eth = self.fetch_dvol("ETH", 60)
                snap["SOL"] = {
                    "binance_symbol": info["binance_symbol"],
                    "sodex_symbol": info["sodex_symbol"],
                    "klines_1h": sol_h,
                    "funding": sol_fund,
                }
                snap["BTC"] = {
                    "binance_symbol": btc_info["binance_symbol"],
                    "sodex_symbol": btc_info["sodex_symbol"],
                    "klines_1h": btc_h,
                    "funding": btc_fund,
                }
                snap["dvol"] = {"BTC": dvol_btc, "ETH": dvol_eth}
                for name, series in (
                    ("SOL.price_1h", sol_h),
                    ("BTC.price_1h", btc_h),
                    ("SOL.funding", sol_fund),
                    ("BTC.funding", btc_fund),
                    ("DVOL.BTC", dvol_btc),
                    ("DVOL.ETH", dvol_eth),
                ):
                    last = series["ts_utc"].iloc[-1] if name.endswith("price_1h") else (
                        series.index[-1] if len(series) else None
                    )
                    self._check(
                        name,
                        last,
                        self.freshness.get(
                            "dvol_daily" if name.startswith("DVOL") else "funding" if name.endswith("funding") else "price_1h",
                            108000 if name.startswith("DVOL") else 57600 if name.endswith("funding") else 7200,
                        ),
                    )
        elif kind == "trend":
            for sym in ("BTC", "ETH", "SOL"):
                info = self.config["symbols"][sym]
                d = self.fetch_klines(info["binance_symbol"], "1d", 500)
                snap[sym] = {
                    "binance_symbol": info["binance_symbol"],
                    "sodex_symbol": info["sodex_symbol"],
                    "klines_1d": d,
                }
                self._check(
                    f"{sym}.price_1d",
                    d["ts_utc"].iloc[-1] if len(d) else None,
                    self.freshness.get("price_1d", 86400),
                )

        status = "DOWN" if self.missing else ("STALE" if self.stale else "OK")
        snap["data_status"] = DataStatus(status, self.stale, self.missing).as_dict()
        return snap
