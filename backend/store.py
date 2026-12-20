"""SQLite storage plus the two answers the service has to get right.

Design notes (see README for the long version):

* One row per accepted event, ``event_id`` is the primary key. A retry is an
  ``INSERT OR IGNORE`` that changes nothing, so a duplicate can never move an
  answer.
* No derived state is stored: nothing about "is this charger offline" or "how
  much energy did this session deliver" is written down at ingest time. Every
  answer is computed from the events on disk at the moment it is asked for,
  which is why out-of-order arrival needs no special handling.
* Instants are stored twice: ``ts`` (canonical ISO-8601 UTC, for output) and
  ``ts_epoch`` (a REAL, for comparisons). Comparing floats avoids ever
  comparing timestamp strings.
"""

import sqlite3
import threading

from events import HEARTBEAT, METER_VALUE, SESSION_START, SESSION_STOP, ValidatedEvent
from timeutil import epoch_to_iso

#: A charger is offline when its latest heartbeat is *more than* 300 s older
#: than the instant asked about. Exactly 300 s is still online.
OFFLINE_AFTER_SECONDS = 300

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,     -- dedupe key: same event_id means same event
    type       TEXT NOT NULL,
    charger_id TEXT NOT NULL,
    session_id TEXT,
    meter_wh   INTEGER,
    ts         TEXT NOT NULL,        -- canonical ISO-8601 UTC, for output
    ts_epoch   REAL NOT NULL         -- same instant as a float, for comparison
);
CREATE INDEX IF NOT EXISTS ix_events_charger_ts ON events (charger_id, ts_epoch);
CREATE INDEX IF NOT EXISTS ix_events_type_ts    ON events (type, ts_epoch);
CREATE INDEX IF NOT EXISTS ix_events_session    ON events (session_id, ts_epoch);
"""


class Store:
    """All persistence and all answer computation."""

    def __init__(self, db_path: str = "data.db"):
        self.db_path = db_path
        # FastAPI runs handlers in a thread pool, so the connection is shared
        # across threads and every write takes the lock.
        self._lock = threading.Lock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA journal_mode=WAL")
            # NORMAL keeps the write-ahead log durable across a service crash
            # (only an OS crash can lose the last transactions) and avoids an
            # fsync per event, which on Windows is the difference between
            # ~11 ms and ~1 ms per event.
            self._db.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.DatabaseError:  # :memory: does not support WAL
            pass
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------------- ingest

    def ingest(self, events: list[ValidatedEvent]) -> tuple[int, int]:
        """Store events. Returns (newly stored, duplicates)."""
        stored = duplicates = 0
        with self._lock, self._db:
            for event in events:
                cursor = self._db.execute(
                    "INSERT OR IGNORE INTO events"
                    " (event_id, type, charger_id, session_id, meter_wh, ts, ts_epoch)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    event.row(),
                )
                if cursor.rowcount == 1:
                    stored += 1
                else:
                    duplicates += 1
        return stored, duplicates

    # ----------------------------------------------------------------- reads

    def latest_event_epoch(self) -> float | None:
        row = self._db.execute("SELECT MAX(ts_epoch) AS latest FROM events").fetchone()
        return row["latest"]

    def chargers_at(self, at_epoch: float) -> list[dict]:
        """Every charger with a valid event at or before ``at``, with status."""
        rows = self._db.execute(
            """
            SELECT charger_id,
                   MIN(ts_epoch) AS first_seen_epoch,
                   MAX(CASE WHEN type = ? AND ts_epoch <= ? THEN ts_epoch END) AS heartbeat_epoch
              FROM events
             WHERE ts_epoch <= ?
             GROUP BY charger_id
             ORDER BY charger_id
            """,
            (HEARTBEAT, at_epoch, at_epoch),
        ).fetchall()

        chargers = []
        for row in rows:
            heartbeat = row["heartbeat_epoch"]
            # Only heartbeats keep a charger online; session events never do.
            online = (
                heartbeat is not None
                and (at_epoch - heartbeat) <= OFFLINE_AFTER_SECONDS
            )
            chargers.append(
                {
                    "charger_id": row["charger_id"],
                    "status": "online" if online else "offline",
                    "last_heartbeat": epoch_to_iso(heartbeat) if heartbeat is not None else None,
                    "first_seen": epoch_to_iso(row["first_seen_epoch"]),
                }
            )
        return chargers

    def offline_chargers_at(self, at_epoch: float) -> list[str]:
        return [c["charger_id"] for c in self.chargers_at(at_epoch) if c["status"] == "offline"]

    def session_energy(self, session_id: str) -> dict | None:
        rows = self._db.execute(
            "SELECT session_id, type, charger_id, meter_wh, ts_epoch FROM events"
            " WHERE session_id = ? ORDER BY ts_epoch, event_id",
            (session_id,),
        ).fetchall()
        if not rows:
            return None
        return _answer_for_session(rows)

    def sessions(self) -> list[dict]:
        rows = self._db.execute(
            "SELECT session_id, type, charger_id, meter_wh, ts_epoch FROM events"
            " WHERE session_id IS NOT NULL ORDER BY session_id, ts_epoch, event_id"
        ).fetchall()
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            grouped.setdefault(row["session_id"], []).append(row)
        return [_answer_for_session(grouped[sid]) for sid in sorted(grouped)]


def _answer_for_session(rows: list[sqlite3.Row]) -> dict:
    """Turn one session's events (sorted by instant) into the endpoint 3 answer.

    Order in the file is irrelevant: the earliest session_start and the earliest
    session_stop by timestamp are the session's real start and stop, so a stop
    that arrived before its start is still the stop.
    """
    start = next((row for row in rows if row["type"] == SESSION_START), None)
    stop = next((row for row in rows if row["type"] == SESSION_STOP), None)
    charger_id = (start or rows[0])["charger_id"]

    if start is None:
        # We don't bill a session we can't measure.
        return {
            "session_id": rows[0]["session_id"],
            "charger_id": charger_id,
            "energy_wh": None,
            "status": "missing_start",
        }

    start_reading = start["meter_wh"]
    if stop is not None:
        return {
            "session_id": rows[0]["session_id"],
            "charger_id": charger_id,
            "energy_wh": stop["meter_wh"] - start_reading,
            "status": "completed",
        }

    latest_reading = None
    for row in rows:  # rows are ordered by instant, so the last one wins
        if row["type"] == METER_VALUE:
            latest_reading = row["meter_wh"]
    energy = 0 if latest_reading is None else latest_reading - start_reading
    return {
        "session_id": rows[0]["session_id"],
        "charger_id": charger_id,
        "energy_wh": energy,
        "status": "in_progress",
    }
