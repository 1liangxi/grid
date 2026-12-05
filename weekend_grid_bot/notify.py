"""WeChat Work (企业微信) webhook notifications with delivery confirmation."""

from __future__ import annotations

import logging
import time

import requests

from .sodex_client import is_http_proxy, is_socks5_proxy, socks5_connection_patch

log = logging.getLogger("weekend_grid.notify")


class Notifier:
    def __init__(self, webhook: str = "", proxy_url: str = ""):
        self.webhook = webhook
        self.proxy_url = proxy_url
        self.session = requests.Session()
        self.session.trust_env = False
        if is_http_proxy(proxy_url):
            self.session.proxies.update({"http": proxy_url, "https": proxy_url})
        self._last_error_key = ""
        self._last_error_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.webhook)

    def send(self, title: str, body: str) -> bool:
        """Send one webhook message and return True only after WeChat confirms it."""
        if not self.enabled:
            return False
        try:
            socks_url = self.proxy_url if is_socks5_proxy(self.proxy_url) else None
            with socks5_connection_patch(socks_url):
                response = self.session.post(
                    self.webhook,
                    json={"msgtype": "markdown", "markdown": {"content": f"**{title}**\n{body}"}},
                    timeout=10,
                )
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError as exc:
                log.warning("通知发送失败: 企业微信响应不是合法 JSON: %s", exc)
                return False
            if not isinstance(payload, dict) or str(payload.get("errcode")) != "0":
                errcode = payload.get("errcode") if isinstance(payload, dict) else None
                errmsg = payload.get("errmsg") if isinstance(payload, dict) else None
                log.warning("通知发送失败: 企业微信 errcode=%s errmsg=%s", errcode, errmsg)
                return False
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("通知发送失败: %s", exc)
            return False

    def error(self, key: str, body: str, dedup_seconds: float = 300.0) -> None:
        now = time.time()
        if key == self._last_error_key and now - self._last_error_at < dedup_seconds:
            return
        if self.send("⚠️ 异常", body):
            self._last_error_key = key
            self._last_error_at = now

    def startup(self, body: str) -> None:
        self.send("🚀 启动", body)

    def deploy(self, body: str) -> None:
        self.send("🧩 部署网格", body)

    def stop(self, body: str) -> None:
        self.send("🛑 止损", body)

    def session_end(self, body: str) -> None:
        self.send("✅ 会话结束", body)
