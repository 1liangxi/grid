"""Baseline: settled 3-coin strategy, balance annualised, and what 100%/yr
requires in notional-return / leverage terms."""

from __future__ import annotations


def main() -> None:
    years = 3.6  # blind window 2023-01 ~ 2026-08
    coins = {"BTC": 39.1, "SOL": 16.3, "ETH": 12.48}  # notional %, blind
    print(f"blind window {years:.1f}y; notional returns:")
    for name, nom in coins.items():
        ann = (1 + nom / 100) ** (1 / years) - 1
        print(f"  {name}: {nom:+.1f}% notional -> {ann*100:+.2f}%/yr notional")

    # balance annualised for leverage x util combos
    print("\nbalance annualised (notional ann x lev x util):")
    for lev, util in ((5, 0.5), (5, 0.7), (3, 0.5), (10, 0.3)):
        mult = lev * util
        for name, nom in coins.items():
            ann = (1 + nom / 100) ** (1 / years) - 1
            print(f"  {name} lev={lev}x util={util*100:.0f}%: "
                  f"{ann*100*mult:+.1f}%/yr balance")

    # equal-split portfolio
    avg_ann = sum((1 + c / 100) ** (1 / years) - 1 for c in coins.values()) / 3
    print(f"\nequal-split avg notional ann: {avg_ann*100:+.2f}%/yr")
    for lev, util in ((5, 0.5), (5, 0.7)):
        print(f"  lev={lev}x util={util*100:.0f}%: {avg_ann*100*lev*util:+.1f}%/yr balance")

    # rotation: >=1 calm 50.3% of time
    rot_util = 0.503
    print(f"\nrotation (util {rot_util*100:.0f}%, deploy calm coin): "
          f"{avg_ann*100*5*rot_util:+.1f}%/yr balance (5x)")

    # what notional ann is needed for 100%/yr balance at given lev*util
    print("\nnotional ann needed for 100%/yr balance:")
    for lev, util in ((5, 0.5), (5, 0.7), (5, 0.9), (10, 0.5)):
        need = 1.0 / (lev * util)  # annual multiplier needed on notional
        total = (1 + need) ** years - 1
        print(f"  lev={lev}x util={util*100:.0f}%: need {need*100:.0f}%/yr notional "
              f"= {total*100:.0f}% over {years:.1f}y")


if __name__ == "__main__":
    main()
