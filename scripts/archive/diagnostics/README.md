# Archived Diagnostic Probes

Ten one-off connectivity and data-source probes, archived before the 2026-09-12
pass and unchanged by it:

- `probe_blockchair.py`
- `probe_defillama_dex.py`
- `probe_defillama_fees.py`
- `probe_dex_pairs.py`
- `probe_etherscan.py`
- `probe_gas_api.py`
- `probe_sol_ohlcv.py`
- `probe_sol_usdc.py`
- `probe_xrp.py`
- `tmp_dexpaprika_probe.py`

These were used to check whether a third-party endpoint was reachable and what
shape its data had. They are retained for traceability, not as current
operational commands.

Status: `HISTORICAL`. They are not imported by anything, are not part of the
test suite, and nothing in the runtime or replay path depends on them. The
scripts that remain on the current surface may still read the data these probes
helped identify, but the probes themselves are not required.

For the research-script archive added on 2026-09-12, see
[`../research/README.md`](../research/README.md).
