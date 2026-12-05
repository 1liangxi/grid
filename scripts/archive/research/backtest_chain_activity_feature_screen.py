"""Screen causal chain-activity features against calm/profit for ETH/SOL."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_new_features_auc import auc_for  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_series(table: str, value_col: str, key: str, key_col: str = "chain") -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        f"SELECT ts_utc, {value_col} FROM {table} WHERE {key_col}=? ORDER BY ts_utc",
        (key,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


def align_asof(s: pd.Series, starts: pd.Series) -> pd.Series:
    vals = []
    for start in starts:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        v = s.asof(cutoff) if len(s) else np.nan
        vals.append(float(v) if pd.notna(v) else np.nan)
    return pd.Series(vals, index=starts.index)


def make_series_features(s: pd.Series, prefix: str) -> pd.DataFrame:
    out = pd.DataFrame(index=s.index)
    logv = np.log1p(s)
    chg1 = s / s.shift(1) - 1
    chg7 = s / s.shift(7) - 1
    chg30 = s / s.shift(30) - 1
    mean30 = s.rolling(30).mean()
    std30 = s.rolling(30).std()
    z30 = (s - mean30) / std30.replace(0, np.nan)
    accel7 = chg7 - chg7.shift(7)
    accel30 = chg30 - chg30.shift(30)
    log_chg7 = logv - logv.shift(7)
    out[f"{prefix}_log"] = logv
    out[f"{prefix}_chg1"] = chg1
    out[f"{prefix}_chg7"] = chg7
    out[f"{prefix}_chg30"] = chg30
    out[f"{prefix}_z30"] = z30
    out[f"{prefix}_accel7"] = accel7
    out[f"{prefix}_accel30"] = accel30
    out[f"{prefix}_log_chg7"] = log_chg7
    return out


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    eth_vol = load_series("chain_dex_volume", "volume_usd", "Ethereum")
    sol_vol = load_series("chain_dex_volume", "volume_usd", "Solana")
    eth_tvl = load_series("chain_tvl", "tvl", "Ethereum")
    sol_tvl = load_series("chain_tvl", "tvl", "Solana")

    for sym, vol, tvl in (
        ("ETHUSDT", eth_vol, eth_tvl),
        ("SOLUSDT", sol_vol, sol_tvl),
    ):
        df = prepare(sym, btc)
        df["profit"] = (df["ret"] > 0).astype(int)
        starts = df["start"]
        feats = pd.DataFrame(index=df.index)

        vol_f = make_series_features(vol, "vol")
        for c in vol_f.columns:
            feats[c] = align_asof(vol_f[c], starts).values

        tvl_f = make_series_features(tvl, "tvl")
        for c in tvl_f.columns:
            feats[c] = align_asof(tvl_f[c], starts).values

        # Turnover and cross-chain share/ratio.
        turnover = vol / tvl.replace(0, np.nan)
        turn_f = make_series_features(turnover, "turn")
        for c in turn_f.columns:
            feats[c] = align_asof(turn_f[c], starts).values

        sol_share = sol_vol / (sol_vol + eth_vol).replace(0, np.nan)
        eth_share = eth_vol / (sol_vol + eth_vol).replace(0, np.nan)
        share = sol_share if sym == "SOLUSDT" else eth_share
        share_f = make_series_features(share, "share")
        for c in share_f.columns:
            feats[c] = align_asof(share_f[c], starts).values

        ratio = sol_vol / eth_vol.replace(0, np.nan)
        ratio_f = make_series_features(ratio, "sol_eth_ratio")
        for c in ratio_f.columns:
            feats[c] = align_asof(ratio_f[c], starts).values

        df = pd.concat([df.reset_index(drop=True), feats.reset_index(drop=True)], axis=1)
        print(f"\n=== {sym} feature screen ===", flush=True)
        for label in ("calm", "profit"):
            rows = []
            for c in feats.columns:
                r = auc_for(df, [c], label)
                rows.append((c, r["auc"], r["top20"], r["base"], r["n"]))
            rows.sort(key=lambda x: -abs(x[1] - 0.5))
            print(f"  {label} top features by |AUC-0.5|:")
            for c, auc, top20, base, n in rows[:12]:
                print(f"    {c:22s} AUC={auc:.3f} top20={top20:.0f}% base={base:.0f}% n={n}")
        base_feats = FEATURES + FUND_ALL
        selected = [c for c in feats.columns if "turn" in c]
        print("  base vs +turnover:")
        for label in ("calm", "profit"):
            b = auc_for(df, base_feats, label)
            n = auc_for(df, base_feats + selected, label)
            print(
                f"    {label:6s} base={b['auc']:.3f} top20={b['top20']:.0f}% | "
                f"+turn={n['auc']:.3f} top20={n['top20']:.0f}%"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
