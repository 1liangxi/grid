"""Proxy support tests: URL parsing + SOCKS5 patch restore behavior."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import urllib3.util.connection  # noqa: E402

from weekend_grid_bot import sodex_client as sc  # noqa: E402


def test_scheme_detection():
    assert sc.is_socks5_proxy("socks5://user:pass@127.0.0.1:1080")
    assert sc.is_socks5_proxy("socks5h://127.0.0.1:1080")
    assert not sc.is_socks5_proxy("http://127.0.0.1:8080")
    assert sc.is_http_proxy("http://127.0.0.1:8080")
    assert not sc.is_http_proxy("")
    assert not sc.is_socks5_proxy(None)


def test_patch_restores_original():
    original = urllib3.util.connection.create_connection
    with sc.socks5_connection_patch("socks5://127.0.0.1:1080"):
        assert urllib3.util.connection.create_connection is not original
    assert urllib3.util.connection.create_connection is original


def test_patch_noop_without_proxy():
    original = urllib3.util.connection.create_connection
    with sc.socks5_connection_patch(None):
        assert urllib3.util.connection.create_connection is original


if __name__ == "__main__":
    test_scheme_detection()
    test_patch_restores_original()
    test_patch_noop_without_proxy()
    print("test_proxy OK")
