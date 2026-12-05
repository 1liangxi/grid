"""Portfolio return calc: 5000u, 5x leverage, compound vs not."""

from __future__ import annotations

import math


def main() -> None:
    balance = 5000.0
    leverage = 5.0
    util = 0.50  # grid notional utilisation
    scale = leverage * util  # nominal return -> balance return multiplier

    # blind returns (notional %) 2023-2026 (~3.6y), per coin
    coins = {
        "BTC": 39.1,
        "SOL": 16.3,
        "ETH": 12.48,
    }
    years = 3.6
    print(f"balance={balance} leverage={leverage}x util={util*100:.0f}% "
          f"(balance mult {scale:.2f}x)")
    print(f"blind window: {years:.1f} years (2023-01 ~ 2026-08)")

    # per-coin annualised balance return
    print("\n=== per-coin (whole balance on one coin) ===")
    ann = {}
    for name, nom in coins.items():
        bal = (1 + nom / 100 * scale) ** (1 / years) - 1
        ann[name] = bal
        print(f"  {name}: notional {nom:+.1f}% -> balance "
              f"{(nom/100*scale)*100:+.1f}% (3.6y) -> annualised {bal*100:+.1f}%")

    # equal-split portfolio (1/3 balance each, all deployed concurrently)
    print("\n=== equal split (1/3 balance per coin) ===")
    port_bal = sum(coins[c] / 100 * scale for c in coins) / 3
    port_ann = (1 + port_bal) ** (1 / years) - 1
    print(f"  concurrent: balance return (3.6y) {port_bal*100:+.1f}% -> "
          f"annualised {port_ann*100:+.1f}%")

    # rotation: 50.3% of time at least one coin calm -> deploy one coin
    rot_util = 0.503
    rot_scale = leverage * rot_util
    # if rotating, we deploy the calm coin; assume avg of per-coin notional returns
    avg_nom_ann = sum((1 + c / 100) ** (1 / years) - 1 for c in coins.values()) / 3
    rot_bal_ann = avg_nom_ann * rot_scale
    print(f"  rotation (50.3% util): annualised balance {rot_bal_ann*100:+.1f}%")

    # compound vs simple to end-2026-12-30 (~4.3 months) and 3.6y
    for horizon, hy in (("to 2026-12-30 (~4.3mo)", 4.3 / 12), ("3.6y", years)):
        print(f"\n=== {horizon} ===")
        for label, r_ann in (("equal-split", port_ann), ("rotation", rot_bal_ann)):
            compound = (1 + r_ann) ** hy - 1
            simple = r_ann * hy
            print(f"  {label:12s}: compound {compound*100:+.2f}%  "
                  f"not-compound {simple*100:+.2f}%")
    print("\nnote: notional returns are blind-test 2023-26; util=50% grid capital "
          "occupancy (weekly/3d deployment only); fees already deducted in backtests")


if __name__ == "__main__":
    main()
