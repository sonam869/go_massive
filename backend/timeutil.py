"""ISO-8601 instant parsing.

The brief says to compare instants, not strings: some chargers send ``Z``,
some ``+05:30``, some add milliseconds. Every timestamp therefore enters the
service through :func:`parse_instant`, which returns a timezone-aware
``datetime`` in UTC, and leaves it through :func:`to_iso`, which always writes
UTC with a ``Z`` suffix. Comparing is then plain datetime/float comparison.
"""

from datetime import datetime, timezone

# SQLite uses REAL for these, so this is the single unit for "compare instants".
def to_epoch(dt: datetime) -> float:
    return dt.timestamp()


def parse_instant(value) -> datetime | None:
    """Parse an ISO-8601 timestamp into an aware UTC datetime.

    Returns ``None`` when the value is not something we can read as an instant.
    A timestamp without an offset is read as UTC (see README, assumptions).
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    # ``datetime.fromisoformat`` knows how to read ``+00:00`` but not ``Z``.
    if text[-1] in ("z", "Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def to_iso(dt: datetime) -> str:
    """Render an aware datetime as ISO-8601 in UTC, e.g. 2026-11-02T08:27:14Z."""
    dt = dt.astimezone(timezone.utc)
    text = dt.strftime("%Y-%m-%dT%H:%M:%S")
    if dt.microsecond:
        text += f".{dt.microsecond:06d}".rstrip("0")
    return text + "Z"


def epoch_to_iso(epoch: float) -> str:
    return to_iso(datetime.fromtimestamp(epoch, tz=timezone.utc))
