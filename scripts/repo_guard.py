"""Read-only repository governance checks.

The guard intentionally uses only the Python standard library and raw Git
queries. It reports metadata and policy results without reading secret values.

**This program writes nothing.** No file creation, modification or deletion; no
network access; no subprocess other than `git`. The git subcommands it uses are
read-only queries (`branch`, `cat-file`, `diff`, `ls-files`, `ls-tree`,
`rev-parse`, `status`, `worktree`, `log`, `merge-base`). It reads
`data/market.db` to hash it, which is a read.

That is stated because it was not, and the omission had a cost: an agent asked to
onboard was told to run `preflight` as its first step, declined because it could
not tell whether the command writes, and fell back to measuring state by hand.
Its caution was correct and the answer was one `grep` away. Re-verify rather than
trust this paragraph:

    grep -nE "write_text|open\\(.*['\\"]w|rmtree|unlink|os\\.remove" scripts/repo_guard.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Sequence


"""Documented Phase 2 artifact-byte identities.

These values are historical evidence metadata. They are intentionally not used
for the cross-platform repository integrity gate below.
"""
DOCUMENTED_ARTIFACT_SHA256 = {
    "historical_accepted_report": (
        "artifacts/replay/accepted-2026-08-16/report.json",
        "19c5a034445e362e674db970689277df403e0f66d0377137afdc780ff8885276",
    ),
    "canonical_report": (
        "artifacts/replay/canonical-2026-08-29/report.json",
        "b8f75e64c477e6aebc6bddd4a8f1dd9e2b4c46647cccb9d6a528d3540173f925",
    ),
    "canonical_manifest": (
        "artifacts/replay/canonical-2026-08-29/manifest.json",
        "0049b879fb33f501d13339248991bda4f92a695ba428c84e8be914d086e83462",
    ),
}

# Frozen raw Git blob identities. These are computed from HEAD:path bytes, not
# from working-tree bytes materialized under a platform's EOL configuration.
FROZEN_RAW_GIT_BLOB_SHA256 = {
    "historical_accepted_report": (
        "artifacts/replay/accepted-2026-08-16/report.json",
        "c01057fed7d0aa0324b5703edc896620a96dd24c7ff22aee01d59c7f3ec6f028",
    ),
    "canonical_report": (
        "artifacts/replay/canonical-2026-08-29/report.json",
        "f796a8f3327632fd66d821d4b580ed527af0c3db7374666e1aa08b13db8fdac1",
    ),
    "canonical_manifest": (
        "artifacts/replay/canonical-2026-08-29/manifest.json",
        "0049b879fb33f501d13339248991bda4f92a695ba428c84e8be914d086e83462",
    ),
}
CANONICAL_DB_SHA = (
    "a4d8a1f95f9cece5c1995b520b0bb12c941bfe9c8d2530eec6d6dcef0faa446e"
)
CANONICAL_DB_SIZE = 2_583_212_032
MARKET_INPUT_REGISTRY = "docs/LOCAL_MARKET_INPUTS.json"
FORBIDDEN_TRACKED_EXACT = {"data/market.db", "live_config.json"}
FORBIDDEN_TRACKED_PREFIXES = (
    ".local-evidence/",
    ".worktrees/",
    "output/live_models/",
    "output/dataset_cache/",
)
# Gitlinks the repository expects to keep. Emptied on 2026-09-13: the three
# entries (repo_classic_grid, tmp_bls, tmp_cpi_schedule) were unrelated
# reference clones with no .gitmodules mapping, and the owner approved removing
# them from the repository. Their content was moved to
# <UNRELATED_REFERENCE_DIR> (not deleted), and their recorded
# upstream SHAs are in that directory's README.
#
# The set is kept rather than deleted because the check below is what stops a
# future gitlink from silently degrading into an empty directory. If a gitlink
# is ever added intentionally, list it here.
EXPECTED_GITLINKS: set[str] = set()
GOVERNANCE_PATHS = (
    "AGENTS.md",
    "docs/CURRENT_AUTHORITY.md",
    "docs/CURRENT_STRATEGY_SPEC.md",
    "docs/RESEARCH_HANDOFF_20260906.md",
    "docs/research_evidence_index.json",
    "docs/AI_OPERATING_CONTRACT.md",
    "docs/README.md",
    "docs/STRATEGY_RESEARCH_OPERATING_PROTOCOL.md",
    "docs/RESEARCH_SELECTION_GOVERNANCE.md",
    "artifacts/experiments/selection.schema.json",
    "tools/research_selection.py",
    "scripts/repo_guard.py",
    "scripts/test_repo_guard.py",
    MARKET_INPUT_REGISTRY,
    ".github/workflows/repo-guard.yml",
)


@dataclass(frozen=True)
class Result:
    level: str
    check: str
    detail: str


class GuardError(RuntimeError):
    """A repository query failed without exposing command output."""


def run_git(repo_root: Path, *args: str) -> bytes:
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise GuardError(f"git query failed: {' '.join(args)}") from exc
    return completed.stdout


def discover_repo_root() -> Path:
    raw = run_git(Path.cwd(), "rev-parse", "--show-toplevel")
    return Path(raw.decode("utf-8").strip()).resolve()


def current_branch(repo_root: Path) -> str:
    return run_git(repo_root, "branch", "--show-current").decode("utf-8").strip()


def current_head(repo_root: Path) -> str:
    return run_git(repo_root, "rev-parse", "HEAD").decode("ascii").strip()


def tracked_paths(repo_root: Path) -> list[str]:
    raw = run_git(repo_root, "ls-files", "-z")
    return [item for item in raw.decode("utf-8").split("\0") if item]


def forbidden_tracked_paths(paths: Iterable[str]) -> list[str]:
    found = []
    for path in paths:
        normalized = path.replace("\\", "/")
        if normalized in FORBIDDEN_TRACKED_EXACT or normalized.startswith(
            FORBIDDEN_TRACKED_PREFIXES
        ):
            found.append(normalized)
    return sorted(found)


def worktree_entries(repo_root: Path) -> list[dict[str, str]]:
    raw = run_git(repo_root, "worktree", "list", "--porcelain")
    entries: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.strip():
            if current:
                entries.append(current)
                current = None
            continue
        if line.startswith("worktree "):
            if current:
                entries.append(current)
            current = {"path": line[9:]}
        elif current is not None and line.startswith("branch "):
            current["branch"] = line[7:].removeprefix("refs/heads/")
        elif current is not None and line == "bare":
            current["bare"] = "true"
    if current:
        entries.append(current)
    return entries


def is_main_workspace(repo_root: Path, entries: Sequence[dict[str, str]]) -> bool:
    current = repo_root.resolve()
    for entry in entries:
        if Path(entry["path"]).resolve() == current:
            return entry.get("branch", "") in {"main", "master"}
    return False


def local_exclude_path(repo_root: Path) -> Path:
    raw = run_git(repo_root, "rev-parse", "--git-path", "info/exclude")
    path = Path(raw.decode("utf-8").strip())
    return path if path.is_absolute() else (repo_root / path)


def local_exclude_has(repo_root: Path, text: str) -> bool:
    path = local_exclude_path(repo_root)
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any(line.strip() == text for line in content.splitlines())


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_bytes(repo_root: Path, revision: str, path: str) -> bytes:
    return run_git(repo_root, "cat-file", "blob", f"{revision}:{path}")


def git_blob_sha256(repo_root: Path, revision: str, path: str) -> str:
    return sha256_bytes(git_blob_bytes(repo_root, revision, path))


def identity_result(
    check_name: str, expected: str, actual: str | None
) -> Result:
    if actual is None:
        return Result("FAIL", check_name, "Git blob is missing")
    if actual != expected:
        return Result("FAIL", check_name, "raw Git blob SHA-256 mismatch")
    return Result(
        "PASS", check_name, "raw Git blob SHA-256 matches frozen repository identity"
    )


def workspace_result(is_main: bool) -> Result:
    if is_main:
        return Result(
            "WARN",
            "main_workspace_detection",
            "current worktree is the long-term main/integration workspace; "
            "read-only audit is allowed, modification work should use a dedicated task worktree",
        )
    return Result(
        "PASS",
        "main_workspace_detection",
        "current worktree is a dedicated task worktree",
    )


def status_result(check_name: str, count: int) -> Result:
    level = "PASS" if count == 0 else "WARN"
    return Result(level, check_name, f"{count} changed tracked path(s)")


# Local paths that are deliberately untracked, unignored, and kept. Everything
# else in this set is local state nobody decided about.
#
# This check exists because ignored and untracked are not the same thing, and the
# difference is where this repository's clutter came from. `output/rerun-probe*`,
# `output/tmp-scripts/`, `output/.pytest-tmp-*` and the probe directories were all
# untracked *and not ignored*: `git status` showed them every single time, and
# they still accumulated across sessions because nothing treated their presence as
# a problem. Ignored paths are excluded from this check on purpose -- the ignore
# rules are a reviewed, documented disposition for generated output. What is
# checked is the opposite case.
LOCAL_SCRATCH_ALLOWLIST: dict[str, str] = {
    "output/baseline-runs/":
        "run evidence cited by the documents; owner decided 2026-09-13 to keep "
        "the full 713 MB (docs/DELETION_CANDIDATES_20260912.md)",
    "output/baseline-cache-canonical/":
        "snapshot of the two manifest-bound canonical pickles, taken so the "
        "replay baseline could run without mutating the live cache",
    "output/rerun-canonical-pandas3-20260912/":
        "the pandas 3.0.5 run whose outcome the 2026-09-12 session record "
        "depends on; explicitly kept when the probe directories were removed",
}


def untracked_entries(repo_root: Path) -> list[str]:
    """Untracked and not ignored, exactly as `git status` reports them."""

    raw = run_git(
        repo_root, "status", "--porcelain", "-z", "--untracked-files=normal"
    )
    fields = [field for field in raw.decode("utf-8", "replace").split("\0") if field]
    return sorted(field[3:] for field in fields if field.startswith("?? "))


def changed_tracked_paths(repo_root: Path) -> list[str]:
    """Tracked paths whose content differs, staged or unstaged.

    Content, not `git status`. On this checkout `git status --porcelain` reports
    paths as modified when their bytes are identical to HEAD -- the stat entry
    goes stale and `git update-index --refresh` does not always clear it, while
    `git diff` compares content and stays silent. A gate that failed on that would
    be crying wolf on a clean tree, which is how a check gets disabled instead of
    obeyed.
    """

    unstaged = run_git(repo_root, "diff", "--name-only", "-z")
    staged = run_git(repo_root, "diff", "--cached", "--name-only", "-z")
    names: set[str] = set()
    for raw in (unstaged, staged):
        names.update(
            field for field in raw.decode("utf-8", "replace").split("\0") if field
        )
    return sorted(names)


def _scratch_is_allowed(entry: str) -> bool:
    normalized = entry.rstrip("/")
    for allowed in LOCAL_SCRATCH_ALLOWLIST:
        if normalized == allowed.rstrip("/") or entry.startswith(allowed):
            return True
    return False


def local_scratch_result(repo_root: Path) -> Result:
    """Unexplained local state is a failure, not a warning.

    A warning is what this repository already had, and it accumulated 5 probe
    directories, 43 scratch files, a dozen empty pytest scratch directories and
    90 unmerged remote branches anyway. The rule needs to be pass/fail, and it
    needs to say which of the three legitimate exits applies.
    """

    name = "local_scratch_surface"
    try:
        entries = untracked_entries(repo_root)
    except GuardError as exc:
        return Result("FAIL", name, str(exc))

    unexpected = [entry for entry in entries if not _scratch_is_allowed(entry)]
    if unexpected:
        return Result(
            "FAIL",
            name,
            "untracked and not ignored: "
            + ", ".join(unexpected)
            + " -- for each one, either add it to .gitignore (generated output), "
            "remove it under the exact-path deletion rules "
            "(docs/AI_OPERATING_CONTRACT.md section 4), or add it to "
            "LOCAL_SCRATCH_ALLOWLIST in scripts/repo_guard.py with a reason. "
            "Do not leave it undecided: that is how the probe, rerun and "
            "pytest-tmp directories accumulated.",
        )

    kept = sorted(entry for entry in entries if _scratch_is_allowed(entry))
    if kept:
        return Result(
            "PASS",
            name,
            "no unexplained local state; "
            f"{len(kept)} allowlisted evidence path(s) present: " + ", ".join(kept),
        )
    return Result("PASS", name, "no unexplained local state")


def _needs_isolation(path: str) -> bool:
    """Whether changing this path is work that belongs in a task worktree.

    Documentation, tooling, test and governance changes are deliberately NOT in
    this set. They are what the owner does in the main workspace, and a rule that
    blocked them would be ignored rather than followed. What must not happen in
    the long-term main workspace is an experiment that changes what the system
    *does*, because that is the work that mixes with long-lived local state --
    an untracked market database, local evidence, and retained run output.
    """

    if path in ISOLATION_REQUIRED_EXACT:
        return True
    return any(path.startswith(prefix) for prefix in ISOLATION_REQUIRED_PREFIXES)


def workspace_result(
    is_main: bool, changed: Sequence[str] = ()
) -> Result:
    if not is_main:
        return Result(
            "PASS",
            "main_workspace_detection",
            "current worktree is a dedicated task worktree",
        )
    needs_isolation = sorted(p for p in changed if _needs_isolation(p))
    if needs_isolation:
        return Result(
            "FAIL",
            "main_workspace_detection",
            "strategy/execution surface modified in the long-term main workspace: "
            + ", ".join(needs_isolation)
            + " -- move this work to a dedicated worktree under .worktrees/<task>. "
            "Documentation, tooling and test edits are allowed here; changes to "
            "what the system does are not (docs/AI_OPERATING_CONTRACT.md section 4).",
        )
    return Result(
        "WARN",
        "main_workspace_detection",
        "current worktree is the long-term main/integration workspace; "
        "read-only audit is allowed, modification work should use a dedicated task worktree",
    )


# Modifying these in the main workspace requires isolation. Deliberately narrow:
# see _needs_isolation for why docs, tools, scripts and tests are excluded.
ISOLATION_REQUIRED_PREFIXES = (
    "live_trading/",
    "weekend_grid_bot/",
    "analysis/",
)
ISOLATION_REQUIRED_EXACT = (
    "live_config.json",
    "settings.env",
    "weekend_grid_bot/settings.env",
)


def governance_path_result(path: str, *, exists: bool, tracked: bool) -> Result:
    check_name = f"governance:{path}"
    if not exists:
        return Result("FAIL", check_name, "file is missing")
    if not tracked:
        return Result("FAIL", check_name, "file exists locally but is not tracked")
    return Result("PASS", check_name, "file exists and is tracked")


def gitlink_mode_result(path: str, actual: str | None) -> Result:
    """Check one gitlink is still a gitlink.

    Note the direction of this check: it asserts that an *expected* gitlink has
    not silently become a regular directory. It does not, and should not, assert
    that an unexpected path is a gitlink.
    """
    if actual == "160000":
        return Result("PASS", f"gitlink:{path}", "mode 160000")
    return Result(
        "FAIL",
        f"gitlink:{path}",
        f"expected mode 160000, found {actual or 'missing'}",
    )


def gitlink_modes(repo_root: Path) -> dict[str, str]:
    # Guard the empty case explicitly. `git ls-tree HEAD --` with no pathspec
    # after "--" lists the ENTIRE tree rather than nothing, which would make
    # this function silently return hundreds of unrelated modes when no gitlink
    # is expected. That was a real bug, caught by its own test.
    if not EXPECTED_GITLINKS:
        return {}
    raw = run_git(
        repo_root,
        "ls-tree",
        "-z",
        "HEAD",
        "--",
        *sorted(EXPECTED_GITLINKS),
    )
    modes: dict[str, str] = {}
    for item in raw.decode("utf-8", errors="replace").split("\0"):
        if not item or "\t" not in item:
            continue
        metadata, path = item.split("\t", 1)
        modes[path] = metadata.split(" ", 1)[0]
    return modes


def asset_presence_result(
    repo_root: Path,
    check_name: str,
    relative_path: str,
    expected_sha: str | None = None,
    *,
    ci: bool = False,
) -> Result:
    tracked = set(tracked_paths(repo_root))
    if relative_path in tracked:
        return Result("FAIL", check_name, "forbidden local asset is tracked")

    path = repo_root / Path(relative_path)
    if not path.exists():
        mode = "CI checkout" if ci else "clean checkout"
        return Result("SKIP", check_name, f"absent from {mode}; local asset not required")

    if expected_sha is not None:
        actual = sha256_file(path)
        if actual != expected_sha:
            return Result("FAIL", check_name, "local asset SHA-256 mismatch")
    return Result("PASS", check_name, "present locally and not tracked")


def status_counts(repo_root: Path) -> tuple[int, int]:
    unstaged = run_git(repo_root, "diff", "--name-only").decode("utf-8").splitlines()
    staged = run_git(repo_root, "diff", "--cached", "--name-only").decode("utf-8").splitlines()
    return len(set(unstaged)), len(set(staged))


def registered_market_inputs(repo_root: Path) -> list[dict]:
    """Read explicitly registered noncanonical identities; never learn new hashes."""
    try:
        document = json.loads((repo_root / MARKET_INPUT_REGISTRY).read_text(encoding="utf-8"))
        if (
            not isinstance(document, dict)
            or document.get("schema_version") != "1.0"
            or document.get("logical_path") != "data/market.db"
            or not isinstance(document.get("noncanonical_snapshots"), list)
        ):
            raise ValueError("invalid registry structure")
        records = document["noncanonical_snapshots"]
        seen_ids: set[str] = set()
        seen_hashes: set[str] = set()
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("invalid snapshot record")
            identity = record.get("snapshot_id")
            digest = record.get("sha256")
            size = record.get("size_bytes")
            if (
                not isinstance(identity, str)
                or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", identity)
                or not isinstance(digest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or type(size) is not int
                or size <= 0
                or record.get("classification") != "PROTECT_LOCAL"
                or record.get("canonical") is not False
                or digest == CANONICAL_DB_SHA
                or identity in seen_ids
                or digest in seen_hashes
            ):
                raise ValueError("invalid or duplicate snapshot identity")
            seen_ids.add(identity)
            seen_hashes.add(digest)
        return records
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        raise GuardError("market input registry is missing or invalid") from exc


def market_database_result(
    repo_root: Path,
    *,
    market_db: Path | None = None,
    require_canonical_db: bool = False,
    ci: bool = False,
) -> Result:
    """Check exact database bytes without opening SQLite or modifying local state."""
    name = "market_db_boundary"
    records = registered_market_inputs(repo_root)
    tracked = set(tracked_paths(repo_root))
    logical_path = "data/market.db"
    selected = market_db if market_db is not None else Path(logical_path)
    path = (selected if selected.is_absolute() else repo_root / selected).resolve()
    relative = path.relative_to(repo_root.resolve()).as_posix() if path.is_relative_to(repo_root.resolve()) else None
    if logical_path in tracked or relative in tracked:
        return Result("FAIL", name, "forbidden local database is tracked")
    try:
        if not path.exists():
            if require_canonical_db or market_db is not None:
                return Result("FAIL", name, "required database is missing")
            mode = "CI checkout" if ci else "clean checkout"
            return Result("SKIP", name, f"absent from {mode}; local asset not required")
        if not path.is_file():
            return Result("FAIL", name, "database path is not a regular file")

        def has_unbound_journal() -> bool:
            return any(
                sidecar.exists() and sidecar.stat().st_size > 0
                for sidecar in (Path(str(path) + "-wal"), Path(str(path) + "-journal"))
            )

        if has_unbound_journal():
            return Result("FAIL", name, "non-empty SQLite journal is not bound by the database hash")
        before = path.stat()
        digest = sha256_file(path)
        after = path.stat()
        if (
            (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
            or has_unbound_journal()
        ):
            return Result("FAIL", name, "database or journal changed during verification")
    except OSError:
        return Result("FAIL", name, "database or journal cannot be read safely")

    if digest == CANONICAL_DB_SHA and after.st_size == CANONICAL_DB_SIZE:
        return Result("PASS", name, "matches frozen Phase 2 canonical SHA-256 and size; not tracked")
    if require_canonical_db:
        return Result("FAIL", name, "does not match frozen Phase 2 canonical SHA-256 and size")
    for record in records:
        if digest == record["sha256"] and after.st_size == record["size_bytes"]:
            return Result(
                "PASS", name,
                f"registered noncanonical snapshot {record['snapshot_id']} (PROTECT_LOCAL); "
                "SHA-256 and size match; NOT the frozen Phase 2 canonical database",
            )
    return Result("FAIL", name, "database SHA-256/size matches neither canonical nor a registered snapshot")


def preflight(
    repo_root: Path, *, as_json: bool = False,
    market_db: Path | None = None, require_canonical_db: bool = False,
) -> list[Result]:
    entries = worktree_entries(repo_root)
    unstaged, staged = status_counts(repo_root)
    current_entry = next(
        (
            entry
            for entry in entries
            if Path(entry["path"]).resolve() == repo_root.resolve()
        ),
        {},
    )
    main_workspace = is_main_workspace(repo_root, entries)
    try:
        changed = changed_tracked_paths(repo_root)
    except GuardError:
        changed = []
    results = [
        Result("PASS", "repo_root", str(repo_root)),
        Result("PASS", "branch", current_branch(repo_root)),
        Result("PASS", "head", current_head(repo_root)),
        status_result("tracked_unstaged", unstaged),
        status_result("tracked_staged", staged),
        Result(
            "PASS" if current_entry else "WARN",
            "registered_worktree",
            current_entry.get("path", "not registered"),
        ),
        workspace_result(main_workspace, changed),
        local_scratch_result(repo_root),
        Result(
            "PASS" if local_exclude_has(repo_root, ".worktrees/") else "WARN",
            "worktrees_policy",
            "local .worktrees exclusion is present"
            if local_exclude_has(repo_root, ".worktrees/")
            else "local .worktrees exclusion is absent",
        ),
        market_database_result(
            repo_root, market_db=market_db, require_canonical_db=require_canonical_db
        ),
        asset_presence_result(repo_root, "live_config_boundary", "live_config.json"),
        asset_presence_result(repo_root, "local_evidence_boundary", ".local-evidence"),
    ]
    return results


def check(
    repo_root: Path, *, ci: bool = False,
    market_db: Path | None = None, require_canonical_db: bool = False,
) -> list[Result]:
    paths = tracked_paths(repo_root)
    forbidden = forbidden_tracked_paths(paths)
    results: list[Result] = []
    if forbidden:
        results.append(
            Result("FAIL", "forbidden_tracked_paths", ", ".join(forbidden))
        )
    else:
        results.append(Result("PASS", "forbidden_tracked_paths", "none found"))

    for name, (path, expected) in FROZEN_RAW_GIT_BLOB_SHA256.items():
        try:
            actual = git_blob_sha256(repo_root, "HEAD", path)
        except GuardError:
            actual = None
        results.append(identity_result(name, expected, actual))

    modes = gitlink_modes(repo_root)
    for path in sorted(EXPECTED_GITLINKS):
        results.append(gitlink_mode_result(path, modes.get(path)))

    tracked = set(paths)
    for path in GOVERNANCE_PATHS:
        results.append(
            governance_path_result(
                path,
                exists=(repo_root / path).is_file(),
                tracked=path in tracked,
            )
        )

    results.extend(
        [
            market_database_result(
                repo_root, market_db=market_db,
                require_canonical_db=require_canonical_db, ci=ci,
            ),
            asset_presence_result(repo_root, "live_config_boundary", "live_config.json", ci=ci),
        ]
    )
    for relative_path in (".local-evidence", ".worktrees", "output/live_models", "output/dataset_cache"):
        if relative_path in tracked or any(
            path.startswith(f"{relative_path}/") for path in tracked
        ):
            results.append(
                Result("FAIL", f"tracked_boundary:{relative_path}", "boundary path is tracked")
            )
        else:
            results.append(
                Result("PASS", f"tracked_boundary:{relative_path}", "not tracked")
            )
    return results


def emit(results: Sequence[Result], *, as_json: bool = False) -> int:
    if as_json:
        print(json.dumps([asdict(result) for result in results], indent=2))
    else:
        for result in results:
            print(f"{result.level} {result.check}: {result.detail}")
    return 1 if any(result.level == "FAIL" for result in results) else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "check"))
    parser.add_argument("--ci", action="store_true", help="allow absent local-only assets")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--market-db", type=Path, help="read-only database input; default: repo-root/data/market.db")
    parser.add_argument(
        "--require-canonical-db", action="store_true",
        help="require the original Phase 2 database; missing or noncanonical inputs fail even with --ci",
    )
    args = parser.parse_args(argv)
    try:
        repo_root = discover_repo_root()
        results = (
            preflight(repo_root, as_json=args.as_json, market_db=args.market_db,
                      require_canonical_db=args.require_canonical_db)
            if args.mode == "preflight"
            else check(repo_root, ci=args.ci, market_db=args.market_db,
                       require_canonical_db=args.require_canonical_db)
        )
    except GuardError as exc:
        print(f"FAIL guard: {exc}", file=sys.stderr)
        return 1
    return emit(results, as_json=args.as_json)


if __name__ == "__main__":
    raise SystemExit(main())
