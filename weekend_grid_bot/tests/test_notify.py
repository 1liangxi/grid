from __future__ import annotations

from dataclasses import dataclass

from weekend_grid_bot.notify import Notifier


@dataclass
class _Response:
    payload: object
    http_error: Exception | None = None
    json_error: Exception | None = None

    def raise_for_status(self) -> None:
        if self.http_error is not None:
            raise self.http_error

    def json(self):
        if self.json_error is not None:
            raise self.json_error
        return self.payload


class _Session:
    def __init__(self, response: _Response | None = None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.calls: list[dict] = []
        self.proxies: dict[str, str] = {}
        self.trust_env = False

    def post(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


def test_send_requires_http_and_wechat_success() -> None:
    notifier = Notifier("https://example.invalid/webhook")
    notifier.session = _Session(_Response({"errcode": 0, "errmsg": "ok"}))

    assert notifier.send("title", "body") is True
    assert len(notifier.session.calls) == 1
    assert notifier.session.calls[0]["json"]["msgtype"] == "markdown"


def test_send_rejects_wechat_api_error() -> None:
    notifier = Notifier("https://example.invalid/webhook")
    notifier.session = _Session(_Response({"errcode": 93000, "errmsg": "invalid webhook"}))

    assert notifier.send("title", "body") is False


def test_send_rejects_http_or_malformed_response() -> None:
    notifier = Notifier("https://example.invalid/webhook")
    notifier.session = _Session(_Response({}, http_error=RuntimeError("http 500")))
    assert notifier.send("title", "body") is False

    notifier.session = _Session(_Response({}, json_error=ValueError("not json")))
    assert notifier.send("title", "body") is False


def test_error_dedup_starts_only_after_confirmed_delivery(monkeypatch) -> None:
    notifier = Notifier("https://example.invalid/webhook")
    outcomes = iter([False, True])
    calls: list[tuple[str, str]] = []

    def fake_send(title: str, body: str) -> bool:
        calls.append((title, body))
        return next(outcomes)

    monkeypatch.setattr(notifier, "send", fake_send)
    monkeypatch.setattr("weekend_grid_bot.notify.time.time", lambda: 1_000.0)

    notifier.error("same", "first")
    assert notifier._last_error_key == ""
    assert notifier._last_error_at == 0.0

    notifier.error("same", "second")
    assert notifier._last_error_key == "same"
    assert notifier._last_error_at == 1_000.0

    notifier.error("same", "third")
    assert calls == [("⚠️ 异常", "first"), ("⚠️ 异常", "second")]


def test_disabled_notifier_is_not_reported_as_delivered() -> None:
    notifier = Notifier("")
    assert notifier.send("title", "body") is False
