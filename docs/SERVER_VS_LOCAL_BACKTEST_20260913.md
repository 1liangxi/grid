# Server-Deployed vs Local-HEAD Backtest — 2026-09-13

**Status: `CURRENT_SUPPORT`.** A measurement, not authority. It states what two
code versions produced on identical inputs, and what the server is actually
running. It is **not** an out-of-sample claim and **not** a promotion decision.

Prompted by `docs/DECISIONS.md` D9, whose open question 1 was *"what version
actually runs on the server"*. This page answers that by looking, and measures
what the answer costs.

## 1. Question and answer

> Run the server-deployed code and the current local `HEAD` code over
> 2020-2022 and 2023-2026 on the same data, and compare.

| Window | Code | Return | Max DD | Final equity | Fills | Grid s/s | Trend s/s | Errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2020-01-01 → 2022-12-31 | local `HEAD` | **−16.4645 %** | **−51.0341 %** | 334.1422 | 1601 | 68 / 68 | 34 / 33 | 0 |
| 2020-01-01 → 2022-12-31 | **server deployed** | **+12.6201 %** | **−29.4148 %** | 450.4803 | 489 | 55 / 55 | 30 / 25 | 17 |
| 2023-01-01 → 2026-08-16 | local `HEAD` | **+118.3509 %** | **−14.3152 %** | 873.4035 | 2368 | 97 / 97 | 47 / 47 | 0 |
| 2023-01-01 → 2026-08-16 | **server deployed** | **+89.7472 %** | **−18.4687 %** | 758.9888 | 1306 | 150 / 150 | 61 / 51 | 107 |

**Neither version dominates, and the gap is not small.** On 2020-2022 the
deployed version returns `+12.62 %` where `HEAD` returns `−16.46 %` — a
**29.1 percentage-point** swing, and `HEAD`'s `−51.03 %` drawdown is 21.6 points
worse. On 2023-2026 the ordering reverses: `HEAD` returns `+118.35 %` against the
deployed `+89.75 %`, a **28.6 point** advantage, with a 4.2-point better
drawdown.

Both windows are mock-execution replays and both reuse a development window, so
neither column is a performance claim. What they establish is that **the
deployed system and the repository are different strategies in behaviour, not
merely different in safety**, and that the difference is large enough to matter
in both directions.

## 2. Method — only the code differs

The comparison is a code-only A/B. Both sides were given byte-identical inputs;
nothing else was varied.

| Input | Identity | Shared? |
| --- | --- | --- |
| `data/market.db` | 2.41 GB, the local authoritative input | yes — one file, junctioned |
| `output/dataset_cache/{BTC,ETH,SOL}USDT.pkl` | `2a7221ef…`, `63a51a63…`, `b669330f…` | yes — byte-identical to the canonical manifest hashes |
| `live_config.json` | local copy, 3757 B | yes |
| `output/eth_semantic_history.csv` | SHA-256 `d5cbe676…680d7932` | yes |
| `output/live_models/` | local model set | yes |
| Code | local `HEAD` `7b81099` vs the server's working tree | **no — this is the variable** |

Each version was run with **its own defaults**, which is the honest reading of
"what does each version do": the deployed CLI accepts only `--start`/`--end`,
while `HEAD` defaults to `--execution-profile legacy_mock_compatible`.

The server's code was copied **to** this machine with `scp` (a read-only
operation on the server), placed in a scratch directory that junctions to
`data/`, and executed here. **Nothing was written to the server** — D9's
read-only constraint was honoured, and no backtest could have run there anyway:
the server has no `market.db` (see §6).

### Verification that the harness is sound

The local `HEAD` 2023-2026 run reproduces `docs/BASELINE_MEASUREMENT_20260912.md`
§6 **exactly**: `+118.3509 %`, `−14.3152 %`, final equity `873.4035`, 2368 fills,
grid 97/97, trend 47/47, 0 errors — and the same counts as the recorded
`baseline-record.json`. An independent prior session produced those digits. The
harness therefore measures what the repository already agreed it measures.

## 3. Where the difference comes from

Closed-leg `contribution_usd` by strategy. These are additive currency amounts,
not percentages on a common base.

### 2023-2026

| Strategy | local `HEAD` | server deployed | Difference |
| --- | ---: | ---: | ---: |
| `BTC_grid` | +274.57 (55 legs) | +27.30 (37 legs) | **−247.27** |
| `BTC_trend` | +73.25 (23) | +84.31 (23) | +11.06 |
| `ETH_grid` | +111.90 (34) | **absent** | **−111.90** |
| `ETH_trend` | +47.92 (11) | +24.10 (12) | −23.82 |
| `SOL_grid` | −53.24 (8) | +261.38 (**113**) | **+314.62** |
| `SOL_trend` | +19.00 (13) | +11.20 (16) | −7.80 |

### 2020-2022

| Strategy | local `HEAD` | server deployed | Difference |
| --- | ---: | ---: | ---: |
| `BTC_grid` | −150.69 (31 legs) | −115.31 (29 legs) | +35.38 |
| `BTC_trend` | +61.65 (20) | +63.96 (14) | +2.31 |
| `ETH_grid` | +0.60 (35) | **absent** | −0.60 |
| `ETH_trend` | +11.01 (8) | +35.22 (8) | +24.21 |
| `SOL_grid` | +2.80 (2) | +15.17 (26) | +12.37 |
| `SOL_trend` | +8.77 (6) | +71.78 (4) | +63.01 |

**Three structural differences account for most of it.**

1. **The SOL grid barely trades in `HEAD` and trades constantly in the deployed
   version** — 8 legs versus **113** over 2023-2026, and 2 versus 26 over
   2020-2022. This single line is a **+314.62 USD** swing, the largest in the
   table. It is consistent with the deployed replay engine's own comments: the
   old SOL signal exposed neither `width` nor `rng72`, so the engine fell back to
   a **fixed 3 % grid**, and the old low-frequency loop never closed a grid at
   its weekly/3-day boundary.
2. **The deployed version runs no ETH grid at all**, in either window, while
   `HEAD` runs 34-35 legs. The ETH grid contributes `+111.90` over 2023-2026.
3. **`HEAD`'s BTC grid is far more selective and, on the later window, far more
   profitable** — 55 legs / `+274.57` against 37 legs / `+27.30`. On 2020-2022
   both lose, but `HEAD` loses more (`−150.69` from 9 `disaster_stop`s). This
   corroborates the existing ledger row
   `btc-grid-pre2023-bottleneck-is-disaster-inventory` (`SUPPORTED`): the
   pre-2023 BTC bottleneck is disaster inventory, and it is visible in both
   columns.

### The error counts are not cosmetic

The deployed engine recorded **107 tick errors** over 2023-2026 and **17** over
2020-2022; `HEAD` recorded **0** in both. The two engines fail differently: the
old replay loop catches a tick exception, appends an `error` event and carries
on, whereas `HEAD` fails closed and aborts the replay. The deployed column is
therefore a result computed *across* 107 swallowed failures, which makes it the
less trustworthy of the two as a measurement — independently of which number is
higher.

Runtime differs too: 1924.6 s versus 1525.8 s over 2023-2026, so the deployed
code is ~26 % slower on the longer window, consistent with per-call work that
scales with window length.

## 4. Which code the server actually runs

This closes D9's open question 1, and the answer is **not** what the marker file
says.

| Fact | Value | How it was established |
| --- | --- | --- |
| Server `HEAD` | `3bcf011` "fix: detect native SL fill mid-run", branch `master` | `git rev-parse` |
| Server history | `3bcf011` → `b0ecfd5` → `b07fe87`; **no remotes configured** | `git log`, `git remote -v` |
| Working tree | **DIRTY** — every `live_trading/*.py` modified relative to its own `HEAD` | `git status --short` |
| `DEPLOYED_COMMIT` file | `67aabfb` | read from the server |
| Is `67aabfb` in the server's repo? | **No** — `fatal: Not a valid object name` | `git cat-file -t` |
| Do the running bytes match `67aabfb`? | **No.** `engine.py` `1a3a19f6…` vs `67aabfb`'s `1906046d…`; same for `replay_engine.py`, `execution.py`, `state.py` | `git hash-object --no-filters` |

So `DEPLOYED_COMMIT` records the **label** the deployment was made under, not
the bytes that run. The file's mtime (2026-08-20 18:13:30) is *after* the
process started (18:11:40), and the code files' mtime is 18:08:54 — the same
timestamp as commit `67aabfb`'s own date. The most economical reading is that a
**working tree** carrying uncommitted changes was deployed at `67aabfb`'s HEAD,
which is why neither the commit nor the server's `HEAD` describes the bytes.

**The deployed `live_trading/` code exists nowhere in this repository.** Every
server `live_trading/*.py` file was hashed and searched against **all** local
refs (`git log --all --find-object`): **no commit on any branch contains any of
them.** The deployed engine cannot be reconstructed from this repository, and
D9's statement that there is "no deployment procedure and no record of what
version is deployed" is confirmed rather than resolved.

The `weekend_grid_bot/` half *is* traceable, and the answer is the worse one:
`sodex_client.py` (`abcb4d0b…`), `grid.py` (`131b6350…`) and `config.py`
(`1fecf0ad…`) are **byte-identical to `e80c45f`**, the first commit — the
sanitized snapshot itself. The deployed client is the *unfixed* one, which is
exactly what D9 predicted from the local-only deployment archive without being able to see the
server.

### The server is trading live

| Evidence | Value |
| --- | --- |
| Process | PID <REDACTED>, `python -m live_trading.run_live --live --loop` |
| Started | 2026-08-20 18:11:40, uptime 23 d 21 h at inspection |
| `runtime.dry_run` | **`False`** |
| `runtime.live_confirm` | **`True`** |
| `runtime.dashboard_host` | `'0.0.0.0'` |
| Log | `/tmp/gridbot_live_67aabfb.log`, 45 MB, written seconds before inspection |

This machine cannot trade (`dry_run=True`, `live_confirm=False`), so at the time
of measurement the **only live-enabled deployment in this project is the server,
and it is running code that is neither `HEAD` nor its own `DEPLOYED_COMMIT`**.
That is a statement about version control, not about profitability: §1 shows the
deployed strategy is not simply worse — it was *better* on 2020-2022.

## 5. Limitations

- **Reused development window.** 2023-2026 is the window the strategy was
  developed on. This is `DEVELOPMENT_REUSE`, not out-of-sample evidence, exactly
  as `docs/REPLAY_DATA_PROVENANCE_20260912.md` requires for the baseline.
- **Mock execution.** No real fills, funding, or partial fills are modelled
  beyond the replay's own semantics. Neither column is a live-trading forecast.
- **2020-2022 is partly truncated.** The shared session cache's first grid
  session is **2020-09-19** (35 sessions in 2020), and the 1 h/1 d tables begin
  2020-01-01 — so MA200 warm-up suppresses early trend signals and the first
  ~8.5 months carry no grid sessions. **Both versions face this identically**, so
  the comparison stands, but the window's absolute figures are not a clean
  two-year measurement.
- **Cross-version runner.** The server code ran under this machine's Python
  3.12.10; the server itself runs 3.10.12. A library-level difference is
  possible, though both replay engines and their shared `scripts/` dependencies
  executed without incident.
- **One environment, one run per cell.** No seed or repeat variation was
  measured; the replays are deterministic in-process simulators.

### An environment limit, recorded because it cost three attempts

The deployed code over 2023-2026 was killed **three times** by Windows memory
exhaustion before completing: exit code `0xFFFFFFFF`, no traceback, no report.
The cause was measured, not guessed — the machine's **system commit charge was
exhausted** (`commit_free` 0.6-3.2 GB against a 27.4-28.4 GB limit, with
physical free memory at 1.4-2.4 GB), and peak usage of the run itself was
**923.7 MB RSS / 1678.7 MB pagefile**. The fourth attempt succeeded with the same
command and peak memory. This is a property of the machine, **not a defect in the
server code**, and the run is reproducible given headroom.

## 6. Why no backtest ran on the server

The server has no market database. `<DEPLOY_DIR>` contains `live_trading/`,
`weekend_grid_bot/`, `scripts/`, `output/`, `.venv/` and `live_config.json` —
and **no `data/` directory and no `market.db`** anywhere. Both replay engines
resolve `data/market.db` from their package root, so neither can replay history
there. The server runs live against the exchange API; it has never been a replay
host.

## 7. Reversal / rerun

Records, exact commands, report digests, per-run stdout/stderr and memory
heartbeats are local-only under `.local-evidence/server-compare/` (gitignored):

| Artifact | Contents |
| --- | --- |
| `run_compare.py` | the four-run harness; reproduces the main table |
| `rerun_server_B.py` | instrumented retry for the memory-limited cell |
| `summarize.py` | the comparison tables in §1 and §3 |
| `identify_server_code.py` | the blob-identity work in §4 |
| `runs/<label>/record.json` | command, exit code, duration, report SHA-256, metrics |
| `server-code/` | the fetched server tree; `server-code-identity.json` has the blob map |

Rerun a cell:

```bash
python -m live_trading.replay_engine --start 2023-01-01 --end 2026-08-16 \
  --execution-profile legacy_mock_compatible --report-path <out>/report.json
# server side: same command WITHOUT --execution-profile, from the server tree
```

The server tree must be re-fetched with `scp`; it is not reproducible from Git,
for the reason in §4.
