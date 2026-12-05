# Research Task Playbook

This answers three questions in one place, because the answers were previously
spread across `AGENTS.md`, `docs/AI_OPERATING_CONTRACT.md`,
`docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` and
`docs/RESEARCH_SELECTION_GOVERNANCE.md`, and no single page said *what a research
task looks like end to end*.

The protocol remains the authority for research *method*. This page is the
authority for research *procedure*: what to do, what will stop you, and what you
must leave behind.

---

## 1. What an agent does first

Nothing in this repository can verify that an agent read anything, so the first
step is a convention rather than a check. It is nonetheless the step that decides
whether the work is useful:

**Read, in this order** (from `AGENTS.md`):

| # | Document | Why |
| --- | --- | --- |
| 1 | `docs/AGENT_HANDOFF.md` | what changed recently, what is settled, what wastes your time |
| 2 | `docs/README.md` | index and routing |
| 3 | `docs/CURRENT_AUTHORITY.md` | which document wins when two disagree |
| 4 | `docs/AI_OPERATING_CONTRACT.md` | the operating rules; `AGENTS.md` only summarises them |
| 5 | `docs/DECISIONS.md` | why things are the way they are — check before assuming something odd is an oversight |
| 6 | `docs/DOCUMENTATION_TRUTH_MAP.md` | how far each document's claims were verified |
| 7 | `docs/CURRENT_STATE_INVENTORY.md` | measured counts |
| 8 | `docs/research_evidence_index.json` | evidence identities |
| 9 | **`docs/research_findings_ledger.json`** | **what has already been concluded and already been refuted** |

Step 9 is the one that changes outcomes. The ledger holds 50 conclusions, 30 of
them `REFUTED`. An agent that skips it may spend a full experiment re-testing
something the repository already knows does not work.

**Then run one command**, which is the first step with teeth:

```bash
python scripts/repo_guard.py preflight
```

It reports where you are, whether the tree is clean, whether there is unexplained
local state, and whether you are about to do isolated work in the wrong place.

**It is read-only and safe to run first.** No file writes, no network, no
subprocess other than `git`, and only read-only git queries — `repo_guard.py`'s
module docstring states this and gives a one-line `grep` that re-verifies it. That
sentence is here because an agent onboarding against an earlier version of this
page **declined to run it**, on the reasonable grounds that the page told it to
run a command without saying whether the command writes, and measured state by
hand instead. A first step an agent cannot safely take is not a first step.

---

## 2. The flow of a strategy research task

Research method is `docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md` §6. This is the
same loop with the repository's gates attached:

| Step | What you do | What the repository does about it |
| --- | --- | --- |
| 0 | Read the nine documents above | nothing — convention |
| 1 | `python scripts/repo_guard.py preflight` | reports location and local state |
| 2 | Create a worktree: `git worktree add .worktrees/<task>` | **`main_workspace_detection` FAILS** if you change the strategy surface in the main workspace |
| 3 | Choose a development surface; diagnose one mechanism; state one hypothesis | — |
| 4 | **Freeze the candidate** (rules, thresholds, window, metrics, stop conditions) *before* reading results | — |
| 5 | Evaluate once, under a declared evidence class (`DEVELOPMENT_REUSE`, `CROSS_WINDOW_ROBUSTNESS`, `VERIFIED_HISTORICAL_OOS`, `PROSPECTIVE_OOS`) | a reused window does not become OOS by being called validation |
| 6 | Decide: adopt for further research / reject / keep as candidate | a `PROMOTE` claim needs a validated selection plan — `tools/research_selection.py` + `artifacts/experiments/selection.schema.json` |
| 7 | Write the result up | **`build_findings_ledger.py --check` FAILS** on a findings document with no ledger row |
| 8 | Add one ledger row per conclusion | verdict, and **evidence is required** — a row with no evidence is rejected |
| 9 | Record what became of every script you added | **`build_research_artifact_ledger.py --check` FAILS** on an undeclared new script |
| 10 | Decide about local output: ignore it, delete it under §4, or allowlist it | **`local_scratch_surface` FAILS** on untracked-and-unignored paths |
| 11 | Run the full checklist from `AGENTS.md` §"Before you commit" | seven commands; all run in CI except the two local-state checks |
| 12 | Commit on the worktree branch | — |

**One bounded experiment at a time** (protocol §7). Do not chain feature → threshold
→ mechanics → exit search on the same evaluation history and call the output
independently validated.

---

## 3. Will it touch live trading code?

**It will touch the engine's code. It cannot reach production.** Both halves of
that sentence matter.

**Why it touches the engine at all.** A strategy candidate *is* a code change —
that is what a candidate is here. Research that could not edit `live_trading/`
could not produce a candidate. Forbidding it would not make the repository safer;
it would make it useless.

**What actually protects production — four independent things:**

1. **`HEAD` is not production.** Live trading runs on a server, on a version from
   before the safety work (`docs/DECISIONS.md` D9). **The repository contains no
   deployment procedure and no record of what is deployed.** So a local code
   change has no path to production at all. This is accidental protection, and it
   is also a hazard — see §5.
2. **This machine cannot place an order.** `live_trading/run_live.py:55-59`
   requires **both** `--live` and `runtime.live_confirm = true`; the local
   `live_config.json` has `dry_run = True` and `live_confirm = False`. `AGENTS.md`
   forbids using a live account to validate a code change in any case.
3. **Isolation is enforced by kind of change.** `main_workspace_detection` fails
   when the long-term main workspace has uncommitted changes to
   `live_trading/**`, `weekend_grid_bot/**`, `analysis/**`, their tests,
   `live_config.json` or `settings.env`. Research on the engine happens in a
   worktree, where it cannot mix with the irreplaceable local state.
4. **Promotion is a separate, governed act.** A candidate does not become
   production by being committed. `docs/RESEARCH_SELECTION_GOVERNANCE.md` requires
   a frozen selection plan for a promotion claim, validated by
   `tools/research_selection.py`. The production baseline (BTC B0 / ETH causal C9
   / bilateral D20-D5, allocator `K=1`) is unchanged by research.

**What does *not* stop it, stated plainly:** nothing prevents an agent from
editing engine semantics inside a worktree. The protection is the evidence
discipline — frozen candidate, one changed variable, declared evidence class, and
a promotion decision — not a module boundary.

**The live/research boundary in the code is real but porous, and it is declared.**
Ten `scripts/backtest_*.py` files are imported by the live path at module import
time; `scripts/check_doc_truth.py`'s `LIVE_SURFACE_IMPORTS` enumerates them and
fails on a new crossing. Each carries a header banner. Editing one of those files
is editing a live dependency, whatever the name suggests.

---

## 4. How the next agent continues on your work

This is the handoff chain, in the order the next agent meets it:

| Layer | Artifact | Enforced? |
| --- | --- | --- |
| Orientation | `docs/AGENT_HANDOFF.md`, `docs/DECISIONS.md` | no — curated prose |
| **Conclusions** | **`docs/research_findings_ledger.json`** | **yes** — a findings document with no row fails CI |
| Artifacts | `docs/research_artifact_ledger.json` | yes — an undeclared new script fails CI |
| Documents | `docs/document_status.json` | yes — an unclassified document fails CI |
| Evidence identity | `docs/research_evidence_index.json` | tested, not complete |
| The code itself | the worktree branch, or a merged commit | no |

**The minimum you must leave behind is one ledger row per conclusion.** That is
the only layer that is both enforced and readable as "what was learned". The
row must carry the question, the verdict, and evidence — and the verdict that
earns its keep is `REFUTED`.

**What this chain does not yet do**, so you know the limits:

- It indexes conclusions for documents whose *name* says they report findings
  (`*FINDINGS*`, `STRATEGY_RESEARCH_<date>`). A conclusion written only inside a
  handoff, a status note, or a commit message is not indexed. The trigger was
  widened on 2026-09-13 after it leaked two dated research logs; two of those
  remain uncited and `--check` prints the count.
- `docs/AGENT_HANDOFF.md` is curated by hand. Nothing requires an agent to update
  it, so the ledger, not the handoff, is the reliable layer.
- A research *branch* is not indexed at all. If an agent leaves work unmerged,
  only `docs/BRANCH_CENSUS_20260913.md`-style measurement finds it.

**To continue someone's work**, the next agent should: read the nine documents
(§1), search the findings ledger for the mechanism rather than the keyword, read
`git log` on the path it intends to change, then apply the adaptive-reuse rule
(protocol §3) — because the history the previous agent inspected is *development
data*, not out-of-sample data, for anything descended from it.

---

## 5. What happens to the code you modify

This section did not exist until the question was asked twice. The playbook
covered how to start and what to leave behind, and said nothing about where the
change itself ends up. That was the missing half.

**The lifecycle, and what enforces each step:**

| Step | Who does it | Enforced by |
| --- | --- | --- |
| 1. Work on a branch in `.worktrees/<task>` | the agent | `main_workspace_detection` fails if the strategy surface is changed in the main workspace |
| 2. Commit, push, open a pull request | the agent | nothing |
| 3. **The gates run** | CI | `.github/workflows/repo-guard.yml` triggers on `pull_request`, so every check fires *here* — not while the work sits on a branch |
| 4. Merge, or do not | **the owner** | nothing in the repository. No `CODEOWNERS`, no branch protection as code |
| 5. Deploy | the owner, elsewhere | **nothing.** There is no deployment procedure, and the server is read-only (D9) |

**So: your modified code does not go anywhere by itself.** It sits on a branch
until a human merges it, and merging is the one step this repository neither
documents nor checks. An agent must not merge, and must not delete a branch.

**What history says happens to it.** Measured 2026-09-13: 22 remote branches are
ancestors of `main`; **90 are not, and 76 of those 90 are from 2026-09 alone**;
6 still hold files `main` has never touched
(`docs/BRANCH_CENSUS_20260913.md`). So an unmerged branch is not an edge case
here, it is the common outcome. Plan for it.

**Which means the branch is not the durable artifact — the ledger row is.** If
your work matters, the part that survives regardless of whether the branch merges
is the conclusion you record in `docs/research_findings_ledger.json`, and the
disposition you record in `docs/research_artifact_ledger.json`. Those land. A
branch may sit unmerged for a month and then be measured by a census.

**Therefore, before you finish, record the intended fate of your own code.** One
line in the ledger row or the entry note, saying whether the change is meant to be
merged, kept as a candidate on the branch, or abandoned. That is the only way the
next branch census does not have to re-derive intent from an empty commit message.
`docs/DECISIONS.md` E4 and the census §3 are what it looks like when nobody did.

**What this does not fix:** merging and deployment are still outside the
repository's reach. A change can pass every gate, be merged, and still protect
nothing, because production runs a different version that nothing here deploys.
That is D9's open question, and the server is read-only.

## 6. What is genuinely unresolved

- **The gates are self-certifying.** Every allowlist, exemption and baseline lives
  in this repository and can be edited in the commit that needs to pass it. "Do
  not weaken a check" is a norm, not an enforcement; real enforcement needs
  `CODEOWNERS`, branch protection, or hash-pinning the exemption surface outside
  the change's reach. None is implemented. The practical consequence: these gates
  stop an honest agent from drifting by accident, and stop nobody else.
  `docs/AI_OPERATING_CONTRACT.md` §7 states this and the other limits.
- **They verify metadata, not correctness.** No check here can tell whether a
  backtest is right or a candidate is overfit. The ledger's verdicts are only as
  good as the reading behind them.
- **The deployment gap is a hazard, not just a protection.** Because `HEAD` is not
  production, safety work in this repository protects nothing until it is
  deployed — and there is no deployment procedure to review. That is D9's open
  question, and the server is **read-only**: answered by looking, never by acting.
- **Two dated research logs** (`STRATEGY_RESEARCH_20260813.md`,
  `STRATEGY_RESEARCH_20260815.md`) hold conclusions that are not in the ledger.
  `--check` prints the count.
- **Six remote branches** hold files `main` never touched
  (`docs/BRANCH_CENSUS_20260913.md` §3). Content is identified; intent is not.
