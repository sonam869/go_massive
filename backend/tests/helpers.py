"""Event builders, so each test shows only what it is about."""

import itertools

_counter = itertools.count(1)


def _event_id() -> str:
    return f"evt_test_{next(_counter):05d}"


def heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z", event_id=None):
    return {
        "event_id": event_id or _event_id(),
        "type": "heartbeat",
        "charger_id": charger_id,
        "timestamp": timestamp,
    }


def session_start(session_id="SES-1", charger_id="CHG-1", meter_wh=1000, timestamp="2026-11-02T06:00:00Z", event_id=None):
    return {
        "event_id": event_id or _event_id(),
        "type": "session_start",
        "charger_id": charger_id,
        "session_id": session_id,
        "meter_wh": meter_wh,
        "timestamp": timestamp,
    }


def meter_value(session_id="SES-1", charger_id="CHG-1", meter_wh=1000, timestamp="2026-11-02T06:10:00Z", event_id=None):
    return {
        "event_id": event_id or _event_id(),
        "type": "meter_value",
        "charger_id": charger_id,
        "session_id": session_id,
        "meter_wh": meter_wh,
        "timestamp": timestamp,
    }


def session_stop(session_id="SES-1", charger_id="CHG-1", meter_wh=1000, timestamp="2026-11-02T07:00:00Z", event_id=None):
    return {
        "event_id": event_id or _event_id(),
        "type": "session_stop",
        "charger_id": charger_id,
        "session_id": session_id,
        "meter_wh": meter_wh,
        "timestamp": timestamp,
    }


def status_notification(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z", event_id=None):
    return {
        "event_id": event_id or _event_id(),
        "type": "status_notification",
        "charger_id": charger_id,
        "timestamp": timestamp,
        "status": "Available",
    }


def post_all(client, events):
    """POST each event one at a time, as the grader replays the file."""
    return [client.post("/events", json=event) for event in events]
