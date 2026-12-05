"""Oracle-capture test after adding chain DEX/turnover features."""

from __future__ import annotations

import os
import sqlite3
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_calm_ml import FEATURES, overlay, period_cum  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)
from backtest_identifiability_auc import load_base, prepare  # noqa: E402
from backtest_oracle_capture_fraction import make_model, oos_calm_prob, random_dep  # noqa: E402

DB = os.path.join(ROOT, "data", "market.db")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_series(table: str, value_col: str, chain: str) -> pd.Series:
    conn = sqlite3.connect(DB)
    rows = conn.execute(
        f"SELECT ts_utc, {value_col} FROM {table} WHERE chain=? ORDER BY ts_utc",
        (chain,),
    ).fetchall()
    conn.close()
    if not rows:
        return pd.Series(dtype=float)
    idx = pd.to_datetime([r[0] for r in rows], unit="ms", utc=True)
    s = pd.Series([float(r[1]) for r in rows], index=idx)
    return s[~s.index.duplicated(keep="last")].sort_index()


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


def align_asof(s: pd.Series, starts: pd.Series) -> np.ndarray:
    vals = []
    for start in starts:
        cutoff = start.tz_convert("UTC") - pd.Timedelta(hours=1)
        v = s.asof(cutoff) if len(s) else np.nan
        vals.append(float(v) if pd.notna(v) else np.nan)
    return np.asarray(vals)


def activity_features(symbol: str, btc: pd.DataFrame, mode: str = "turnover") -> pd.DataFrame:
    chain = "Ethereum" if symbol == "ETHUSDT" else "Solana"
    vol = load_series("chain_dex_volume", "volume_usd", chain)
    tvl = load_series("chain_tvl", "tvl", chain)
    fees = load_series("chain_fees", "fees_usd", chain)
    df = prepare(symbol, btc)
    feats = pd.DataFrame(index=df.index)
    starts = df["start"]

    if mode in ("volume", "all"):
        for c, s in make_series_features(vol, "vol").items():
            feats[c] = align_asof(s, starts)
    if mode in ("tvl", "all"):
        for c, s in make_series_features(tvl, "tvl").items():
            feats[c] = align_asof(s, starts)
    if mode in ("fees", "all"):
        for c, s in make_series_features(fees, "fee").items():
            feats[c] = align_asof(s, starts)
    if mode in ("turnover", "all"):
        turnover = vol / tvl.replace(0, np.nan)
        for c, s in make_series_features(turnover, "turn").items():
            feats[c] = align_asof(s, starts)
    return feats


def top_frac_dep(df: pd.DataFrame, p: np.ndarray, frac: float) -> np.ndarray:
    dep = np.zeros(len(df), dtype=bool)
    for ty in TEST_YEARS:
        idx = np.flatnonzero((df["year"] == ty).to_numpy())
        k = max(1, int(len(idx) * frac))
        dep[idx[np.argsort(p[idx])[-k:]]] = True
    return overlay(df, dep)


def eval_feats(df: pd.DataFrame, feats: list[str], frac: float, rng: np.random.Generator) -> dict:
    p = oos_calm_prob(df, feats)
    dep = top_frac_dep(df, p, frac)
    oracle_dep = overlay(df, (df["calm"] == 1).to_numpy())
    m = np.isin(df["year"].to_numpy(), TEST_YEARS)
    deployed = period_cum(df, dep, TEST_YEARS)
    oracle = period_cum(df, oracle_dep, TEST_YEARS)
    n_dep = int((m & dep).sum())
    prec = float(df.loc[m & dep, "calm"].mean() * 100) if n_dep else 0.0
    sims = [period_cum(df, random_dep(df, frac, rng), TEST_YEARS) for _ in range(500)]
    sims = np.array(sims)
    return {
        "deployed": deployed,
        "oracle": oracle,
        "n_dep": n_dep,
        "prec": prec,
        "capture": deployed / oracle * 100 if oracle else np.nan,
        "rand_mean": float(sims.mean()),
        "rand_p95": float(np.percentile(sims, 95)),
    }


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    base_feats = FEATURES + FUND_ALL
    frac = 1 / 3
    rng = np.random.default_rng(0)
    for sym in ("ETHUSDT", "SOLUSDT"):
        df = prepare(sym, btc)
        modes = ["turnover", "fees", "all"]
        print(f"\n=== {sym} oracle capture (top 1/3 calm) ===", flush=True)
        b = eval_feats(df, base_feats, frac, rng)
        print(
            f"  base      deployed={b['deployed']:+.2f}% oracle={b['oracle']:+.2f}% "
            f"capture={b['capture']:.0f}% prec={b['prec']:.0f}% n={b['n_dep']}"
        )
        for mode in modes:
            af = activity_features(sym, btc, mode)
            df2 = pd.concat([df.reset_index(drop=True), af.reset_index(drop=True)], axis=1)
            feats = base_feats + list(af.columns)
            r = eval_feats(df2, feats, frac, rng)
            print(
                f"  +{mode:8s} deployed={r['deployed']:+.2f}% oracle={r['oracle']:+.2f}% "
                f"capture={r['capture']:.0f}% prec={r['prec']:.0f}% n={r['n_dep']} "
                f"(rand p95={r['rand_p95']:+.2f}%)"
            )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
