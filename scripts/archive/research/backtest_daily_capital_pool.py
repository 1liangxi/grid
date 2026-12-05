"""Daily capital-pool simulation for the three candidates."""

from __future__ import annotations

import os
import sys
import time
from datetime import timedelta

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_three_coin_portfolio import (  # noqa: E402
    btc_returns,
    eth_returns,
    max_dd_from_returns,
    sol_returns,
)


def daily_returns(frame: pd.DataFrame, duration_days: int) -> pd.DataFrame:
    frame = frame[frame["dep"]].dropna(subset=["ret"]).copy()
    frame["start_day"] = frame["start"].dt.tz_convert("UTC").dt.normalize()
    rows = []
    for _, r in frame.iterrows():
        dr = (1 + r["ret"]) ** (1 / duration_days) - 1
        for k in range(duration_days):
            rows.append({"day": r["start_day"] + timedelta(days=k), "ret": dr})
    g = pd.DataFrame(rows).groupby("day")["ret"].sum()
    return g


def metrics_from_daily(daily_ret: np.ndarray) -> tuple[float, float]:
    eq = (1 + daily_ret).cumprod()
    if len(eq) == 0:
        return 0.0, 0.0
    cum = float(eq[-1] - 1) * 100
    peak = np.maximum.accumulate(eq)
    dd = float(np.max((peak - eq) / peak) * 100)
    return cum, dd


def main() -> None:
    t0 = time.time()
    btc = btc_returns()
    sol = sol_returns()
    eth = eth_returns()
    b = daily_returns(btc, 7)
    s = daily_returns(sol, 3)
    e = daily_returns(eth, 3)
    idx = pd.date_range(
        min(b.index.min(), s.index.min(), e.index.min()),
        max(b.index.max(), s.index.max(), e.index.max()),
        freq="D",
        tz="UTC",
    )
    ret = pd.DataFrame(index=idx)
    for name, series in (("btc", b), ("sol", s), ("eth", e)):
        ret[name] = series.reindex(ret.index).fillna(0.0)
    active = (ret != 0).astype(int)
    n_active = active.sum(axis=1).replace(0, np.nan)

    def print_rule(name, daily_ret, deployed_frac):
        cum, dd = metrics_from_daily(daily_ret)
        print(
            f"{name:22s}: cum={cum:+8.2f}% dd={dd:4.2f}% "
            f"deployed={deployed_frac.mean()*100:4.1f}%",
            flush=True,
        )

    # daily equal split
    r_eq = ret.sum(axis=1) / n_active
    r_eq = r_eq.fillna(0.0).to_numpy()
    deployed_eq = (n_active.fillna(0.0) > 0).astype(float).to_numpy()
    print_rule("daily_equal_split", r_eq, deployed_eq)

    # daily BTC priority
    rows = []
    deployed = []
    for day in ret.index:
        a = active.loc[day]
        rv = ret.loc[day]
        if a["btc"]:
            rows.append(rv["btc"])
            deployed.append(1.0)
        elif a[["sol", "eth"]].sum() > 0:
            chosen = a[["sol", "eth"]].astype(bool)
            rows.append(rv[["sol", "eth"]][chosen].mean())
            deployed.append(1.0)
        else:
            rows.append(0.0)
            deployed.append(0.0)
    print_rule("daily_btc_priority", np.array(rows), np.array(deployed))

    # daily vol parity using a long trailing daily return volatility
    weights = pd.DataFrame(0.0, index=ret.index, columns=ret.columns)
    for i in range(len(ret)):
        hist = ret.iloc[max(0, i - 90):i]
        if len(hist) < 10:
            weights.iloc[i] = active.iloc[i].astype(float)
            continue
        vol = hist.replace(0, np.nan).std()
        inv = 1.0 / vol.replace(0, np.nan)
        inv = inv.fillna(0.0)
        inv[active.iloc[i].astype(bool) == 0] = 0.0
        ssum = inv.sum()
        weights.iloc[i] = inv / ssum if ssum > 0 else 0.0
    r_vp = (ret * weights).sum(axis=1).to_numpy()
    deployed_vp = (weights * active).sum(axis=1).to_numpy()
    print_rule("daily_vol_parity", r_vp, deployed_vp)

    print(f"\nactive day fraction: {(active.any(axis=1)).mean()*100:.1f}%", flush=True)
    print(f"done in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
