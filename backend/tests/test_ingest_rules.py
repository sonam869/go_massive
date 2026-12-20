"""Section 03/04: which events are stored, rejected, or accepted and ignored."""

from helpers import (
    heartbeat,
    meter_value,
    post_all,
    session_start,
    session_stop,
    status_notification,
)

AT = "2026-11-02T09:00:00Z"


# --------------------------------------------------------------- acceptance


def test_valid_heartbeat_is_accepted_and_onboards_charger(client):
    response = client.post("/events", json=heartbeat(charger_id="CHG-1", timestamp="2026-11-02T06:00:00Z"))
    assert response.status_code == 201

    body = client.get("/chargers", params={"at": AT}).json()
    assert [c["charger_id"] for c in body["chargers"]] == ["CHG-1"]


def test_session_event_onboards_charger_with_no_heartbeat(client):
    """A charger's first event may be a session event, with no registration step."""
    assert client.post("/events", json=session_start(charger_id="CHG-7")).status_code == 201

    body = client.get("/chargers", params={"at": AT}).json()
    assert body["chargers"][0]["charger_id"] == "CHG-7"
    assert body["chargers"][0]["last_heartbeat"] is None
    assert body["chargers"][0]["status"] == "offline"


# ---------------------------------------------------------------- rejection


def test_heartbeat_without_event_id_returns_400_and_stores_nothing(client):
    event = heartbeat(charger_id="CHG-1")
    del event["event_id"]

    assert client.post("/events", json=event).status_code == 400
    # Nothing from a rejected event is stored, so the charger is not onboarded.
    assert client.get("/chargers", params={"at": AT}).json()["chargers"] == []
    assert client.get("/chargers/offline", params={"at": AT}).json()["offline"] == []


def test_heartbeat_without_charger_id_returns_400(client):
    event = heartbeat()
    del event["charger_id"]

    assert client.post("/events", json=event).status_code == 400


def test_heartbeat_without_timestamp_returns_400(client):
    event = heartbeat()
    del event["timestamp"]

    assert client.post("/events", json=event).status_code == 400


def test_meter_value_without_meter_wh_returns_400(client):
    event = meter_value(session_id="SES-1")
    del event["meter_wh"]

    assert client.post("/events", json=event).status_code == 400
    # The session must not become known from a rejected event.
    assert client.get("/sessions/SES-1/energy").status_code == 404


def test_session_start_without_session_id_returns_400(client):
    event = session_start()
    del event["session_id"]

    assert client.post("/events", json=event).status_code == 400


def test_session_stop_without_meter_wh_returns_400(client):
    event = session_stop(session_id="SES-1")
    del event["meter_wh"]

    assert client.post("/events", json=event).status_code == 400


def test_timestamp_that_is_not_an_instant_returns_400(client):
    assert client.post("/events", json=heartbeat(timestamp="yesterday")).status_code == 400
    assert client.post("/events", json=heartbeat(timestamp="2026-13-45T66:00:00Z")).status_code == 400
    assert client.post("/events", json=heartbeat(timestamp=1234567890)).status_code == 400


def test_body_that_is_not_json_object_returns_400(client):
    assert client.post("/events", content=b"not json").status_code == 400
    assert client.post("/events", json=[1, 2, 3]).status_code == 400


def test_empty_event_returns_400(client):
    assert client.post("/events", json={}).status_code == 400


# --------------------------------------------------------- accepted, ignored


def test_unknown_event_type_is_accepted_and_ignored(client):
    response = client.post("/events", json=status_notification(charger_id="CHG-9"))
    assert 200 <= response.status_code < 300

    # It onboards nothing and answers nothing.
    assert client.get("/chargers", params={"at": AT}).json()["chargers"] == []
    assert client.get("/sessions").json()["sessions"] == []


def test_unknown_event_type_is_ignored_even_without_the_usual_fields(client):
    """Section 03: any other type has no required fields here."""
    response = client.post("/events", json={"type": "firmware_boot"})
    assert 200 <= response.status_code < 300
    assert client.get("/chargers", params={"at": AT}).json()["chargers"] == []


# --------------------------------------------------------------- duplicates


def test_duplicate_event_id_is_accepted(client):
    event = heartbeat(charger_id="CHG-1")
    first = client.post("/events", json=event)
    second = client.post("/events", json=dict(event))

    assert first.status_code == 201
    assert 200 <= second.status_code < 300
    assert second.json()["status"] == "duplicate"


def test_duplicate_does_not_change_energy(client):
    start = session_start(session_id="SES-1", meter_wh=1000)
    stop = session_stop(session_id="SES-1", meter_wh=1500)
    post_all(client, [start, stop])

    before = client.get("/sessions/SES-1/energy").json()
    # The same two events sent again, as the network would on a retry.
    post_all(client, [dict(start), dict(stop)])
    after = client.get("/sessions/SES-1/energy").json()

    assert before == after == {
        "session_id": "SES-1",
        "charger_id": "CHG-1",
        "energy_wh": 500,
        "status": "completed",
    }


def test_duplicate_does_not_duplicate_a_charger(client):
    event = heartbeat(charger_id="CHG-1")
    post_all(client, [event, dict(event)])

    body = client.get("/chargers", params={"at": AT}).json()
    assert len(body["chargers"]) == 1


# ------------------------------------------------------------------- batches


def test_json_array_is_accepted_as_a_bonus(client):
    response = client.post(
        "/events",
        json=[heartbeat(charger_id="CHG-1"), session_start(session_id="SES-1", charger_id="CHG-1")],
    )
    assert response.status_code == 201
    assert response.json()["accepted"] == 2


def test_array_with_one_malformed_event_stores_nothing(client):
    bad = meter_value(session_id="SES-1")
    del bad["meter_wh"]

    response = client.post("/events", json=[heartbeat(charger_id="CHG-1"), bad])
    assert response.status_code == 400
    assert response.json()["index"] == 1
    assert client.get("/chargers", params={"at": AT}).json()["chargers"] == []
