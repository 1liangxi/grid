"""SoDEX REST client (perps) with EIP-712 signing.

Patterns ported from `<PRIVATE_PROJECT>/btc_bot.py` (production):
- signing envelope != HTTP body;
- X-API-Key may be a key *name*;
- strictly increasing nonce under a lock;
- cancel uses 8 body variants; "order not found" is treated as success;
- exchange-boundary orders use shared symbol metadata normalization.
"""

from __future__ import annotations

import socket
import threading
import time
import logging
from contextlib import contextmanager
from typing import Any
from urllib.parse import unquote, urlparse
from uuid import uuid4

import requests
import urllib3.util.connection as urllib3_util_connection

from live_trading.execution_semantics import (
    SIDE_BUY,
    SIDE_SELL,
    TYPE_MARKET,
    SemanticsValidationError,
    SymbolRules,
    normalize_order_payload as normalize_order_semantics,
    normalize_status,
)

try:
    import socks as pysocks
except ImportError:  # pragma: no cover
    pysocks = None

from .config import Config
from .crypto import (
    clean_private_key,
    compact_json,
    eip712_exchange_action_digest,
    keccak256,
    normalize_address,
    private_key_to_address,
    sign_secp256k1_digest,
)

# Order enums (validated against production code)
TYPE_LIMIT = 1
TIF_GTC = 1
TIF_IOC = 3  # verified as 3, not 2
POSITION_SIDE = 1
STOPTYPE_STOP_LOSS = 1
STOPTYPE_TAKE_PROFIT = 2
TRIGGERTYPE_MARK_PRICE = 2

RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
SOCKS5_PATCH_LOCK = threading.Lock()
log = logging.getLogger("weekend_grid.sodex")


class SodexApiError(RuntimeError):
    pass


class AmbiguousWriteError(SodexApiError):
    """A signed write may have reached the exchange but was not acknowledged."""


class OrderValidationError(SodexApiError):
    """An order cannot satisfy the exchange symbol filters."""


def is_definitive_rejection(exc: BaseException) -> bool:
    """Whether `exc` *proves* the exchange refused the write before accepting it.

    This is the only condition under which a caller may drop the identity it was
    tracking. Every other failure -- an ambiguous acknowledgement, an unexpected
    exception, or anything raised while reconciling an ambiguous write -- leaves
    the write's outcome unknown, and treating that as a rejection is how a live
    position ends up untracked and unprotected (audit finding F01, 2026-09-17).

    * `AmbiguousWriteError` is never definitive, by definition.
    * `OrderValidationError` is: it is raised while normalizing the payload,
      before any request is built.
    * A plain `SodexApiError` is definitive only when `_request` marked it, which
      it does exactly for a signed write that the exchange explicitly rejected
      (HTTP 4xx/5xx that is not retryable, or an API error code in the body).
    """
    if isinstance(exc, AmbiguousWriteError):
        return False
    if isinstance(exc, OrderValidationError):
        return True
    return bool(getattr(exc, "definitive_rejection", False))


def _rejection(message: str, *, write: bool) -> SodexApiError:
    """A `SodexApiError` that a caller may treat as a definite refusal.

    Only a *signed write* rejected by the exchange is marked. A failed read
    proves nothing about a write that may have landed while it was being
    reconciled, which is exactly the distinction finding F01 is about.
    """
    error = SodexApiError(message)
    if write:
        error.definitive_rejection = True  # type: ignore[attr-defined]
    return error


def drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [drop_none(v) for v in value]
    return value


def _normalize_field_name(value: str) -> str:
    return "".join(ch for ch in value.lower() if ch.isalnum())


def find_first_normalized_key(payload: Any, key_names: set[str]) -> Any:
    normalized = {_normalize_field_name(name) for name in key_names}
    if isinstance(payload, dict):
        for key, value in payload.items():
            if _normalize_field_name(str(key)) in normalized and value not in {None, "", 0, "0"}:
                return value
        for value in payload.values():
            found = find_first_normalized_key(value, key_names)
            if found not in {None, "", 0, "0"}:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = find_first_normalized_key(item, key_names)
            if found not in {None, "", 0, "0"}:
                return found
    return None


def find_first_normalized_key_including_zero(payload: Any, key_names: set[str]) -> Any:
    normalized = {_normalize_field_name(name) for name in key_names}
    if isinstance(payload, dict):
        for key, value in payload.items():
            if _normalize_field_name(str(key)) in normalized and value is not None:
                return value
        for value in payload.values():
            found = find_first_normalized_key_including_zero(value, key_names)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = find_first_normalized_key_including_zero(item, key_names)
            if found is not None:
                return found
    return None


# ---- SOCKS5 proxy support (ported from <PRIVATE_PROJECT> production) ----


def _recv_exact(sock: socket.socket, length: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < length:
        chunk = sock.recv(length - len(chunks))
        if not chunk:
            raise OSError("SOCKS5 proxy closed connection")
        chunks.extend(chunk)
    return bytes(chunks)


def _socks5_status_text(code: int) -> str:
    return {
        1: "general SOCKS server failure",
        2: "connection not allowed by ruleset",
        3: "network unreachable",
        4: "host unreachable",
        5: "connection refused",
        6: "TTL expired",
        7: "command not supported",
        8: "address type not supported",
    }.get(code, f"unknown status {code}")


def _proxy_scheme(proxy_url: str | None) -> str:
    if not proxy_url:
        return ""
    try:
        return urlparse(proxy_url).scheme.lower()
    except Exception:  # noqa: BLE001
        return ""


def is_socks5_proxy(proxy_url: str | None) -> bool:
    return _proxy_scheme(proxy_url) in {"socks5", "socks5h"}


def is_http_proxy(proxy_url: str | None) -> bool:
    return _proxy_scheme(proxy_url) in {"http", "https"}


def _socks5_negotiate(sock: socket.socket, proxy_url: str, target_host: str, target_port: int) -> None:
    parsed = urlparse(proxy_url)
    if parsed.scheme not in {"socks5", "socks5h"}:
        raise OSError(f"Unsupported proxy scheme: {parsed.scheme}")

    def recv_stage(length: int, stage: str) -> bytes:
        try:
            return _recv_exact(sock, length)
        except OSError as exc:
            raise OSError(f"SOCKS5 proxy closed connection during {stage}: {exc}") from exc

    username = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    methods = b"\x00\x02" if username else b"\x00"
    sock.sendall(b"\x05" + bytes([len(methods)]) + methods)
    version, method = recv_stage(2, "method negotiation")
    if version != 5:
        raise OSError("SOCKS5 proxy returned invalid version")
    if method == 0xFF:
        raise OSError("SOCKS5 proxy rejected authentication methods")
    if method == 0x02:
        username_bytes = username.encode("utf-8")
        password_bytes = password.encode("utf-8")
        if len(username_bytes) > 255 or len(password_bytes) > 255:
            raise OSError("SOCKS5 username/password is too long")
        sock.sendall(
            b"\x01" + bytes([len(username_bytes)]) + username_bytes + bytes([len(password_bytes)]) + password_bytes
        )
        auth_version, auth_status = recv_stage(2, "username/password authentication")
        if auth_version != 1 or auth_status != 0:
            raise OSError("SOCKS5 proxy authentication failed")
    elif method != 0x00:
        raise OSError(f"SOCKS5 proxy selected unsupported auth method {method}")

    host_bytes = str(target_host).encode("idna")
    if len(host_bytes) > 255:
        raise OSError("Destination host is too long for SOCKS5 domain request")
    request = b"\x05\x01\x00\x03" + bytes([len(host_bytes)]) + host_bytes + int(target_port).to_bytes(2, "big")
    sock.sendall(request)

    header = recv_stage(4, "connect response")
    if header[0] != 5:
        raise OSError("SOCKS5 proxy returned invalid connect response")
    status = header[1]
    atyp = header[3]
    if status != 0:
        raise OSError(f"SOCKS5 connect failed: {_socks5_status_text(status)}")
    if atyp == 1:
        recv_stage(4, "bound IPv4 address")
    elif atyp == 3:
        domain_length = recv_stage(1, "bound domain length")[0]
        recv_stage(domain_length, "bound domain")
    elif atyp == 4:
        recv_stage(16, "bound IPv6 address")
    else:
        raise OSError(f"SOCKS5 proxy returned unsupported address type {atyp}")
    recv_stage(2, "bound port")


def _socks5_create_connection(
    original_create_connection,
    proxy_url: str,
    address,
    timeout=None,
    source_address=None,
    socket_options=None,
):
    parsed = urlparse(proxy_url)
    if parsed.scheme not in {"socks5", "socks5h"}:
        raise OSError(f"Unsupported proxy scheme: {parsed.scheme}")
    if not parsed.hostname or not parsed.port:
        raise OSError("SOCKS5 proxy host/port is missing")

    if pysocks is not None:
        sock = pysocks.socksocket()
        if timeout is not None:
            sock.settimeout(timeout)
        username = unquote(parsed.username or "") or None
        password = unquote(parsed.password or "") or None
        sock.set_proxy(
            pysocks.SOCKS5,
            parsed.hostname,
            parsed.port,
            rdns=True,
            username=username,
            password=password,
        )
        try:
            host, port = address
            sock.connect((str(host), int(port)))
            return sock
        except Exception:  # noqa: BLE001
            sock.close()
            raise

    sock = original_create_connection(
        (parsed.hostname, parsed.port),
        timeout=timeout,
        source_address=source_address,
        socket_options=socket_options,
    )
    try:
        if timeout is not None:
            sock.settimeout(timeout)
        host, port = address
        _socks5_negotiate(sock, proxy_url, str(host), int(port))
        return sock
    except Exception:  # noqa: BLE001
        sock.close()
        raise


@contextmanager
def socks5_connection_patch(proxy_url: str | None):
    if not proxy_url:
        yield
        return
    with SOCKS5_PATCH_LOCK:
        original = urllib3_util_connection.create_connection

        def patched(address, timeout=None, source_address=None, socket_options=None):
            return _socks5_create_connection(
                original,
                proxy_url,
                address,
                timeout,
                source_address,
                socket_options,
            )

        urllib3_util_connection.create_connection = patched
        try:
            yield
        finally:
            urllib3_util_connection.create_connection = original


class SodexClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.private_key_int = clean_private_key(cfg.private_key)
        self.signer_address = normalize_address(private_key_to_address(self.private_key_int))
        self.user_address = normalize_address(cfg.user_address or self.signer_address)
        self.api_key_header = (cfg.api_key_header or self.signer_address).strip()
        self._last_nonce = 0
        self._nonce_lock = threading.Lock()
        self._symbol_info_by_id: dict[int, dict[str, Any]] = {}
        self.session = requests.Session()
        self.session.trust_env = False
        if is_http_proxy(cfg.proxy_url):
            self.session.proxies.update({"http": cfg.proxy_url, "https": cfg.proxy_url})
        self.session.headers.update(
            {
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "weekend-grid-bot/1.0",
            }
        )

    # ---- signing ----

    def _sign_headers(self, action_type: str, body: dict[str, Any]) -> dict[str, str]:
        with self._nonce_lock:
            nonce = max(int(time.time() * 1000), self._last_nonce + 1)
            self._last_nonce = nonce
        payload = {"type": action_type, "params": body}
        payload_bytes = compact_json(payload).encode("utf-8")
        payload_hash = keccak256(payload_bytes)
        digest = eip712_exchange_action_digest(self.cfg.chain_id, payload_hash, nonce)
        signature = sign_secp256k1_digest(self.private_key_int, digest)
        return {
            "X-API-Key": self.api_key_header,
            "X-API-Sign": "0x01" + signature.hex(),
            "X-API-Nonce": str(nonce),
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        signed: bool = False,
        action_type: str | None = None,
        retries: int = 3,
    ) -> Any:
        url = f"{self.cfg.base_url}{path}"
        payload = drop_none(body or {})
        method_upper = method.upper()
        signed_write = signed and method_upper != "GET"
        last_exc: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                _t0 = time.time()
                headers = self._sign_headers(action_type or "", payload) if signed else {}
                socks_url = self.cfg.proxy_url if is_socks5_proxy(self.cfg.proxy_url) else None
                with socks5_connection_patch(socks_url):
                    response = self.session.request(
                        method,
                        url,
                        params=payload if method_upper == "GET" else None,
                        data=compact_json(payload) if method_upper != "GET" else None,
                        headers=headers,
                        timeout=self.cfg.request_timeout,
                    )
                log.debug("API %s %s -> %s (%.1fs)", method, path, response.status_code, time.time() - _t0)
                if response.status_code in RETRYABLE_STATUS:
                    message = f"retryable HTTP {response.status_code}: {response.text[:300]}"
                    if signed_write:
                        raise AmbiguousWriteError(message)
                    raise SodexApiError(message)
                if response.status_code >= 400:
                    raise _rejection(
                        f"HTTP {response.status_code}: {response.text[:600]}",
                        write=signed_write,
                    )
                if not response.text:
                    return {}
                data = response.json()
                if isinstance(data, dict):
                    if data.get("error"):
                        raise _rejection(str(data["error"]), write=signed_write)
                    code = data.get("code")
                    if code not in {None, 0, "0"}:
                        raise _rejection(
                            str(data.get("message") or data.get("msg") or data)[:600],
                            write=signed_write,
                        )
                return data
            except (requests.RequestException, ValueError, SodexApiError) as exc:
                last_exc = exc
                if signed_write:
                    if isinstance(exc, AmbiguousWriteError):
                        raise
                    if isinstance(exc, (requests.RequestException, ValueError)):
                        raise AmbiguousWriteError(
                            f"signed write acknowledgement unknown path={path}: {exc}"
                        ) from exc
                    # A non-retryable HTTP/API rejection is definitive.
                    raise
                if attempt >= retries:
                    break
                time.sleep(min(2.0, 0.2 * attempt))
        raise SodexApiError(f"请求失败 path={path}: {last_exc}") from last_exc

    @staticmethod
    def _unwrap_list(payload: Any) -> list[Any]:
        if isinstance(payload, list):
            return payload
        # Some SODEX endpoints use an empty JSON object for an explicitly empty
        # collection. Preserve that one unambiguous empty representation, but do
        # not turn an unknown non-empty envelope into "no orders/positions".
        if payload == {}:
            return []
        if isinstance(payload, dict):
            for key in ("data", "result", "rows", "items", "positions", "orders", "balances"):
                val = payload.get(key)
                if isinstance(val, list):
                    return val
            data = payload.get("data")
            if isinstance(data, dict):
                for key in ("balances", "positions", "orders", "rows", "items"):
                    val = data.get(key)
                    if isinstance(val, list):
                        return val
            keys = ", ".join(sorted(str(key) for key in payload))
            raise SodexApiError(f"无法解析列表响应结构 keys=[{keys}]")
        raise SodexApiError(f"无法解析列表响应类型: {type(payload).__name__}")

    # ---- market data ----

    def get_symbols(self) -> Any:
        return self._request("GET", "/markets/symbols")

    def get_klines(self, interval: str = "15m", limit: int = 100) -> Any:
        return self._request(
            "GET",
            f"/markets/{self.cfg.symbol}/klines",
            body={"interval": interval, "limit": limit},
        )

    def get_orderbook(self, limit: int = 5) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/markets/{self.cfg.symbol}/orderbook",
            body={"limit": limit},
        )

    def get_ticker(self) -> dict[str, Any]:
        """Live ticker: last / bid / ask / mid. Empty dict if unavailable."""
        payload = self._request("GET", "/markets/tickers", body={"symbol": self.cfg.symbol})
        for item in self._unwrap_list(payload):
            if not isinstance(item, dict):
                continue
            last = item.get("lastPx") or item.get("lastPrice") or item.get("price")
            bid = item.get("bidPx") or item.get("bidPrice")
            ask = item.get("askPx") or item.get("askPrice")
            if last is None and bid is None and ask is None:
                continue
            last_f = float(last) if last is not None else None
            bid_f = float(bid) if bid is not None else None
            ask_f = float(ask) if ask is not None else None
            mid = (bid_f + ask_f) / 2 if bid_f is not None and ask_f is not None else None
            return {
                "last": last_f,
                "bid": bid_f,
                "ask": ask_f,
                "mid": mid,
            }
        return {}

    # ---- account ----

    def _account_body(self) -> dict[str, Any]:
        return {"accountID": self.cfg.account_id} if self.cfg.account_id > 0 else {}

    def get_balance(self) -> Any:
        return self._request("GET", f"/accounts/{self.user_address}/balances", body=self._account_body())

    def get_state(self) -> Any:
        return self._request("GET", f"/accounts/{self.user_address}/state", body=self._account_body())

    def get_api_keys(self) -> Any:
        return self._request("GET", f"/accounts/{self.user_address}/api-keys", body=self._account_body())

    def get_positions(self) -> Any:
        return self._request("GET", f"/accounts/{self.user_address}/positions", body=self._account_body())

    def get_open_orders(self) -> Any:
        body = drop_none(
            {
                "symbol": self.cfg.symbol,
                **self._account_body(),
            }
        )
        return self._request("GET", f"/accounts/{self.user_address}/orders", body=body)

    def get_order_history(self, limit: int = 100) -> list[dict[str, Any]]:
        payload = self._request(
            "GET",
            f"/accounts/{self.user_address}/orders/history",
            body=drop_none(
                {
                    "symbol": self.cfg.symbol,
                    "limit": min(max(int(limit), 1), 500),
                    **self._account_body(),
                }
            ),
        )
        return [
            self.normalize_order(item)
            for item in self._unwrap_list(payload)
            if isinstance(item, dict)
        ]

    def order_history_by_clord_id(
        self, cl_ord_id: str, limit: int = 100
    ) -> dict[str, Any] | None:
        for order in self.get_order_history(limit=limit):
            if str(order.get("clOrdID") or "") == str(cl_ord_id):
                return order
        return None

    def recent_trades(self, limit: int = 100) -> list[dict[str, Any]]:
        """Most recent fills (read-only). Used to tell 'filled' from 'lost'
        when a tracked order disappears from the book without us cancelling it."""
        payload = self._request(
            "GET",
            f"/accounts/{self.user_address}/trades",
            body=drop_none({"limit": limit, **self._account_body()}),
        )
        out: list[dict[str, Any]] = []
        for item in self._unwrap_list(payload):
            if not isinstance(item, dict):
                continue
            out.append(
                {
                    "clOrdID": item.get("clOrdID") or item.get("clientOrderId"),
                    "orderID": item.get("orderID") or item.get("orderId"),
                    "side": item.get("side"),
                    "price": (
                        item.get("price") or item.get("fillPrice")
                        or item.get("execPrice") or item.get("avgPrice")
                    ),
                    "quantity": (
                        item.get("quantity") or item.get("qty")
                        or item.get("fillQty") or item.get("execQty")
                    ),
                    "time": item.get("time") or item.get("ts"),
                }
            )
        return out

    def recent_trade_clord_ids(self, limit: int = 100) -> set[str] | None:
        """Set of clOrdIDs seen in recent fills; None when the query failed
        (caller then falls back to legacy 'assume filled' behavior)."""
        try:
            return {
                str(t["clOrdID"]) for t in self.recent_trades(limit) if t.get("clOrdID")
            }
        except SodexApiError:
            return None

    def available_margin(self) -> float | None:
        """Free margin reported by the exchange (state.am). Falls back to
        wallet available balance. None when both queries fail."""
        try:
            payload = self._request(
                "GET",
                f"/accounts/{self.user_address}/state",
                body=self._account_body(),
            )
            data = payload.get("data") if isinstance(payload, dict) else payload
            if isinstance(data, dict) and data.get("am") is not None:
                return float(data["am"])
        except SodexApiError:
            pass
        try:
            return self.available_balance()
        except SodexApiError:
            return None

    def set_leverage(self, symbol_id: int, leverage: int) -> Any:
        body = {
            "accountID": self.cfg.account_id,
            "symbolID": symbol_id,
            "leverage": leverage,
            "marginMode": self.cfg.margin_mode,
        }
        try:
            return self._request(
                "POST",
                "/trade/leverage",
                body=body,
                signed=True,
                action_type="updateLeverage",
                retries=1,
            )
        except SodexApiError as exc:
            msg = str(exc).lower()
            if "open positions" in msg or "api key" in msg:
                return {}
            raise

    # ---- orders ----

    def register_symbol_info(self, symbol_id: int, symbol_info: dict[str, Any]) -> None:
        self._symbol_info_by_id[int(symbol_id)] = dict(symbol_info)

    def _symbol_info(self, symbol_id: int) -> dict[str, Any]:
        info = getattr(self, "_symbol_info_by_id", {}).get(int(symbol_id))
        if not info:
            raise OrderValidationError(
                f"symbol metadata unavailable for symbolID={symbol_id}; refusing order"
            )
        return info

    def normalize_order_payload(self, symbol_id: int, raw: dict[str, Any]) -> dict[str, Any]:
        """Normalize and validate one order at the final exchange boundary."""
        info = self._symbol_info(symbol_id)
        try:
            rules = SymbolRules.from_metadata(info)
            try:
                return normalize_order_semantics(raw, rules)
            except SemanticsValidationError as exc:
                if "reference price" not in str(exc):
                    raise
                ticker = self.get_ticker()
                reference = ticker.get("last") or ticker.get("mid")
                rules = SymbolRules.from_metadata(info, reference_price=reference)
                return normalize_order_semantics(raw, rules)
        except SemanticsValidationError as exc:
            raise OrderValidationError(str(exc)) from exc

    def _reconcile_order_identities(self, clord_ids: set[str]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        open_payload = self.get_open_orders()
        for item in self._unwrap_list(open_payload):
            normalized = self.normalize_order(item)
            identity = str(normalized.get("clOrdID") or "")
            if identity in clord_ids:
                found[identity] = {**normalized, "status": "OPEN"}
        for trade in self.recent_trades(limit=max(100, len(clord_ids) * 4)):
            identity = str(trade.get("clOrdID") or "")
            if identity in clord_ids:
                found[identity] = {**trade, "status": "FILLED_OR_PARTIAL"}
        return found

    def place_orders(self, symbol_id: int, orders: list[dict[str, Any]]) -> dict[str, Any]:
        """Batch place. Each order dict:
        {side, type, timeInForce, price?, quantity, reduceOnly, clOrdID, modifier?}
        """
        normalized = [self.normalize_order_payload(symbol_id, order) for order in orders]
        identities = {str(order.get("clOrdID") or "") for order in normalized}
        if "" in identities or len(identities) != len(normalized):
            raise OrderValidationError("every order requires a unique non-empty clOrdID")
        body = {"accountID": self.cfg.account_id, "symbolID": symbol_id, "orders": normalized}
        try:
            result = self._request(
                "POST", "/trade/orders", body=body, signed=True,
                action_type="newOrder", retries=1,
            )
        except AmbiguousWriteError as exc:
            # Reconciling an ambiguous write is itself a network read. If it
            # fails, the write's outcome is still unknown -- it must not surface
            # as a plain `SodexApiError`, because callers (correctly) read that
            # as "the exchange refused it" and drop the identity they were
            # tracking (audit finding F01).
            try:
                found = self._reconcile_order_identities(identities)
            except Exception as reconcile_exc:  # noqa: BLE001 - ambiguity must survive
                raise AmbiguousWriteError(
                    "order acknowledgement unknown and reconciliation failed; not "
                    f"resent; unreconciled clOrdID={sorted(identities)}: "
                    f"{type(reconcile_exc).__name__}: {reconcile_exc}"
                ) from reconcile_exc
            if identities.issubset(found):
                return {
                    "result": {"reconciled": True},
                    "count": len(normalized),
                    "orders": [found[str(order["clOrdID"])] for order in normalized],
                    "reconciled": True,
                }
            missing = sorted(identities - set(found))
            raise AmbiguousWriteError(
                f"order acknowledgement unknown; not resent; unreconciled clOrdID={missing}"
            ) from exc
        return {
            "result": result,
            "count": len(normalized),
            "orders": self._parse_place_results(result),
        }

    @staticmethod
    def _parse_place_results(result: Any) -> list[dict[str, Any]]:
        """Tolerantly extract per-order results from a place response.

        SODEX may return a plain ok/envelope, a list of order results, or a
        nested structure. Returns [] when the shape is unknown; the caller
        then relies on next-tick open-order confirmation.
        """
        if isinstance(result, list):
            node: Any = result
        elif isinstance(result, dict):
            if result.get("success") is False or result.get("ok") is False:
                return []
            node = result.get("data") if isinstance(result.get("data"), (dict, list)) else result
        else:
            return []
        candidates: list[dict[str, Any]] = []

        def collect(node: Any) -> None:
            if isinstance(node, dict):
                if any(k in node for k in ("clOrdID", "clientOrderId", "orderID", "orderId")):
                    candidates.append(node)
                else:
                    for value in node.values():
                        collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)

        collect(node)
        out: list[dict[str, Any]] = []
        for item in candidates:
            out.append(
                {
                    "clOrdID": item.get("clOrdID") or item.get("clientOrderId"),
                    "orderID": item.get("orderID") or item.get("orderId"),
                    "status": str(item.get("status") or item.get("orderStatus") or ""),
                    "quantity": item.get("quantity") or item.get("origQty") or item.get("orderQty"),
                }
            )
        return out

    def place_limit_order(
        self,
        *,
        symbol_id: int,
        side: int,
        price: float,
        quantity: float,
        reduce_only: bool = False,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        cl_ord_id = cl_ord_id or f"wkg-{int(time.time() * 1000)}-{uuid4().hex[:8]}"
        order = {
            "clOrdID": cl_ord_id,
            "modifier": 1,
            "side": side,
            "type": TYPE_LIMIT,
            "timeInForce": TIF_GTC,
            "price": str(price),
            "quantity": str(quantity),
            "reduceOnly": reduce_only,
            "positionSide": POSITION_SIDE,
        }
        return self.place_orders(symbol_id, [order]) | {"clOrdID": cl_ord_id}

    def place_market_order(
        self,
        *,
        symbol_id: int,
        side: int,
        quantity: float,
        reduce_only: bool = False,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        cl_ord_id = cl_ord_id or f"wkg-{int(time.time() * 1000)}-{uuid4().hex[:8]}"
        order = {
            "clOrdID": cl_ord_id,
            "modifier": 1,
            "side": side,
            "type": TYPE_MARKET,
            "timeInForce": TIF_IOC,
            "quantity": str(quantity),
            "reduceOnly": reduce_only,
            "positionSide": POSITION_SIDE,
        }
        return self.place_orders(symbol_id, [order]) | {"clOrdID": cl_ord_id}

    def place_stop_loss(
        self,
        *,
        symbol_id: int,
        side: int,
        stop_price: float,
        quantity: float | None = None,
        cl_ord_id: str | None = None,
    ) -> dict[str, Any]:
        """Place a native stop-loss order for the current position.

        For SODEX position TP/SL orders, modifier=STOP, reduceOnly=true and
        quantity may be omitted to use the full position size.
        """
        cl_ord_id = cl_ord_id or f"wkg-sl-{int(time.time() * 1000)}-{uuid4().hex[:8]}"
        order: dict[str, Any] = {
            "clOrdID": cl_ord_id,
            "modifier": 2,  # STOP (verified live: standalone stop order accepted)
            "side": side,
            "type": TYPE_LIMIT,
            "timeInForce": TIF_GTC,
            "stopPrice": str(stop_price),
            "stopType": STOPTYPE_STOP_LOSS,
            "triggerType": TRIGGERTYPE_MARK_PRICE,
            "reduceOnly": True,
            "positionSide": POSITION_SIDE,
        }
        if quantity is not None:
            order["quantity"] = str(quantity)
        return self.place_orders(symbol_id, [order]) | {"clOrdID": cl_ord_id}

    def cancel_order(self, symbol_id: int, order: dict[str, Any]) -> None:
        identifiers: list[tuple[str, Any]] = []
        if order.get("orderID") is not None:
            identifiers.append(("orderID", order.get("orderID")))
        if order.get("clOrdID"):
            identifiers.append(("clOrdID", order.get("clOrdID")))
        if not identifiers:
            raise SodexApiError(f"Cancel order missing orderID/clOrdID: {order}")

        def body_variants():
            variants = []
            for key, value in identifiers:
                symbol_first = {"symbolID": symbol_id, key: value}
                id_first = {key: value, "symbolID": symbol_id}
                variants.extend(
                    [
                        {"accountID": self.cfg.account_id, "cancels": [symbol_first]},
                        {"accountID": self.cfg.account_id, "symbolID": symbol_id, "cancels": [symbol_first]},
                        {"accountID": self.cfg.account_id, "cancels": [id_first]},
                        {"accountID": self.cfg.account_id, "symbolID": symbol_id, "cancels": [id_first]},
                    ]
                )
            return variants

        last_exc: Exception | None = None
        for action_type in ("cancelOrder", "cancelOrders"):
            for body in body_variants():
                try:
                    self._request(
                        "DELETE",
                        "/trade/orders",
                        body=body,
                        signed=True,
                        action_type=action_type,
                        retries=1,
                    )
                    return
                except AmbiguousWriteError as exc:
                    identity = str(order.get("clOrdID") or "")
                    if identity:
                        # The confirming read can fail; that leaves the cancel
                        # outcome unknown, which must stay ambiguous rather than
                        # becoming "the cancel was refused" (finding F01).
                        try:
                            open_identities = {
                                str(self.normalize_order(item).get("clOrdID") or "")
                                for item in self._unwrap_list(self.get_open_orders())
                            }
                        except Exception as reconcile_exc:  # noqa: BLE001
                            raise AmbiguousWriteError(
                                "cancel acknowledgement unknown and reconciliation "
                                f"failed; not resent: {identity or order.get('orderID')}: "
                                f"{type(reconcile_exc).__name__}: {reconcile_exc}"
                            ) from reconcile_exc
                        if identity not in open_identities:
                            return
                    raise AmbiguousWriteError(
                        f"cancel acknowledgement unknown; not resent: {identity or order.get('orderID')}"
                    ) from exc
                except Exception as exc:  # noqa: BLE001
                    message = str(exc).lower()
                    if any(k in message for k in ("order not found", "order does not exist", "订单不存在")):
                        return
                    last_exc = exc
        if last_exc is not None:
            raise last_exc
        raise SodexApiError(f"Cancel order failed: {order}")

    # ---- normalization helpers ----

    @staticmethod
    def normalize_order(item: dict[str, Any]) -> dict[str, Any]:
        side_raw = find_first_normalized_key(item, {"side"})
        side = int(side_raw) if str(side_raw).isdigit() else (1 if str(side_raw).lower().startswith("b") else 2)
        price_raw = find_first_normalized_key(item, {"price", "limitPrice", "orderPrice"})
        qty_raw = find_first_normalized_key(item, {"quantity", "origQty", "orderQty", "size"})
        stop_raw = find_first_normalized_key(item, {"stopPrice", "triggerPrice", "stop"})
        mod_raw = find_first_normalized_key(item, {"modifier"})
        reduce_raw = find_first_normalized_key_including_zero(item, {"reduceOnly"})
        status_raw = find_first_normalized_key_including_zero(
            item, {"status", "orderStatus"}
        )
        executed_qty_raw = find_first_normalized_key_including_zero(
            item, {"executedQty", "cumQty", "cumulativeQuantity", "filledQty"}
        )
        executed_value_raw = find_first_normalized_key_including_zero(
            item, {"executedValue", "cumValue", "cumulativeValue", "filledValue"}
        )
        avg_price_raw = find_first_normalized_key_including_zero(
            item, {"avgPrice", "averagePrice", "avgFillPrice"}
        )
        return {
            "orderID": find_first_normalized_key(item, {"orderID", "orderId"}),
            "clOrdID": find_first_normalized_key(item, {"clOrdID", "clientOrderId"}),
            "side": side,
            "price": float(price_raw) if price_raw is not None else None,
            "size": float(qty_raw) if qty_raw is not None else 0.0,
            "stop_price": float(stop_raw) if stop_raw is not None else None,
            "modifier": int(mod_raw) if str(mod_raw).isdigit() else None,
            "reduce_only": (
                str(reduce_raw).lower() in {"1", "true", "yes"}
                if reduce_raw is not None else None
            ),
            "status": normalize_status(status_raw),
            "executed_qty": (
                float(executed_qty_raw) if executed_qty_raw is not None else None
            ),
            "executed_value": (
                float(executed_value_raw) if executed_value_raw is not None else None
            ),
            "average_price": (
                float(avg_price_raw) if avg_price_raw is not None else None
            ),
        }

    def resolve_symbol_id(self) -> tuple[int, dict[str, Any]]:
        payload = self.get_symbols()
        for item in self._unwrap_list(payload):
            name = str(item.get("symbol") or item.get("name") or "").upper()
            if name == self.cfg.symbol.upper():
                sid = item.get("symbolID") or item.get("symbolId") or item.get("id")
                if sid is None:
                    raise SodexApiError(f"找到交易对但没有 symbolID: {item}")
                self.register_symbol_info(int(sid), item)
                return int(sid), item
        raise SodexApiError(f"未找到交易对 {self.cfg.symbol}")

    def available_balance(self) -> float:
        payload = self.get_balance()
        for item in self._unwrap_list(payload):
            if not isinstance(item, dict):
                continue
            coin = str(item.get("coin") or item.get("asset") or item.get("currency") or "").upper()
            if coin in {"USDC", "USD", "USDT", "VUSDC"}:
                for key in ("available", "availableBalance", "free"):
                    val = item.get(key)
                    if val is not None:
                        return float(val)
                total = item.get("balance") or item.get("total") or item.get("equity")
                if total is not None:
                    locked = float(item.get("locked") or 0.0)
                    return max(float(total) - locked, 0.0)
        # fallback: search nested
        val = find_first_normalized_key(payload, {"available", "availableBalance", "free"})
        if val is not None:
            return float(val)
        raise SodexApiError("无法解析余额")

    def position_info(self, symbol_id: int) -> dict[str, Any] | None:
        payload = self.get_positions()
        for item in self._unwrap_list(payload):
            if not isinstance(item, dict):
                continue
            symbol_raw = item.get("symbol")
            symbol_id_raw = item.get("symbolID")
            if symbol_id_raw is None:
                symbol_id_raw = item.get("symbolId")
            symbol_text = str(symbol_raw).upper() if symbol_raw is not None else ""
            has_identity = symbol_raw is not None or symbol_id_raw is not None
            matches_symbol = symbol_text in {self.cfg.symbol.upper(), str(symbol_id).upper()}
            matches_id = (
                symbol_id_raw is not None and str(symbol_id_raw) == str(symbol_id)
            )
            if not has_identity:
                unlabeled_qty = find_first_normalized_key(
                    item, {"quantity", "position", "size", "positionAmount", "positionQty", "contracts"}
                )
                if abs(float(unlabeled_qty or 0.0)) > 1e-12:
                    raise SodexApiError(
                        "持仓响应缺少 symbol/symbolID，无法安全归属非零仓位"
                    )
                continue
            if not (matches_symbol or matches_id):
                continue
            qty_raw = find_first_normalized_key(item, {"quantity", "position", "size", "positionAmount"})
            if qty_raw is None:
                qty_raw = find_first_normalized_key(item, {"positionQty", "contracts"})
            qty = float(qty_raw or 0.0)
            if qty == 0 and "position" not in str(item.get("position", "")):
                return None
            entry_raw = find_first_normalized_key(item, {"entryPrice", "avgPrice", "avgEntryPrice"})
            upnl_raw = find_first_normalized_key(item, {"unrealizedPnl", "unrealizedProfit", "uPnl"})
            liq_raw = find_first_normalized_key(item, {"liquidationPrice", "estimatedLiquidationPrice"})
            direction_raw = item.get("side")
            direction = str(direction_raw or item.get("positionSide") or "")
            direction_text = direction.lower()
            if qty > 0 and (
                direction_raw == SIDE_SELL
                or direction_text in {"sell", "short"}
                or direction_text.startswith("short")
            ):
                qty = -qty
            return {
                "quantity": qty,
                "entry_price": float(entry_raw) if entry_raw is not None else None,
                "unrealized_pnl": float(upnl_raw) if upnl_raw is not None else None,
                "liquidation_price": float(liq_raw) if liq_raw is not None else None,
                "direction": direction,
            }
        return None

    def fetch_closed_klines(self, interval: str = "15m", limit: int = 100) -> list[dict[str, Any]]:
        payload = self.get_klines(interval=interval, limit=limit)
        raw = []
        for item in self._unwrap_list(payload):
            if isinstance(item, dict):
                ts = item.get("t") or item.get("openTime") or item.get("timestamp")
                o = item.get("o") or item.get("open")
                h = item.get("h") or item.get("high")
                l = item.get("l") or item.get("low")
                c = item.get("c") or item.get("close")
                if ts is None or o is None or h is None or l is None or c is None:
                    continue
                raw.append(
                    {
                        "open_time_ms": int(ts),
                        "open": float(o),
                        "high": float(h),
                        "low": float(l),
                        "close": float(c),
                    }
                )
            elif isinstance(item, list) and len(item) >= 5:
                raw.append(
                    {
                        "open_time_ms": int(item[0]),
                        "open": float(item[1]),
                        "high": float(item[2]),
                        "low": float(item[3]),
                        "close": float(item[4]),
                    }
                )
        raw.sort(key=lambda k: k["open_time_ms"])
        interval_ms = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000}[interval]
        server_time = None
        if isinstance(payload, dict):
            server_time = payload.get("timestamp") or payload.get("serverTime")
        server_time_ms = int(server_time) if server_time not in {None, ""} else int(time.time() * 1000)
        return [k for k in raw if k["open_time_ms"] + interval_ms <= server_time_ms]
