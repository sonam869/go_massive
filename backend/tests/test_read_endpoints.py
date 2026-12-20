"""Section 06 endpoints 4 and 5: the two read endpoints the frontend needs."""

from helpers import heartbeat, meter_value, post_all, session_start, session_stop

AT = "2026-11-02T09:00:00Z"


def test_chargers_lists_every_charger_with_status_last_heartbeat_and_first_seen(client):
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-2", timestamp="2026-11-02T06:00:20Z"),
            heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:30:00Z"),  # CHG-1 seen first here
            heartbeat(charger_id="CHG-1", timestamp=AT.replace("09:00", "08:58")),
        ],
    )

    body = client.get("/chargers", params={"at": AT}).json()

    assert body["at"] == AT
    assert body["chargers"] == [
        {
            "charger_id": "CHG-1",
            "status": "online",
            "last_heartbeat": "2026-11-02T08:58:00Z",
            "first_seen": "2026-11-02T06:30:00Z",
        },
        {
            "charger_id": "CHG-2",
            "status": "offline",
            "last_heartbeat": "2026-11-02T06:00:20Z",
            "first_seen": "2026-11-02T06:00:20Z",
        },
    ]


def test_chargers_shows_null_last_heartbeat_when_there_is_none(client):
    post_all(client, [session_start(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z")])

    charger = client.get("/chargers", params={"at": AT}).json()["chargers"][0]
    assert charger["last_heartbeat"] is None
    assert charger["status"] == "offline"
    assert charger["first_seen"] == "2026-11-02T06:00:00Z"


def test_chargers_ignores_events_after_at(client):
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z"),
            heartbeat(charger_id="CHG-2", timestamp="2026-11-02T10:00:00Z"),  # after at
        ],
    )

    chargers = client.get("/chargers", params={"at": AT}).json()["chargers"]
    assert [c["charger_id"] for c in chargers] == ["CHG-1"]


def test_chargers_defaults_to_the_latest_event_timestamp_ingested(client):
    post_all(
        client,
        [
            heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z"),
            heartbeat(charger_id="CHG-2", timestamp="2026-11-02T10:00:00Z"),
        ],
    )

    body = client.get("/chargers").json()
    assert body["at"] == "2026-11-02T10:00:00Z"
    assert [c["status"] for c in body["chargers"]] == ["offline", "online"]


def test_chargers_on_empty_storage_answers_with_an_empty_list(client):
    body = client.get("/chargers").json()
    assert body == {"at": None, "chargers": []}


def test_chargers_rejects_an_invalid_at(client):
    assert client.get("/chargers", params={"at": "yesterday"}).status_code == 400


def test_sessions_lists_every_session_sorted_with_status_and_energy(client):
    post_all(
        client,
        [
            session_start(session_id="SES-Z", charger_id="CHG-1", meter_wh=100, timestamp="2026-11-02T06:00:00Z"),
            session_stop(session_id="SES-Z", charger_id="CHG-1", meter_wh=400, timestamp="2026-11-02T07:00:00Z"),
            session_start(session_id="SES-A", charger_id="CHG-2", meter_wh=1000, timestamp="2026-11-02T06:00:00Z"),
            meter_value(session_id="SES-A", charger_id="CHG-2", meter_wh=1250, timestamp="2026-11-02T06:30:00Z"),
            meter_value(session_id="SES-M", charger_id="CHG-3", meter_wh=9, timestamp="2026-11-02T06:30:00Z"),
        ],
    )

    sessions = client.get("/sessions").json()["sessions"]

    assert [s["session_id"] for s in sessions] == ["SES-A", "SES-M", "SES-Z"]
    assert sessions[0] == {
        "session_id": "SES-A",
        "charger_id": "CHG-2",
        "status": "in_progress",
        "energy_wh": 250,
    }
    # A session whose start never arrived has no energy to report.
    assert sessions[1] == {
        "session_id": "SES-M",
        "charger_id": "CHG-3",
        "status": "missing_start",
        "energy_wh": None,
    }
    assert sessions[2]["status"] == "completed"
    assert sessions[2]["energy_wh"] == 300


def test_sessions_is_empty_on_empty_storage(client):
    assert client.get("/sessions").json() == {"sessions": []}
