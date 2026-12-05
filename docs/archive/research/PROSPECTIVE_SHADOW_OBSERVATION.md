# Prospective shadow observation

`SHADOW_V1_ETH_HOLD_GATE` is frozen at `shadow-v1-eth-hold-gate-v1`. The
production FCFS allocator remains unchanged, and the observer is
non-intervening: it reads current causal state, computes the existing frozen
shadow-v1 recommendation, and writes a structured observation only.

The observer is live-only. Historical replay disables it by default, and a
historical replay after this commit is not prospective evidence. Historical
events must not be backfilled as prospective observations. Forward evidence is
eligible only after this observer code is genuinely deployed in production.

The observer does not make an OOS performance claim and does not place, cancel,
or modify exchange orders.
