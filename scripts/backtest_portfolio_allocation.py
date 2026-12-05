"""Portfolio allocation/rotation rules on monthly return series."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_three_coin_portfolio import (  # noqa: E402
    btc_returns,
    eth_returns,
    max_dd_from_returns,
    monthly_series,
    sol_returns,
)


def summarize(name: str, r: np.ndarray, active_ratio: float) -> None:
    if len(r) == 0:
        print(f"{name:24s}: no returns")
        return
    cum = float((1 + r).prod() - 1) * 100
    dd = max_dd_from_returns(r)
    print(
        f"{name:24s}: cum={cum:+7.2f}% dd={dd:4.2f}% "
        f"active_util={active_ratio*100:4.1f}%"
    )


def vol_parity_weights(ret: pd.DataFrame, active: pd.DataFrame, lookback: int = 12) -> pd.DataFrame:
    weights = pd.DataFrame(0.0, index=ret.index, columns=ret.columns)
    for i in range(len(ret)):
        hist = ret.iloc[max(0, i - lookback):i]
        if len(hist) < 3:
            weights.iloc[i] = active.iloc[i].astype(float)
            continue
        vol = hist.replace(0, np.nan).std()
        inv = 1.0 / vol.replace(0, np.nan)
        inv = inv.fillna(0.0)
        inv[~active.iloc[i].astype(bool)] = 0.0
        s = inv.sum()
        weights.iloc[i] = inv / s if s > 0 else 0.0
    return weights


def main() -> None:
    t0 = time.time()
    btc = btc_returns()
    sol = sol_returns()
    eth = eth_returns()

    m_btc = monthly_series(btc, 7)
    m_sol = monthly_series(sol, 3)
    m_eth = monthly_series(eth, 3)
    months = sorted(set(m_btc.index) | set(m_sol.index) | set(m_eth.index))
    ret = pd.DataFrame(index=months)
    active = pd.DataFrame(index=months)
    util = pd.DataFrame(index=months)
    for name, m in (("btc", m_btc), ("sol", m_sol), ("eth", m_eth)):
        ret[name] = m["ret"].reindex(ret.index).fillna(0.0)
        active[name] = (m["util"].reindex(ret.index).fillna(0.0) > 0).astype(int)
        util[name] = m["util"].reindex(ret.index).fillna(0.0)

    # 1) equal 1/3 idle
    w1 = pd.DataFrame(1 / 3, index=ret.index, columns=ret.columns)
    r = (ret * w1).sum(axis=1).to_numpy()
    print(
        f"equal_1_3_idle          : cum={float((1+r).prod()-1)*100:+7.2f}% "
        f"dd={max_dd_from_returns(r):4.2f}% deployed={(w1*util).sum(axis=1).mean()*100:4.1f}%"
    )

    # 2) active-only equal split
    n_active = active.sum(axis=1).replace(0, np.nan)
    w2 = active.div(n_active, axis=0).fillna(0.0)
    r_active = (ret * w2).sum(axis=1).to_numpy()
    print(
        f"active_equal_split      : cum={float((1+r_active).prod()-1)*100:+7.2f}% "
        f"dd={max_dd_from_returns(r_active):4.2f}% deployed={(w2*util).sum(axis=1).mean()*100:4.1f}%"
    )

    # 3) active volatility parity, several lookbacks
    for lookback in (6, 12, 24):
        w = vol_parity_weights(ret, active, lookback)
        r_vp = (ret * w).sum(axis=1).to_numpy()
        print(
            f"active_vol_parity lb{lookback:02d} : cum={float((1+r_vp).prod()-1)*100:+7.2f}% "
            f"dd={max_dd_from_returns(r_vp):4.2f}% deployed={(w*util).sum(axis=1).mean()*100:4.1f}%"
        )
    w = vol_parity_weights(ret, active, 12)
    r_vp = (ret * w).sum(axis=1).to_numpy()
    for lev in (3, 5):
        r_lev = r_vp * lev
        print(
            f"active_vol_parity 12 {lev}x    : cum={float((1+r_lev).prod()-1)*100:+7.2f}% "
            f"dd={max_dd_from_returns(r_lev):4.2f}%"
        )

    # 4) BTC priority
    rows = []
    w4 = pd.DataFrame(0.0, index=ret.index, columns=ret.columns)
    for j, idx in enumerate(ret.index):
        a = active.loc[idx]
        rvals = ret.loc[idx]
        if a["btc"]:
            rows.append(rvals["btc"])
            w4.loc[idx, "btc"] = 1.0
        elif a[["sol", "eth"]].sum() > 0:
            chosen = a[["sol", "eth"]].astype(bool)
            rows.append(rvals[["sol", "eth"]][chosen].mean())
            w4.loc[idx, chosen[chosen].index] = 1.0 / chosen.sum()
        else:
            rows.append(0.0)
    print(
        f"btc_priority            : cum={float((1+np.array(rows)).prod()-1)*100:+7.2f}% "
        f"dd={max_dd_from_returns(np.array(rows)):4.2f}% deployed={(w4*util).sum(axis=1).mean()*100:4.1f}%"
    )

    # 5) active cap 2: BTC if active, otherwise top 2 active by current return is
    # not allowed (look-ahead). Use BTC + first non-BTC by fixed order.
    rows = []
    w5 = pd.DataFrame(0.0, index=ret.index, columns=ret.columns)
    for idx in ret.index:
        a = active.loc[idx]
        rvals = ret.loc[idx]
        if a["btc"]:
            candidates = ["btc"]
            for c in ("sol", "eth"):
                if a[c]:
                    candidates.append(c)
                    break
        else:
            candidates = [c for c in ("sol", "eth") if a[c]]
        if candidates:
            rows.append(rvals[candidates].mean())
            w5.loc[idx, candidates] = 1.0 / len(candidates)
        else:
            rows.append(0.0)
    print(
        f"active_btc_plus_one     : cum={float((1+np.array(rows)).prod()-1)*100:+7.2f}% "
        f"dd={max_dd_from_returns(np.array(rows)):4.2f}% deployed={(w5*util).sum(axis=1).mean()*100:4.1f}%"
    )

    print("\nmonthly active counts:", flush=True)
    print(active.sum(axis=1).value_counts().sort_index().to_string(), flush=True)
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
