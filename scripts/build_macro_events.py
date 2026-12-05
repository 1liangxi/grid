"""Build a minimal USD macro-event blacklist for grid backtests.

Event types:
  - CPI
  - FOMC decision
  - NFP (Non-Farm Employment Change)

Sources:
  - Forex Factory cache 2007-2025-04 for exact historical timestamps
  - Federal Reserve FOMC calendar for 2025/2026 meeting dates
  - first-Friday rule for NFP (08:30 America/New_York)
  - manually curated CPI dates for 2025-04 through 2026-08

Stores the result in data/market.db table `macro_events`.
"""

from __future__ import annotations

import os
import re
import sqlite3
import sys
from datetime import date, timedelta

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "market.db")
FF_CSV = os.path.join(ROOT, "data", "forex_factory_cache.csv")
FED_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

# Recent CPI dates after the Forex Factory cache ended.  Times are 08:30
# America/New_York.  Dates reflect the 2025/2026 BLS schedule changes caused by
# the appropriations lapse; October 2025 CPI was not published.
RECENT_CPI = [
    "2025-04-10",
    "2025-05-14",
    "2025-06-11",
    "2025-07-10",
    "2025-08-13",
    "2025-10-24",  # September 2025 CPI, delayed
    "2025-12-18",  # November 2025 CPI, delayed
    "2026-01-13",  # December 2025 CPI
    "2026-02-13",  # January 2026 CPI
    "2026-03-11",  # February 2026 CPI
    "2026-04-10",  # March 2026 CPI
    "2026-05-12",  # April 2026 CPI
    "2026-06-10",  # May 2026 CPI
    "2026-07-14",  # June 2026 CPI
    "2026-08-12",  # July 2026 CPI
]


def to_utc_ms(local_naive: str, tz: str = "America/New_York") -> int:
    ts = pd.Timestamp(local_naive, tz=tz).tz_convert("UTC")
    return int(ts.timestamp() * 1000)


def parse_ff_events() -> pd.DataFrame:
    if not os.path.exists(FF_CSV):
        raise FileNotFoundError(FF_CSV)
    df = pd.read_csv(FF_CSV)
    df["ts_utc"] = pd.to_datetime(df["DateTime"], utc=True, errors="coerce")
    df = df.dropna(subset=["ts_utc"])
    df = df[(df["Currency"] == "USD") & (df["Impact"].str.contains("High", na=False))]

    cpi = df[df["Event"].str.contains(r"\bCPI\b", case=False, na=False)].copy()
    cpi = cpi.sort_values("ts_utc")
    cpi["event_type"] = "CPI"

    fomc = df[
        df["Event"].isin(["Federal Funds Rate", "FOMC Statement", "Fed Announcement"])
    ].copy()
    fomc["event_type"] = "FOMC"

    nfp = df[df["Event"].str.contains("Non-Farm Employment Change", case=False, na=False)].copy()
    nfp["event_type"] = "NFP"
    return pd.concat([cpi, fomc, nfp], ignore_index=True)[["event_type", "ts_utc", "Event"]]


def parse_fomc_years(years: tuple[int, ...]) -> list[tuple[int, str]]:
    resp = requests.get(
        FED_URL,
        timeout=40,
        headers={"User-Agent": "Mozilla/5.0 (macro-event-research)"},
    )
    resp.raise_for_status()
    resp.encoding = "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")
    out = []
    for year in years:
        anchor = soup.find("a", string=lambda s: s and s.strip() == f"{year} FOMC Meetings")
        if not anchor:
            continue
        stop_anchor = soup.find(
            "a", string=lambda s: s and s.strip() == f"{year + 1} FOMC Meetings"
        )
        for sib in anchor.find_all_next():
            if sib is stop_anchor:
                break
            if not hasattr(sib, "get_text"):
                continue
            txt = sib.get_text(" ", strip=True)
            m = re.match(r"^([A-Za-z]+) (\d+)-(\d+)\*?$", txt)
            if m:
                month = m.group(1)
                day = int(m.group(3))
                dt = pd.Timestamp(f"{year}-{month}-{day:02d} 14:00", tz="America/New_York")
                out.append((int(dt.tz_convert("UTC").timestamp() * 1000), f"{year}-{month}-{day:02d}"))
    return out


def generate_nfp_dates(start_year: int, end_year: int) -> list[int]:
    out = []
    for year in range(start_year, end_year + 1):
        for month in range(1, 13):
            if year == end_year and month > 8:
                break
            first = date(year, month, 1)
            offset = (4 - first.weekday()) % 7  # Monday=0, Friday=4
            day = first + timedelta(days=offset)
            out.append(to_utc_ms(f"{day.isoformat()} 08:30"))
    return out


def manual_cpi() -> list[int]:
    return [to_utc_ms(f"{d} 08:30") for d in RECENT_CPI]


def dedupe_by_date(rows: list[tuple[str, int, str]]) -> list[tuple[str, int, str]]:
    seen = set()
    out = []
    for typ, ts, label in sorted(rows, key=lambda x: (x[0], x[1])):
        day = pd.to_datetime(ts, unit="ms", utc=True).date().isoformat()
        key = (typ, day)
        if key in seen:
            continue
        seen.add(key)
        out.append((typ, ts, label))
    return out


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS macro_events (
            event_type TEXT NOT NULL,
            ts_utc INTEGER NOT NULL,
            label TEXT,
            PRIMARY KEY (event_type, ts_utc)
        )
        """
    )


def main() -> None:
    ff = parse_ff_events()
    rows = []
    for r in ff.itertuples(index=False):
        rows.append((r.event_type, int(r.ts_utc.timestamp() * 1000), str(r.Event)))

    # FOMC 2025/2026 from the Fed page.  The FF cache covers through 2025-04,
    # but re-adding and deduping keeps the calendar complete.
    for ts, label in parse_fomc_years((2025, 2026)):
        rows.append(("FOMC", ts, label))

    for ts in generate_nfp_dates(2020, 2026):
        rows.append(("NFP", ts, "Non-Farm Employment Change (first Friday)"))

    for ts in manual_cpi():
        rows.append(("CPI", ts, "CPI (recent manual schedule)"))

    rows = dedupe_by_date(rows)

    conn = sqlite3.connect(DB)
    ensure_table(conn)
    conn.execute("DELETE FROM macro_events")
    conn.executemany(
        "INSERT OR REPLACE INTO macro_events(event_type, ts_utc, label) VALUES (?, ?, ?)",
        rows,
    )
    conn.commit()
    for typ in ("CPI", "FOMC", "NFP"):
        n = conn.execute(
            "SELECT COUNT(*) FROM macro_events WHERE event_type=?", (typ,)
        ).fetchone()[0]
        rng = conn.execute(
            "SELECT MIN(ts_utc), MAX(ts_utc) FROM macro_events WHERE event_type=?",
            (typ,),
        ).fetchone()
        print(
            f"{typ:5s}: n={n:3d} range={pd.to_datetime(rng[0], unit='ms', utc=True).date()} "
            f".. {pd.to_datetime(rng[1], unit='ms', utc=True).date()}"
        )
    conn.close()


if __name__ == "__main__":
    main()
