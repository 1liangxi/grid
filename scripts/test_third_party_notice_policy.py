"""Regression checks for third-party attribution in NOTICE.

The repository vendors two third-party distributions. NOTICE documented only one
of them until 2026-09-13, so these tests cover both, and assert that any vendored
directory is either disclosed or explicitly excluded.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTICE = ROOT / "NOTICE"
VENDORED_ECHARTS = ROOT / "analysis" / "frontend" / "vendor" / "echarts.min.js"
VENDORED_FLEET = ROOT / "repo_grid_fleet" / "grid-fleet-main"
FLEET_LICENSE = VENDORED_FLEET / "LICENSE"


def test_vendored_echarts_has_root_notice() -> None:
    assert VENDORED_ECHARTS.is_file()
    text = NOTICE.read_text(encoding="utf-8")
    assert "analysis/frontend/vendor/echarts.min.js" in text
    assert "Apache ECharts" in text
    assert "Apache License, Version 2.0" in text
    assert "does not grant, select, or" in text


def test_vendored_echarts_retains_upstream_license_header() -> None:
    prefix = VENDORED_ECHARTS.read_text(encoding="utf-8")[:1200]
    assert "Licensed to the Apache Software Foundation" in prefix
    assert "Apache License, Version 2.0" in prefix


def test_vendored_grid_fleet_has_root_notice() -> None:
    """It was undisclosed until 2026-09-13; an MIT vendoring needs attribution."""
    assert VENDORED_FLEET.is_dir()
    text = NOTICE.read_text(encoding="utf-8")
    assert "repo_grid_fleet/grid-fleet-main/" in text
    assert "https://github.com/beibei030/grid-fleet" in text
    assert "MIT License" in text


def test_vendored_grid_fleet_retains_upstream_license_file() -> None:
    assert FLEET_LICENSE.is_file()
    text = FLEET_LICENSE.read_text(encoding="utf-8")
    assert "MIT License" in text
    assert "Copyright (c) 2026 beibei030" in text


def test_notice_states_it_grants_nothing_else() -> None:
    text = NOTICE.read_text(encoding="utf-8")
    assert "does not grant, select, or" in text


def test_every_disclosed_vendor_path_exists() -> None:
    """A NOTICE entry pointing at a removed path is a stale attribution."""
    text = NOTICE.read_text(encoding="utf-8")
    for rel in ("analysis/frontend/vendor/echarts.min.js",
                "repo_grid_fleet/grid-fleet-main/"):
        assert rel in text, f"{rel} is not disclosed in NOTICE"
        assert (ROOT / rel.rstrip("/")).exists(), f"{rel} disclosed but absent"


def test_vendored_snapshot_is_not_a_submodule_or_authority() -> None:
    """repo_grid_fleet is a plain vendored copy, and says so in NOTICE."""
    assert not (VENDORED_FLEET / ".git").exists()
    assert not (ROOT / ".gitmodules").exists()
    text = NOTICE.read_text(encoding="utf-8")
    assert "not part of this repository's own" in text


def test_vendored_snapshot_is_not_classified_as_authority() -> None:
    """The document registry must not give vendored docs repository authority."""
    registry = json.loads(
        (ROOT / "docs" / "document_status.json").read_text(encoding="utf-8"))
    vendored = [e for e in registry["entries"]
                if e["path"].startswith("repo_grid_fleet/")]
    assert vendored, "vendored documents should be registered"
    for entry in vendored:
        assert entry["status"] == "UNVERIFIED_EXTERNAL_REFERENCE", entry


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("test_third_party_notice_policy OK")
