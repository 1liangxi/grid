"""Immutable recovered dataset inputs and rebuildable cache helpers."""

from __future__ import annotations

import hashlib
import json
import os
import pickle
from pathlib import Path
from typing import Any

RECOVERED_DIR_ENV = "LIVE_TRADING_RECOVERED_DATASET_DIR"
RECOVERED_MANIFEST_ENV = "LIVE_TRADING_RECOVERED_DATASET_MANIFEST"


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_recovered_manifest(path: str | Path) -> dict[str, str]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("recovered dataset manifest must be a JSON object")
    out: dict[str, str] = {}
    for symbol, digest in data.items():
        text = str(digest).lower().strip()
        if len(text) != 64 or any(ch not in "0123456789abcdef" for ch in text):
            raise ValueError(f"invalid recovered dataset sha256 for {symbol}")
        out[str(symbol)] = text
    return out


def load_authoritative_recovered(symbol: str) -> Any | None:
    """Load a configured recovered input after identity verification.

    Recovered inputs are never created or overwritten here. If a recovered
    directory is configured, its manifest defines which symbols are recovered
    inputs. A symbol omitted from the manifest may use a rebuildable fallback;
    a symbol declared by the manifest must exist and match its recorded SHA-256.
    """
    directory = os.environ.get(RECOVERED_DIR_ENV)
    if not directory:
        return None

    manifest_path = os.environ.get(RECOVERED_MANIFEST_ENV)
    if not manifest_path:
        raise RuntimeError(
            f"{RECOVERED_MANIFEST_ENV} is required when recovered datasets are used"
        )
    manifest = load_recovered_manifest(manifest_path)
    expected = manifest.get(symbol)
    if not expected:
        return None

    path = Path(directory) / f"{symbol}.pkl"
    if not path.is_file():
        raise RuntimeError(
            f"recovered dataset declared by manifest is missing for {symbol}: {path}"
        )
    actual = sha256_file(path)
    if actual != expected:
        raise RuntimeError(
            f"recovered dataset sha256 mismatch for {symbol}: expected={expected} actual={actual}"
        )
    with path.open("rb") as stream:
        return pickle.load(stream)
