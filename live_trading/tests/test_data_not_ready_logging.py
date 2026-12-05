"""Regression tests for the `data_not_ready` logging collision.

The defect: `StructuredLogger.event`'s first parameter was named `kind`, and `engine.py` emitted
`logger.event("data_not_ready", kind=kind, ...)`. The positional argument bound to `kind`, the
`kind=` field then collided, and the call raised
`TypeError: got multiple values for argument 'kind'` **every time it was reached** -- in live
operation as well as in replay. The event was never written, and the exception was swallowed by the
caller's own error handler, which then retried the same pending decision every minute.

Three tests, because there were three separate ways to get this wrong:

1. the exact shape the engine uses must log, and must log the event name as `kind`;
2. a `kind=` field must be REFUSED rather than silently overwriting the event name (the old
   `{"kind": kind, **data}` construction would have let it win);
3. the engine's own call site must not reintroduce the collision -- asserted against the source, so a
   future edit that renames the field back fails here rather than in production.
"""

from __future__ import annotations

import inspect
import json
import pathlib
import re
import tempfile
import unittest

from live_trading import engine as engine_module
from live_trading.logger import StructuredLogger


class DataNotReadyLoggingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(pathlib.Path(self.tmp.name) / "events.jsonl")
        self.logger = StructuredLogger(self.path)

    def _lines(self) -> list[dict]:
        p = pathlib.Path(self.path)
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x]

    def test_engine_call_shape_logs_with_the_event_name_as_kind(self) -> None:
        self.logger.event(
            "data_not_ready",
            decision_kind="grid",
            coin="ETH",
            scheduled_utc="2023-01-02T16:00:00+00:00",
            status={"status": "WARMUP"},
        )
        (line,) = self._lines()
        self.assertEqual(line["kind"], "data_not_ready")
        self.assertEqual(line["decision_kind"], "grid")
        self.assertEqual(line["coin"], "ETH")

    def test_a_kind_field_is_refused_rather_than_overwriting_the_event_name(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self.logger.event("data_not_ready", kind="grid")
        self.assertIn("collides with the event name", str(ctx.exception))
        self.assertEqual(self._lines(), [])

    def test_engine_does_not_pass_a_kind_field_to_the_logger(self) -> None:
        source = inspect.getsource(engine_module.LiveEngine._evaluate_due_events)
        self.assertIn('"data_not_ready"', source, "the data_not_ready emit has moved or been removed")
        # A plain `assertNotIn("kind=kind", ...)` is wrong here: the corrected field name
        # `decision_kind=kind` CONTAINS that substring. Match on a delimiter boundary instead.
        self.assertIsNone(
            re.search(r"[\s,(]kind=kind\b", source),
            "a bare `kind=` field is back in _evaluate_due_events",
        )
        self.assertIn("decision_kind=kind", source)

    def test_no_module_passes_a_kind_field_to_the_structured_logger(self) -> None:
        """Scan the whole package, not just the two sites that were wrong.

        Both call sites were found one at a time: `data_not_ready` first, then `decision_deferred`,
        which is the handler that catches a failed decision -- so its own TypeError REPLACED the
        original exception and the real cause of a deferred decision was never logged anywhere. A
        scan over every module is what stops the third one from being found in production.
        """
        package = pathlib.Path(engine_module.__file__).resolve().parent
        offenders = []
        for path in sorted(package.rglob("*.py")):
            if path.name == "logger.py":  # the guard and its docstring name the pattern on purpose
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                stripped = line.strip()
                if stripped in ("kind=kind", "kind=kind,") or stripped.startswith("kind=kind,"):
                    offenders.append(f"{path.name}:{lineno}: {stripped}")
        self.assertEqual(offenders, [], f"`kind=` field collides with the logger's event name: {offenders}")


if __name__ == "__main__":
    unittest.main()
