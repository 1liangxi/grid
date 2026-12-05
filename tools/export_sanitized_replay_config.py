"""CLI for exporting a deterministic, credential-free replay config."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay_provenance import export_sanitized_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="raw JSON config (read only)")
    parser.add_argument("output", type=Path, help="sanitized JSON output")
    args = parser.parse_args()
    digest = export_sanitized_config(args.input, args.output)
    print(digest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
