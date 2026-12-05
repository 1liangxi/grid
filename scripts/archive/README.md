# Historical Script Archive

The scripts in this directory are historical, non-current diagnostics retained
for research and process traceability. They are not current operational
entrypoints. Do not run them blindly against live services or credentials.

## Diagnostics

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

These files had no current imports, CLI/operator references, test references,
or canonical/reproducibility bindings in the B4 audit. Their historical paths
and source bytes are retained by Git rename history.

New scripts should not be written directly into this archive. Any network or
data operation requires a fresh review before execution.
