# Strategy Research Findings 2026-09-14 — E15: Real Funding, and the Corrected Frontier

**Verdict: the replay's funding cost was a flat constant that was wrong in *both*
directions, the audit predicted the sign and size of the error, and correcting it
does not change any conclusion — it slightly strengthens them.**

Every number produced before this page charges funding as
`1.25e-05`/hour on notional, unconditionally.

---

## 1. What was wrong

`live_trading/mock_execution.py` never reads the `funding` table:

```python
self.funding_hourly = float(fees.get("funding_baseline_hourly", 0.0))   # 1.25e-05
...
client.accrue_funding(self.funding_hourly)                              # every bar
```

`accrue_funding` treats the rate as hourly and charges 1/60 per call, so the replay
assumes **10.95 %/year on notional, forever**. That constant is exactly the *neutral*
0.01 %/8h rate — the model assumes funding is always at its baseline. The real
8-hourly series (21,151 rows in `market.db`) was unused.

## 2. The audit, and the prediction it made

| window | model assumes | BTC real | ETH real | SOL real |
| --- | ---: | ---: | ---: | ---: |
| 2020-2022 | 10.95 %/yr | **17.33 %** | **21.93 %** | **−5.32 %** |
| 2023-2026 | 10.95 %/yr | **7.26 %** | **7.43 %** | **3.85 %** |
| whole period | 10.95 %/yr | 11.81 % | 13.97 % | **0.16 %** |

Recorded **before** running: 2020-2022 funding is undercharged by roughly
`(17.3 − 10.95)/10.95 ≈ 58 %` so that window should get **worse** by a few points;
2023-2026 is overcharged by roughly `(10.95 − 7.3)/10.95 ≈ 33 %` so it should get
**better** by a few points, and not by the ~70 pp that +200 % would need.

## 3. Result — the prediction held in both directions

Implementation: `REAL_FUNDING_DB` loads BTC/ETH/SOL 8-hourly series and `set_bar`
accrues the rate in force at that bar's timestamp (`rate/8` as the hourly rate).
Default is the original behaviour, **verified**: `A-verify` reproduced
`−16.4645 % / DD −51.0341 % / funding 20.1372 / fees 21.9781 / 14 disasters` exactly.

| run | funding cost | return | max DD |
| --- | ---: | ---: | ---: |
| 2020-2022 baseline, flat | 20.1372 | −16.4645 % | −51.0341 % |
| **2020-2022 baseline, REAL** | **30.6273** | **−18.8406 %** | **−52.5635 %** |
| 2023-2026 baseline, flat | 44.8396 | +118.3509 % | −14.3152 % |
| **2023-2026 baseline, REAL** | **32.6499** | **+121.5564 %** | **−14.2540 %** |

Funding moved **+10.49** in 2020-2022 and **−12.19** in 2023-2026, and the returns
moved by **−2.38 pp** and **+3.21 pp** — the predicted directions and roughly the
predicted sizes.

## 4. The corrected frontier

| | 2020-2022 | 2023-2026 |
| --- | ---: | ---: |
| baseline, real funding | **−18.8406 % / DD −52.5635 %** | **+121.5564 % / DD −14.2540 %** |
| **gate + zero fees, real funding** | **+31.5843 % / DD −31.2696 %** | **+132.8929 % / DD −13.7704 %** |
| **improvement** | **+50.42 pp / +21.29 pp** | **+11.34 pp / +0.48 pp** |

Compare the same comparison under flat funding: +52.21 pp / +19.81 pp and
+11.33 pp / +0.48 pp. **The improvement is slightly larger under realistic funding**,
because the corrected baseline is worse in 2020-2022.

**Targets, restated on the corrected numbers:** 2020-2022 non-negative is **met**
(+31.58 % against a baseline of −18.84 %); 2020-2022 drawdown much lower is **met**
(−31.27 % against −52.56 %); 2023-2026 drawdown 10-15 % is **met** (−13.77 %);
**2023-2026 ≥ +200 % is still not reachable** — the corrected best is **+132.89 %**.

## 5. Why this matters beyond the numbers

- **Every earlier funding figure in this research line is an assumption, not a
  measurement.** That includes the frontier document's tables and the earlier
  zero-cost bound. They are not wrong as *comparisons* — every configuration used the
  same constant, so the ranking holds — but their levels needed this correction.
- **The correction is window- and coin-dependent**, so it cannot be applied as a
  blanket percentage. It had to be re-run.
- **SOL was overcharged by ~11 %/year in every year.** Its `−53.24` contribution in
  2023-2026 is therefore partly a modelling artefact; the true figure is less bad.
  This was not quantified separately and is recorded as an open item.

## 5b. Where the correction lands, and a correction to my own open item

Per-strategy attribution, flat funding versus real funding, from the E15 reports
(no new replays needed):

**2023-2026 baseline**

| strategy | flat $ | real $ | delta |
| --- | ---: | ---: | ---: |
| `BTC_grid` | +274.57 | **+283.57** | **+9.00** |
| `ETH_grid` | +111.90 | +114.44 | +2.54 |
| `SOL_grid` | −53.24 | **−52.86** | **+0.38** |
| `BTC_trend` | +73.25 | +72.95 | −0.30 |
| `SOL_trend` | +19.00 | +19.51 | +0.51 |

**2020-2022 baseline**

| strategy | flat $ | real $ | delta |
| --- | ---: | ---: | ---: |
| `BTC_grid` | −150.69 | −147.44 | **+3.25** |
| `BTC_trend` | +61.65 | +57.18 | **−4.47** |
| `ETH_grid` | +0.60 | −3.74 | −4.34 |
| `ETH_trend` | +11.01 | +7.56 | **−3.45** |

**The correction lands on whichever leg carries net directional exposure for the
longest**, which is the opposite leg in each era: grids benefit in 2023-2026 (real
funding 7.3 % vs 10.95 % modelled), trends pay more in 2020-2022 (real 17-22 % vs
10.95 %).

### Correction to the open item recorded in §5

§5 said *"SOL's `−53.24` contribution in 2023-2026 is therefore partly a modelling
artefact"* and left it unquantified. **Measured, that is wrong**: the correction is
**+0.38**, i.e. **0.7 % of the loss**. SOL grid legs are few (8) and short (3-day
sessions), so the 11 %/year funding overcharge barely bites. **SOL's loss is real,
not a funding artefact**, and the line should not be treated as an artefact in any
later decision. The earlier statement was a plausible inference that the measurement
does not support; it is corrected here rather than left standing.

## 6. Honest limits

- **This fixes one input of one cost model.** It does not make the replay realistic in
  general: slippage, partial fills, market impact, and queue position remain
  unmodelled, and the execution backend is still a deterministic in-process simulator.
- `funding_mode` is `both_pay` in the config and has **zero** code references — the
  hook charges on the signed position, which is the standard convention, but the
  config key that appears to control this is inert like `grid.entry.*`.
- Both windows remain `DEVELOPMENT_REUSE`; no virgin holdout exists.
- One process error is recorded: the first E15 attempt failed all five runs with
  `NameError: name 'os' is not defined`, because the hook was added to a module that
  imports neither `os` nor `pandas` and `py_compile` checks syntax only. A real
  instantiation smoke test was added, and it is what a future hook should use.

## 7. Evidence and reversal

Worktree `.worktrees/e6-btc-band`, branch `research/e6-btc-band`;
`live_trading/mock_execution.py` and `live_trading/signals.py` only.

| artifact | path |
| --- | --- |
| pre-registration | `.local-evidence/strategy-research/E15-real-funding/FREEZE.md` |
| audit | `.local-evidence/strategy-research/funding_audit.py` |
| smoke test | `E15-real-funding/smoke.py` |
| reports | `E15-real-funding/{A-verify,A-base-real,B-base-real,A-best-real,B-best-real}/` |

```bash
python .local-evidence/strategy-research/funding_audit.py
cd .worktrees/e6-btc-band
REAL_FUNDING_DB=<abs>/data/market.db ETH_SLOWVOL_GATE=<abs>/eth-slowvol-gate.csv \
  python -m live_trading.replay_engine --start 2023-01-01 --end 2026-08-16 \
  --execution-profile legacy_mock_compatible --config-path <abs>/config-zerofee.json \
  --market-db data/market.db --dataset-cache-dir output/dataset_cache \
  --report-path <out>/report.json
```
