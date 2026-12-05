from __future__ import annotations

from analysis import server
from analysis.http_security import validate_json_post_request


def test_json_post_guard_rejects_browser_simple_content_types() -> None:
    assert validate_json_post_request(
        content_type="text/plain;charset=UTF-8",
        host="127.0.0.1:8090",
        origin="https://evil.example",
    ) == (415, "POST requests require Content-Type: application/json")


def test_json_post_guard_rejects_cross_origin_even_with_json() -> None:
    assert validate_json_post_request(
        content_type="application/json; charset=utf-8",
        host="127.0.0.1:8090",
        origin="https://evil.example",
    ) == (403, "cross-origin POST is not allowed")


def test_json_post_guard_rejects_non_loopback_host() -> None:
    assert validate_json_post_request(
        content_type="application/json",
        host="attacker.example:8090",
        origin="http://attacker.example:8090",
    ) == (403, "POST Host must be loopback")


def test_json_post_guard_accepts_same_loopback_origin_and_local_script() -> None:
    assert validate_json_post_request(
        content_type="application/json",
        host="localhost:8090",
        origin="http://localhost:8090",
    ) is None
    assert validate_json_post_request(
        content_type="application/json",
        host="127.0.0.1:8090",
        origin=None,
    ) is None


def _handler(headers: dict[str, str], path: str = "/api/update"):
    handler = server.Handler.__new__(server.Handler)
    handler.headers = headers
    handler.path = path
    responses: list[tuple[int, dict]] = []
    handler._json = lambda obj, code=200: responses.append((code, obj))
    return handler, responses


def test_update_side_effect_is_blocked_before_route_for_cross_origin(monkeypatch) -> None:
    touched = {"update": False}

    def forbidden_update():
        touched["update"] = True
        raise AssertionError("cross-origin request reached db.update_all")

    monkeypatch.setattr(server.db, "update_all", forbidden_update)
    handler, responses = _handler(
        {
            "Content-Type": "application/json",
            "Host": "127.0.0.1:8090",
            "Origin": "https://evil.example",
        }
    )

    handler.do_POST()

    assert touched["update"] is False
    assert responses == [(403, {"ok": False, "error": "cross-origin POST is not allowed"})]


def test_update_side_effect_is_blocked_for_simple_text_post(monkeypatch) -> None:
    touched = {"update": False}

    def forbidden_update():
        touched["update"] = True
        raise AssertionError("simple POST reached db.update_all")

    monkeypatch.setattr(server.db, "update_all", forbidden_update)
    handler, responses = _handler(
        {
            "Content-Type": "text/plain",
            "Host": "127.0.0.1:8090",
            "Origin": "http://127.0.0.1:8090",
        }
    )

    handler.do_POST()

    assert touched["update"] is False
    assert responses[0][0] == 415


def test_same_origin_json_update_still_reaches_normal_route(monkeypatch) -> None:
    touched = {"invalidate": False}
    monkeypatch.setattr(server.db, "update_all", lambda: {"perp": 3})
    monkeypatch.setattr(
        server,
        "invalidate_cache",
        lambda: touched.__setitem__("invalidate", True),
    )
    monkeypatch.setattr(server, "build_status", lambda: {"ok": True})
    handler, responses = _handler(
        {
            "Content-Type": "application/json; charset=utf-8",
            "Host": "127.0.0.1:8090",
            "Origin": "http://127.0.0.1:8090",
        }
    )

    handler.do_POST()

    assert touched["invalidate"] is True
    assert responses == [
        (200, {"ok": True, "updated": {"perp": 3}, "status": {"ok": True}})
    ]
