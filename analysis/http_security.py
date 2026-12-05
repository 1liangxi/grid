"""Browser-facing request guards for the loopback analysis dashboard."""

from __future__ import annotations

from urllib.parse import urlsplit


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})


def _authority(value: str) -> tuple[str | None, int | None]:
    """Parse an HTTP authority without accepting credentials or odd schemes."""

    try:
        parsed = urlsplit("http://" + value.strip())
        if parsed.username is not None or parsed.password is not None:
            return None, None
        return parsed.hostname.lower() if parsed.hostname else None, parsed.port
    except (TypeError, ValueError):
        return None, None


def validate_json_post_request(
    *,
    content_type: str | None,
    host: str | None,
    origin: str | None,
) -> tuple[int, str] | None:
    """Return an HTTP error for an unsafe dashboard POST, else ``None``.

    Requiring JSON makes browser cross-origin POSTs non-simple, so they require a
    CORS preflight that this server does not grant.  When browsers provide an
    Origin header, we additionally require the exact loopback authority used by
    the request.  Host itself must be loopback to prevent DNS-rebinding-style
    requests from treating an attacker-controlled hostname as same-origin.

    Local non-browser clients may omit Origin, but still need a loopback Host and
    ``application/json`` content type.
    """

    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        return 415, "POST requests require Content-Type: application/json"

    host_name, host_port = _authority(host or "")
    if host_name not in LOOPBACK_HOSTS:
        return 403, "POST Host must be loopback"

    if not origin:
        return None
    try:
        parsed_origin = urlsplit(origin)
        if parsed_origin.scheme not in {"http", "https"}:
            return 403, "POST Origin is not allowed"
        if parsed_origin.username is not None or parsed_origin.password is not None:
            return 403, "POST Origin is not allowed"
        origin_host = parsed_origin.hostname.lower() if parsed_origin.hostname else None
        origin_port = parsed_origin.port
    except (TypeError, ValueError):
        return 403, "POST Origin is not allowed"

    if origin_host != host_name or origin_port != host_port:
        return 403, "cross-origin POST is not allowed"
    return None
