# Replay Data Provenance — 2026-09-12

Companion to `docs/BASELINE_MEASUREMENT_20260912.md`. That document records the
run's identities; this one describes **what the data actually is**, taken from
the database's own contents rather than from labels.

## 1. What kind of run this is

A **deterministic replay through the production strategy code**, with a
**simulated execution backend**.

It is not a real-time paper trade and not a live run. `live_trading/replay_engine.py`
drives the same `LiveEngine` the live path uses, but substitutes an in-process
simulator (`ComparisonMockExecution`, the `legacy_mock_compatible` profile) for
the exchange. Concretely, the following are **not** modelled: order-book depth,
queue position, partial fills, latency, exchange outages, exchange-side rejects,
ADL, historical margin tiers, and real liquidation behaviour. Grid fills are
therefore optimistic in a way that a real account would not be.

Window: `2026-01-01` → `2026-08-16` (about 7.5 months). Initial equity `400.0`.

## 2. The data source

`data/market.db` — a local SQLite file, 2,583,212,032 bytes, SHA-256
`a4d8a1f9…aa446e`. It is **not tracked by Git** (`data/` is ignored) and is
classified `PROTECT_LOCAL`.

Content comes from **Binance USDT-perpetual and spot klines**. The ingestion
scripts state the endpoints directly:

| Script | Endpoint |
| --- | --- |
| `scripts/fetch_1m_backfill.py:34` | `https://fapi.binance.com/fapi/v1/klines` |
| `scripts/fetch_btc_perp_data.py:16` | `https://fapi.binance.com/fapi/v1/klines` |
| `scripts/fetch_btc_data.py:11` | `https://api.binance.com/api/v3/klines` |

The `meta` table confirms the pipeline: one row per (market, symbol, timeframe)
recording first/last bar, row count, and an ingestion timestamp in
`+08:00` local time.

## 3. What is in the database

19 tables. The ones that matter for this replay, plus the wider research surface:

| Table | Rows | Role |
| --- | ---: | --- |
| `candles` | 17,148,324 | OHLCV bars, the price input |
| `funding` | 21,151 | perpetual funding rates |
| `open_interest` | 117,065 | open interest |
| `sentiment` | 172,849 | sentiment series |
| `binance_futures_klines` | 225,545 | raw Binance kline rows, retained separately |
| `macro_events` | 1,102 | macro calendar |
| `chain_tvl`, `chain_fees`, `chain_dex_volume`, `eth_chain`, `eth_exchange_supply`, `stablecoin_flow`, `dex_ohlcv`, `dex_volume`, `dvol`, `events` | 560–5,223 each | research inputs, not used by this replay |

`candles` schema: `market, symbol, timeframe, ts_utc, open, high, low, close, volume`.

### Symbols and coverage

| Market | Symbol | Timeframes | History |
| --- | --- | --- | --- |
| perp | BTCUSDT | 1m, 5m, 15m, 4h, 1d | 2019-01-01 → 2026-08-24 |
| perp | ETHUSDT | 1m, 1h, 4h, 1d | 2019-01-01 → 2026-08-11 |
| perp | SOLUSDT | 1m | 2020-09-14 → 2026-08-13 |
| perp | BNBUSDT, TRXUSDT | 1m | 2020 → 2026-08-14 |
| spot | BTCUSDT, ETHUSDT, BNBUSDT, SOLUSDT | 1d (+15m for BTC) | 2017 → 2026-08-11 |

The strategy's three coins are BTCUSDT, ETHUSDT and SOLUSDT perpetuals; the 1m
series is the replay's price input.

## 4. Data completeness inside the replay window

Measured, not assumed.

| Symbol | 1m bars present | Coverage | Gap runs |
| --- | ---: | ---: | ---: |
| BTCUSDT | 326,881 / 326,880 | **100.00 %** | **0** |
| ETHUSDT | 320,451 / 326,880 | 98.03 % | 1 |
| SOLUSDT | 322,746 / 326,880 | 98.74 % | 1 |

Crucially, **both gaps are a single run of missing bars at the very end of the
window**, not scattered holes:

| Symbol | Gap | Length |
| --- | --- | --- |
| ETHUSDT | 2026-08-11 12:51 → 2026-08-16 00:00 | 6,430 min (4.5 days) |
| SOLUSDT | 2026-08-13 03:06 → 2026-08-16 00:00 | 4,135 min (2.9 days) |

This is simply because each symbol's ingestion stopped on a different date (ETH
last fetched 2026-08-11, SOL 2026-08-13, BTC 2026-08-24). It is a staleness
artefact of the local cache, not a hole in historical data.

**Did it affect the result?** The run ended **flat** — `final_positions` are all
`null` and `final_open_orders` are all empty — and the last event is a
`grid_stop` for BTC at `2026-08-09T16:00Z` (`session_end`), which precedes both
gaps. So the final metrics were not produced by dangling positions running on
missing prices. What is **not** established is whether a grid would have
deployed during the missing window had the bars been present; that is an open
data-quality question, not something this pass proved either way.

## 5. Why the "2026" dates should not be read as future data

Every timestamp here is in 2026, and the machine clock during this work also
reports 2026-09. Within this repository's own frame those are ordinary
historical dates. This document makes no claim about the underlying market's
real-world calendar; it reports what the local database contains and what the
replay consumed.

## 6. Known provenance weaknesses

- **`data/market.db` is not distributed with the repository** and is not
  hash-verified against a rebuild recipe. A fresh clone cannot run this replay.
  `docs/LOCAL_ARTIFACT_STORAGE.md` notes there is no published rebuild recipe
  (endpoints, date ranges, row counts, target hash).
- The registered local snapshot `b3622420…` (2,583,236,608 B) has **145 more
  futures-kline rows** than the frozen identity, and `docs/LOCAL_ARTIFACT_STORAGE.md`
  records that the origin of that difference is **not established**. The run in
  `docs/BASELINE_MEASUREMENT_20260912.md` used the **frozen** identity
  `a4d8a1f9…`, verified by the guard at run time.
- `ETHUSDT.pkl` supplies the ETH grid's session timestamps (see
  `docs/BASELINE_MEASUREMENT_20260912.md` §5) and is **not bound** by the
  canonical manifest.
- The replay window `2026-01-01 → 2026-08-16` has been used for development and
  parameter work throughout. Under `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md`
  it is `DEVELOPMENT_REUSE`, **not** out-of-sample, and nothing here should be
  read as a validation or forward-performance claim.
