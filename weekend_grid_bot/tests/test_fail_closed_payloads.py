from __future__ import annotations

import pytest

from weekend_grid_bot.sodex_client import SodexApiError, SodexClient


def test_unwrap_unknown_nonempty_mapping_fails_closed() -> None:
    with pytest.raises(SodexApiError, match="无法解析列表响应结构"):
        SodexClient._unwrap_list({"code": 0, "unexpected": {"value": 1}})


def test_unwrap_explicit_empty_object_remains_empty() -> None:
    assert SodexClient._unwrap_list({}) == []


def test_unwrap_known_nested_order_list() -> None:
    orders = [{"clOrdID": "x"}]
    assert SodexClient._unwrap_list({"code": 0, "data": {"orders": orders}}) == orders
