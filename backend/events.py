"""Event validation: which events are stored, which are rejected, which are ignored.

This module is the whole of section 03/04's rules, in one readable place:

* ``heartbeat``, ``session_start``, ``meter_value``, ``session_stop`` are the
  four types the service cares about ("session events" = the last three).
* Any other type is accepted and ignored - nothing about it is stored, and it
  does not onboard a charger.
* An event of the four types that is missing a field its type requires is
  rejected, and nothing from it is stored.
"""

from timeutil import parse_instant, to_epoch, to_iso

HEARTBEAT = "heartbeat"
SESSION_START = "session_start"
METER_VALUE = "meter_value"
SESSION_STOP = "session_stop"

#: Types stored and used for every answer.
KNOWN_TYPES = frozenset({HEARTBEAT, SESSION_START, METER_VALUE, SESSION_STOP})

#: Types that belong to a session (they must carry session_id and meter_wh).
SESSION_TYPES = frozenset({SESSION_START, METER_VALUE, SESSION_STOP})

#: Required by every event of the four known types (section 03).
BASE_FIELDS = ("event_id", "type", "charger_id", "timestamp")


class MalformedEvent(ValueError):
    """The event is of a known type but missing a field that type requires."""


class ValidatedEvent:
    """A stored-ready event. Only built for the four known types."""

    __slots__ = ("event_id", "type", "charger_id", "session_id", "meter_wh", "ts", "ts_epoch")

    def __init__(self, event_id, type, charger_id, session_id, meter_wh, ts, ts_epoch):
        self.event_id = event_id
        self.type = type
        self.charger_id = charger_id
        self.session_id = session_id
        self.meter_wh = meter_wh
        self.ts = ts              # canonical ISO-8601 UTC string
        self.ts_epoch = ts_epoch  # same instant as a float, for comparisons

    def row(self):
        return (
            self.event_id,
            self.type,
            self.charger_id,
            self.session_id,
            self.meter_wh,
            self.ts,
            self.ts_epoch,
        )


def _require_text(raw: dict, field: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise MalformedEvent(f"missing or invalid field: {field}")
    return value


def validate(raw) -> ValidatedEvent | None:
    """Validate one event.

    Returns a :class:`ValidatedEvent` for the four known types, ``None`` for any
    other type (accepted and ignored), and raises :class:`MalformedEvent` when a
    known type is missing a field it requires.
    """
    if not isinstance(raw, dict):
        raise MalformedEvent("event must be a JSON object")

    event_type = raw.get("type")
    if not isinstance(event_type, str) or not event_type.strip():
        # We cannot classify it, so we cannot know which fields it requires.
        raise MalformedEvent("missing or invalid field: type")
    if event_type not in KNOWN_TYPES:
        # "Any other type has no required fields here: it is accepted and ignored."
        return None

    for field in BASE_FIELDS:
        if field not in raw:
            raise MalformedEvent(f"missing field: {field}")

    event_id = _require_text(raw, "event_id")
    charger_id = _require_text(raw, "charger_id")

    instant = parse_instant(raw.get("timestamp"))
    if instant is None:
        raise MalformedEvent("missing or invalid field: timestamp")

    session_id = None
    meter_wh = None
    if event_type in SESSION_TYPES:
        # "Session events only" -> session_id, and the meter_wh register reading.
        session_id = _require_text(raw, "session_id")
        meter_wh = raw.get("meter_wh")
        if isinstance(meter_wh, bool) or not isinstance(meter_wh, int):
            raise MalformedEvent("missing or invalid field: meter_wh")

    return ValidatedEvent(
        event_id=event_id,
        type=event_type,
        charger_id=charger_id,
        session_id=session_id,
        meter_wh=meter_wh,
        ts=to_iso(instant),
        ts_epoch=to_epoch(instant),
    )
