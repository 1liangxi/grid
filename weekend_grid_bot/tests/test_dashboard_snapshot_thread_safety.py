from __future__ import annotations

import json
import threading

from weekend_grid_bot.dashboard import Dashboard


def test_dashboard_snapshot_detaches_nested_update_values() -> None:
    dashboard = Dashboard(0)
    payload = {
        "events": [{"kind": "fills", "detail": [{"price": 63000}]}],
        "weekly": {"decision": "run"},
    }

    dashboard.update_snapshot(payload)
    payload["events"][0]["detail"][0]["price"] = 1
    payload["weekly"]["decision"] = "mutated"

    snapshot = dashboard.snapshot_copy()
    assert snapshot["events"][0]["detail"][0]["price"] == 63000
    assert snapshot["weekly"]["decision"] == "run"


def test_dashboard_snapshot_copy_does_not_expose_internal_mutable_state() -> None:
    dashboard = Dashboard(0)
    dashboard.update_snapshot({"events": [{"kind": "deploy"}]})

    first = dashboard.snapshot_copy()
    first["events"].append({"kind": "tampered"})

    second = dashboard.snapshot_copy()
    assert second["events"] == [{"kind": "deploy"}]


def test_dashboard_snapshot_can_be_serialized_while_updates_run() -> None:
    dashboard = Dashboard(0)
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            for i in range(1000):
                dashboard.update_snapshot(
                    {
                        "events": [{"kind": "fills", "seq": i}],
                        "history": [{"seq": i, "values": list(range(10))}],
                        "weekly": {"decision": str(i)},
                    }
                )
        except BaseException as exc:  # pragma: no cover - failure transport
            errors.append(exc)

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        while thread.is_alive():
            json.dumps(dashboard.snapshot_copy(), ensure_ascii=False)
    finally:
        thread.join()

    assert errors == []
    json.dumps(dashboard.snapshot_copy(), ensure_ascii=False)
