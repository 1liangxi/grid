"""Structured logging and WeChat notifications for live trading."""

from __future__ import annotations

import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from typing import Any

import requests


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "output", "logs")
JSONL_PATH = os.path.join(LOG_DIR, "live_events.jsonl")
APP_LOG_PATH = os.path.join(LOG_DIR, "live_trading.log")
# Bound on the structured event log. Normal live operation writes ~305 rows / 38.5 KB per day
# (measured), so 64 MB x 6 files is decades of headroom; the cap exists for the abnormal case, where a
# defect logs once per tick and grew the file to 3.6 GB in one worktree before this bound existed.
JSONL_MAX_BYTES = 64 * 1024 * 1024
JSONL_BACKUP_COUNT = 5


def configure_file_logging() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) and h.baseFilename == os.path.abspath(APP_LOG_PATH) for h in root.handlers):
        return
    handler = RotatingFileHandler(
        APP_LOG_PATH,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)


class StructuredLogger:
    def __init__(
        self,
        path: str = JSONL_PATH,
        *,
        max_bytes: int = JSONL_MAX_BYTES,
        backup_count: int = JSONL_BACKUP_COUNT,
    ):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.path = path
        self.max_bytes = int(max_bytes)
        self.backup_count = int(backup_count)
        # Errors the engine logs and survives. `low_freq_tick` catches phase
        # failures, records them and carries on, so a report whose only error
        # field counts *outer* exceptions can read as clean while a phase was
        # failing on every tick (audit finding F11, 2026-09-17). Counting them at
        # the one funnel every phase uses means a future call site cannot be
        # forgotten, and `by_phase` says where they came from.
        self.error_counts: dict[str, int] = {}
        self.error_count = 0

    def record_error(self, event_kind: str, **data: Any) -> None:
        phase = str(data.get("phase") or event_kind)
        self.error_counts[phase] = self.error_counts.get(phase, 0) + 1
        self.error_count += 1

    def rotated_paths(self) -> list[str]:
        return [f"{self.path}.{index}" for index in range(1, self.backup_count + 1)]

    def _rotate_if_needed(self, incoming: int) -> None:
        """Keep the JSONL bounded: `live_events.jsonl`, `.1` .. `.N`, the oldest dropped.

        The file is appended to once per event and had no size limit, so a defect that logs every tick grew
        it without bound -- measured 2026-09-15: 3.6 GB in one research worktree and 1.0 GB in the main one,
        with 99 % of the rows a single repeated event. Normal operation is tiny by comparison, so the cap
        only bites when something is already wrong, which is precisely when the disk must not fill up.
        Same policy as the application log above, which has rotated at 10 MB x 5 since it was written.

        `max_bytes <= 0` disables rotation, which is what the tests use when they need a pathological log.
        """
        if self.max_bytes <= 0:
            return
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return
        if size + incoming <= self.max_bytes:
            return
        if self.backup_count < 1:
            try:
                os.remove(self.path)
            except OSError:
                pass
            return
        for index in range(self.backup_count - 1, 0, -1):
            source = f"{self.path}.{index}"
            if os.path.exists(source):
                os.replace(source, f"{self.path}.{index + 1}")
        os.replace(self.path, f"{self.path}.1")

    def event(self, event_kind: str, **data: Any) -> None:
        """Append one JSONL event. `event_kind` is the event's NAME, not a field.

        The first parameter used to be called `kind`, which collided with any caller that also passed
        a `kind=` FIELD: `engine.py` emitted `logger.event("data_not_ready", kind=kind, ...)` and that
        call raised `TypeError: got multiple values for argument 'kind'` every time it was reached, in
        live operation as well as in replay. The event was therefore never written, and the exception
        was swallowed by the caller's own error handler (`engine.py:2042`), which retried the same
        pending decision every minute for the rest of the window. Renaming the parameter removes the
        collision; the guard below removes the silent alternative, because `{"kind": event_kind,
        **data}` would otherwise let a `kind` field quietly overwrite the event's name.
        """
        if "kind" in data:
            raise ValueError(
                "event() field 'kind' collides with the event name; rename the field "
                f"(event_kind={event_kind!r}, fields={sorted(data)})"
            )
        if event_kind == "error":
            self.record_error(event_kind, **data)
        record = {
            "ts_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": event_kind,
            **data,
        }
        payload = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        self._rotate_if_needed(len(payload.encode("utf-8")))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(payload)

    def tail(self, limit: int = 200) -> list[dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        lines = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        lines.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return lines[-limit:]


class WechatNotifier:
    def __init__(self, webhook: str = ""):
        self.webhook = webhook
        self.session = requests.Session()
        self._last_key = ""
        self._last_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.webhook)

    def send(self, title: str, body: str) -> None:
        if not self.enabled:
            return
        try:
            self.session.post(
                self.webhook,
                json={"msgtype": "markdown", "markdown": {"content": f"**{title}**\n{body}"}},
                timeout=10,
            )
        except Exception as exc:  # noqa: BLE001
            logging.getLogger("live_trading.notify").warning("WeChat send failed: %s", exc)

    def error(self, key: str, body: str, dedup_seconds: float = 300.0) -> None:
        now = time.time()
        if key == self._last_key and now - self._last_at < dedup_seconds:
            return
        self._last_key = key
        self._last_at = now
        self.send("⚠️ 实盘异常", body)

    def event(self, title: str, body: str) -> None:
        self.send(title, body)
