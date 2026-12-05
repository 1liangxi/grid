"""ETH: joint scan of rel-ML entry threshold x breakout-freeze params.

Entry: ETH/BTC relative-feature ML (clip-stabilised).  Execution: reactive
grid with break_pct x resume_pct grid.  All combos are walk-forward blind
(entry threshold is applied to OOS probabilities; execution params are pure
execution).  Reports the full heatmap -- no cherry-picking.

Usage:
  python scripts/backtest_eth_grid_scan.py
"""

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

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import overlay  # noqa: E402
from backtest_calm_ml_funding import FUND_FEATURES, TEST_YEARS  # noqa: E402
from backtest_calm_ml_funding import add_funding_features, load_funding_series  # noqa: E402
from backtest_perp import FUNDING_SCENARIOS, MAKER_FEE, TAKER_FEE  # noqa: E402
from grid_engine_variants import to_arrays  # noqa: E402
from grid_reactive import run_reactive_grid  # noqa: E402

CAP = 10_000.0
NL = 10
LOCK = 6
FUNDING = FUNDING_SCENARIOS["baseline interest 0.00125%/h"]
CN_TZ = "Asia/Shanghai"


def load_cached(sym: str) -> pd.DataFrame:
    with open(os.path.join(ROOT, "output", "dataset_cache", f"{sym}.pkl"), "rb") as f:
        return add_funding_features(pickle.load(f), load_funding_series(sym))


def load_1m(sym: str) -> pd.DataFrame:
    conn = sqlite3.connect(os.path.join(ROOT, "data", "market.db"))
    df = pd.read_sql_query(
        "SELECT ts_utc, open, high, low, close FROM candles "
        "WHERE market='perp' AND symbol=? AND timeframe='1m' AND ts_utc >= 1577836800000 "
        "ORDER BY ts_utc", conn, params=(sym,))
    conn.close()
    df["ts_utc"] = pd.to_datetime(df["ts_utc"], unit="ms", utc=True)
    df["ts_cn"] = df["ts_utc"].dt.tz_convert(CN_TZ)
    return df.sort_values("ts_utc").reset_index(drop=True)


def main() -> None:
    t0 = time.time()
    eth = load_cached("ETHUSDT")
    btc = load_cached("BTCUSDT")
    idx = set(eth["start"]).intersection(btc["start"])
    eth = eth[eth["start"].isin(idx)].reset_index(drop=True)
    btc = btc[btc["start"].isin(idx)].reset_index(drop=True)
    eth["btc_rng72"] = btc["rng72"]
    eth["btc_er5"] = btc["er5"]
    rel = pd.DataFrame(index=eth.index)
    for a in ("rng72", "er5", "er10", "atr_c", "rng5", "rng10", "vol20", "ret5", "ret10"):
        rel[f"{a}_rel"] = (eth[a] / btc[a].replace(0, np.nan)).clip(0.1, 10.0)
    rel["er5_diff"] = eth["er5"] - btc["er5"]
    rel["rng72_diff"] = eth["rng72"] - btc["rng72"]
    eth = pd.concat([eth, rel], axis=1)
    REL = list(rel.columns)

    # OOS probs (rel ML)
    oos_prob = np.full(len(eth), np.nan)
    for ty in TEST_YEARS:
        tr = eth[eth["year"] < ty]
        te = eth[eth["year"] == ty]
        keep = list(dict.fromkeys(c for c in REL if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_depth=4,
            min_samples_leaf=20, random_state=0)
        mdl.fit(Xtr, tr["calm"])
        oos_prob[np.flatnonzero((eth["year"] == ty).to_numpy())] = \
            mdl.predict_proba(Xte)[:, 1]
    print(f"OOS probs ready ({time.time()-t0:.0f}s)")

    df1m = load_1m("ETHUSDT")
    print("loading session data arrays ...")
    sess_data = {}
    for i in eth.index:
        r = eth.loc[i]
        sub = df1m[(df1m["ts_cn"] >= r["start"]) & (df1m["ts_cn"] < r["start"] + timedelta(days=3))]
        if len(sub) >= 500:
            sess_data[i] = (to_arrays(sub), float(np.clip(r["rng72"], 0.02, 0.06)))
    print(f"session arrays: {len(sess_data)} ({time.time()-t0:.0f}s)")

    breaks = (0.015, 0.02, 0.025, 0.03, 0.035, 0.04)
    resumes = (0.0025, 0.005, 0.01)
    thrs = (0.45, 0.50, 0.55)

    # precompute deployment masks per threshold
    dep_by_thr = {thr: overlay(eth, oos_prob >= thr) for thr in thrs}

    print("\n=== blind results: break x resume (per threshold) ===")
    results = {}
    for thr in thrs:
        dep = dep_by_thr[thr]
        dep_idx = eth.index[dep]
        m_blind = np.isin(eth["year"].to_numpy(), TEST_YEARS) & dep
        print(f"\n--- thr={thr:.2f} (deployed {len(dep_idx)}) ---")
        for brk in breaks:
            row = []
            for res_ in resumes:
                rets = np.zeros(len(eth))
                for i in dep_idx:
                    if i not in sess_data:
                        continue
                    wk, rp = sess_data[i]
                    r = run_reactive_grid(wk, CAP, NL, rp, MAKER_FEE, TAKER_FEE,
                                          FUNDING, skip_band=0.25, funding_mode="both_pay",
                                          break_pct=brk, resume_pct=res_, lock_levels=LOCK)
                    rets[i] = r["net_pnl_pct"] / 100.0
                r = rets[m_blind]
                cum = float((1 + r).prod() - 1) * 100 if len(r) else 0.0
                row.append(cum)
                results[(thr, brk, res_)] = cum
            print(f"  break={brk*100:4.1f}%: " +
                  "  ".join(f"res{res_*100:.2f}%={v:+6.2f}%" for res_, v in zip(resumes, row)),
                  flush=True)

    # summary: best and range
    vals = np.array(list(results.values()))
    best_k = max(results, key=results.get)
    print(f"\nbest: thr={best_k[0]:.2f} break={best_k[1]*100:.1f}% resume={best_k[2]*100:.2f}% "
          f"-> {results[best_k]:+.2f}%")
    print(f"range: min={vals.min():+.2f}% max={vals.max():+.2f}% "
          f"median={np.median(vals):+.2f}% n_combo={len(vals)}")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
