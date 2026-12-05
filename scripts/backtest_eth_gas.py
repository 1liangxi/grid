"""ETH gas (chain activity) features: discrimination of calm + ML boost."""

from __future__ import annotations

import os
import pickle
import sqlite3
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return pickle.load(f)


def gas_features(df: pd.DataFrame) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    rows = conn.execute(
        "SELECT ts_utc, gas_used, gas_limit FROM eth_chain ORDER BY ts_utc").fetchall()
    conn.close()
    s = pd.DataFrame(rows, columns=["ts", "used", "limit"])
    s["util"] = s["used"] / s["limit"].replace(0, np.nan)
    s["ts"] = pd.to_datetime(s["ts"], unit="ms", utc=True)
    u = s.set_index("ts")["util"].sort_index()
    u7 = u.rolling(7).mean()
    u30 = u.rolling(30).mean()
    u_trend = u7 / u30.replace(0, np.nan)
    u_std7 = u.rolling(7).std()
    out = []
    for _, r in df.iterrows():
        t = r["start"].tz_convert("UTC") - timedelta(hours=1)
        out.append((
            float(u.asof(t)) if not np.isnan(u.asof(t)) else np.nan,
            float(u7.asof(t)) if not np.isnan(u7.asof(t)) else np.nan,
            float(u_trend.asof(t)) if not np.isnan(u_trend.asof(t)) else np.nan,
            float(u_std7.asof(t)) if not np.isnan(u_std7.asof(t)) else np.nan,
        ))
    return pd.DataFrame(out, columns=["gas_now", "gas_7d", "gas_trend", "gas_std7"])


def main() -> None:
    t0 = time.time()
    sym = "ETHUSDT"
    df = load_cached(sym).sort_values("start").reset_index(drop=True)
    gf = gas_features(df)
    df = pd.concat([df, gf], axis=1)
    blind = df[df["year"].isin((2023, 2024, 2025, 2026))]
    calm = blind["calm"] == 1
    trend = blind["calm"] == 0
    print(f"=== {sym}: gas-feature discrimination (blind) ===")
    for c in ("gas_now", "gas_7d", "gas_trend", "gas_std7"):
        mc, mt = blind.loc[calm, c].mean(), blind.loc[trend, c].mean()
        sc, st = blind.loc[calm, c].std(), blind.loc[trend, c].std()
        eff = (mc - mt) / max((sc + st) / 2, 1e-9)
        print(f"  {c:10s}: calm={mc:+.4f} trend={mt:+.4f} eff={eff:+.2f}")
    # coverage
    print(f"  gas coverage: {blind['gas_7d'].notna().mean()*100:.0f}%")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
