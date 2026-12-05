"""Experiment 4: relative cross-coin ranking / top-N deployment.

Each coin gets an out-of-sample expected-profit probability from the same
price+funding feature set.  At each aligned 3d session we rank the three coins
and deploy only the top 1 or top 2.  This tests whether independent per-coin
gates are the problem and relative selection is more robust.
"""

from __future__ import annotations

import os
import pickle
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402

from backtest_calm_ml import FEATURES  # noqa: E402
from backtest_calm_ml_funding import (  # noqa: E402
    FUND_FEATURES,
    TEST_YEARS,
    add_funding_features,
    load_funding_series,
)

CACHE = os.path.join(ROOT, "output", "dataset_cache")
FUND_ALL = FUND_FEATURES + ["btc_fnd_last", "btc_fnd7", "btc_fnd30"]


def load_base(symbol: str) -> pd.DataFrame:
    with open(os.path.join(CACHE, f"{symbol}.pkl"), "rb") as f:
        return pickle.load(f)


def prepare(symbol: str, btc: pd.DataFrame) -> pd.DataFrame:
    df = add_funding_features(load_base(symbol), load_funding_series(symbol))
    if symbol == "BTCUSDT":
        df["btc_rng72"] = df["rng72"]
        df["btc_er5"] = df["er5"]
        df["btc_fnd_last"] = df["fnd_last"]
        df["btc_fnd7"] = df["fnd7_mean"]
        df["btc_fnd30"] = df["fnd30_mean"]
        return df
    btc_map = {
        s: (r, e, fl, f7, f30)
        for s, r, e, fl, f7, f30 in zip(
            btc["start"],
            btc["rng72"],
            btc["er5"],
            btc["fnd_last"],
            btc["fnd7_mean"],
            btc["fnd30_mean"],
        )
    }
    vals = [btc_map.get(s, (np.nan,) * 5) for s in df["start"]]
    df["btc_rng72"] = [v[0] for v in vals]
    df["btc_er5"] = [v[1] for v in vals]
    df["btc_fnd_last"] = [v[2] for v in vals]
    df["btc_fnd7"] = [v[3] for v in vals]
    df["btc_fnd30"] = [v[4] for v in vals]
    return df


def oos_profit_prob(symbol: str, btc: pd.DataFrame) -> pd.DataFrame:
    df = prepare(symbol, btc)
    df["profit"] = (df["ret"] > 0).astype(int)
    p_all = np.full(len(df), np.nan)
    feats = FEATURES + FUND_ALL
    for ty in TEST_YEARS:
        tr = df[df["year"] < ty]
        te = df[df["year"] == ty]
        keep = list(dict.fromkeys(c for c in feats if tr[c].nunique() > 1))
        Xtr = tr[keep].fillna(tr[keep].median())
        Xte = te[keep].fillna(tr[keep].median())
        mdl = HistGradientBoostingClassifier(
            max_iter=300,
            learning_rate=0.05,
            max_depth=4,
            min_samples_leaf=20,
            random_state=0,
        )
        mdl.fit(Xtr, tr["profit"])
        p_all[np.flatnonzero((df["year"] == ty).to_numpy())] = mdl.predict_proba(Xte)[:, 1]
    df["profit_prob"] = p_all
    return df


def main() -> None:
    t0 = time.time()
    btc = add_funding_features(load_base("BTCUSDT"), load_funding_series("BTCUSDT"))
    coins = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        print(f"building {sym} OOS profit probs ...", flush=True)
        coins[sym] = oos_profit_prob(sym, btc)

    idx = set(coins["BTCUSDT"]["start"]).intersection(
        coins["ETHUSDT"]["start"]
    ).intersection(coins["SOLUSDT"]["start"])
    frames = []
    for sym, df in coins.items():
        sub = df[df["start"].isin(idx)].set_index("start")
        frames.append(sub["profit_prob"].rename(sym))
    probs = pd.concat(frames, axis=1).sort_index()
    rets = {}
    for sym, df in coins.items():
        sub = df[df["start"].isin(idx)].set_index("start")
        rets[sym] = sub["ret"]
    rets = pd.concat(rets.values(), keys=rets.keys(), axis=1).sort_index()
    rets.columns = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]

    m = probs.index.year.isin(TEST_YEARS)
    print(f"\n=== relative ranking on {int(m.sum())} aligned blind sessions ===")

    # all three equal weight
    rr = rets[m].mean(axis=1).to_numpy()
    print(f"  all3 equal: {(1+rr).prod()-1:+.2%}")

    ranks = probs.rank(axis=1, ascending=False, method="first")
    for k in (1, 2):
        selected = ranks <= k
        port = rets.where(selected, 0.0).mean(axis=1)
        rr = port[m].to_numpy()
        cum = (1 + rr).prod() - 1
        n_selected = int(selected[m].sum().sum())
        print(f"  top{k}: {cum:+.2%} (selected coin-sessions={n_selected})")

    # reference: own per-coin top half by probability
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        thr = probs[sym].median()
        dep = probs[sym] >= thr
        rr = rets.loc[m & dep, sym].to_numpy()
        cum = (1 + rr).prod() - 1 if len(rr) else 0.0
        print(f"  own top-half {sym}: {cum:+.2%} (n={int((m & dep).sum())})")
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
