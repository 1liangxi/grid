"""Run the repository's canonical pytest target set with the current Python."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence


TEST_TARGETS = (
    "live_trading",
    "weekend_grid_bot",
    "analysis",
    "tools",
    "scripts",
)


def pytest_command(extra_args: Sequence[str] = ()) -> list[str]:
    return [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        *TEST_TARGETS,
        *extra_args,
    ]


def main(argv: Sequence[str] | None = None) -> int:
    extra = list(sys.argv[1:] if argv is None else argv)
    if extra[:1] == ["--"]:
        extra = extra[1:]
    return subprocess.call(pytest_command(extra))


if __name__ == "__main__":
    raise SystemExit(main())
