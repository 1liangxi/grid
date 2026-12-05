"""Rolling out-of-sample stability and bootstrap for the frozen portfolio."""

from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from backtest_portfolio_allocation import (  # noqa: E402
    btc_returns,
    eth_returns,
    max_dd_from_returns,
    monthly_series,
    sol_returns,
    vol_parity_weights,
)


def trailing_cum(series: pd.Series, months: int) -> pd.Series:
    return series.rolling(months, min_periods=months).apply(
        lambda x: float((1 + x).prod() - 1), raw=True
    )


def block_bootstrap(returns: np.ndarray, block_size: int, n_sim: int, seed: int):
    rng = np.random.default_rng(seed)
    n = len(returns)
    n_blocks = int(np.ceil(n / block_size))
    cums = []
    dds = []
    for _ in range(n_sim):
        starts = rng.integers(0, max(1, n - block_size + 1), size=n_blocks)
        sample = np.concatenate([returns[s:s + block_size] for s in starts])[:n]
        eq = (1 + sample).cumprod()
        peak = np.maximum.accumulate(eq)
        cums.append(float(eq[-1] - 1) * 100)
        dds.append(float(np.max((peak - eq) / peak) * 100))
    return np.array(cums), np.array(dds)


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

    w = vol_parity_weights(ret, active, 12)
    port = (ret * w).sum(axis=1)

    print("=== rolling 6-month returns (active vol parity) ===", flush=True)
    r6 = trailing_cum(port, 6)
    for idx, val in r6.dropna().items():
        print(f"  {idx}: {val*100:+7.2f}%", flush=True)
    print("\n=== rolling 12-month returns ===", flush=True)
    r12 = trailing_cum(port, 12)
    for idx, val in r12.dropna().items():
        print(f"  {idx}: {val*100:+7.2f}%", flush=True)

    last6 = port.iloc[-6:]
    print(
        f"\nrecent 6-month return: {float((1+last6).prod()-1)*100:+.2f}%",
        flush=True,
    )

    cums, dds = block_bootstrap(port.to_numpy(), block_size=3, n_sim=2000, seed=123)
    print("\n=== 3-month block bootstrap (active vol parity) ===", flush=True)
    print(
        f"cum p5={np.percentile(cums,5):+.2f}% p50={np.percentile(cums,50):+.2f}% "
        f"p95={np.percentile(cums,95):+.2f}%",
        flush=True,
    )
    print(
        f"dd  p5={np.percentile(dds,5):.2f}% p50={np.percentile(dds,50):.2f}% "
        f"p95={np.percentile(dds,95):.2f}%",
        flush=True,
    )
    print(f"\ndone in {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
