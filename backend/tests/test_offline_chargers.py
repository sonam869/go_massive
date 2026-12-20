"""Section 05 endpoint 2: which chargers have gone silent.

The rule: a charger is offline at ``at`` if it has at least one valid event
timestamped at or before ``at``, and either it has no heartbeat at or before
``at`` or its latest such heartbeat is *more than* 300 s earlier.
"""

from helpers import heartbeat, post_all, session_start, session_stop

BASE = "2026-11-02T06:00:00Z"


def offline_at(client, at):
    return client.get("/chargers/offline", params={"at": at})


def test_charger_known_only_from_session_events_is_offline(client):
    post_all(client, [session_start(charger_id="CHG-1", timestamp=BASE)])

    assert offline_at(client, "2026-11-02T06:00:01Z").json()["offline"] == ["CHG-1"]


def test_session_events_do_not_keep_a_silent_charger_online(client):
    """Only heartbeats keep a charger online."""
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-1", timestamp=BASE),
            session_start(charger_id="CHG-1", timestamp="2026-11-02T06:04:00Z"),
            session_stop(charger_id="CHG-1", timestamp="2026-11-02T06:04:30Z"),
        ],
    )

    # The heartbeat is 301 s old at this instant: still offline, even though
    # session events arrived 61 s earlier.
    assert offline_at(client, "2026-11-02T06:05:01Z").json()["offline"] == ["CHG-1"]


def test_heartbeat_exactly_300_seconds_old_is_still_online(client):
    post_all(client, [heartbeat(charger_id="CHG-1", timestamp=BASE)])

    assert offline_at(client, "2026-11-02T06:05:00Z").json()["offline"] == []


def test_heartbeat_301_seconds_old_is_offline(client):
    post_all(client, [heartbeat(charger_id="CHG-1", timestamp=BASE)])

    assert offline_at(client, "2026-11-02T06:05:01Z").json()["offline"] == ["CHG-1"]


def test_heartbeat_after_at_does_not_count(client):
    """A heartbeat timestamped after ``at`` is invisible to that question."""
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-1", timestamp=BASE),
            heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:10:00Z"),
        ],
    )

    # At 06:05:01 the only usable heartbeat is the 06:00 one -> offline.
    assert offline_at(client, "2026-11-02T06:05:01Z").json()["offline"] == ["CHG-1"]
    # At 06:12 the 06:10 heartbeat is 120 s old -> online.
    assert offline_at(client, "2026-11-02T06:12:00Z").json()["offline"] == []


def test_charger_first_seen_after_at_is_not_listed(client):
    post_all(client, [heartbeat(charger_id="CHG-1", timestamp="2026-11-02T07:00:00Z")])

    body = offline_at(client, "2026-11-02T06:00:00Z").json()
    assert body["offline"] == []
    assert body["at"] == "2026-11-02T06:00:00Z"


def test_offline_list_is_sorted(client):
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-9", timestamp=BASE),
            heartbeat(charger_id="CHG-2", timestamp=BASE),
            heartbeat(charger_id="CHG-1", timestamp=BASE),
        ],
    )

    assert offline_at(client, "2026-11-02T07:00:00Z").json()["offline"] == ["CHG-1", "CHG-2", "CHG-9"]


def test_out_of_order_heartbeats_use_the_latest_instant_not_the_last_arrival(client):
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:04:00Z"),
            heartbeat(charger_id="CHG-1", timestamp=BASE),  # arrives later, but is older
        ],
    )

    assert offline_at(client, "2026-11-02T06:05:00Z").json()["offline"] == []


def test_at_is_required(client):
    response = client.get("/chargers/offline")

    assert response.status_code == 400


def test_at_that_is_not_a_timestamp_returns_400(client):
    assert client.get("/chargers/offline", params={"at": "not-a-time"}).status_code == 400
    assert offline_at(client, "").status_code == 400


def test_at_with_an_offset_means_the_same_instant_as_utc(client):
    """+05:30 and Z report the same instant, and the answer echoes UTC."""
    post_all(client, [heartbeat(charger_id="CHG-1", timestamp="2026-11-02T11:30:00+05:30")])

    with_offset = offline_at(client, "2026-11-02T14:05:01+05:30").json()
    with_utc = offline_at(client, "2026-11-02T08:35:01Z").json()

    assert with_offset == with_utc
    assert with_offset["at"] == "2026-11-02T08:35:01Z"


def test_timestamps_with_milliseconds_are_compared_as_instants(client):
    post_all(client, [heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:00:00.000Z")])

    assert offline_at(client, "2026-11-02T06:05:00.000Z").json()["offline"] == []
    assert offline_at(client, "2026-11-02T06:05:00.001Z").json()["offline"] == ["CHG-1"]
