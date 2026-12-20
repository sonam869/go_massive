"""Section 05 endpoint 3: how much energy a session delivered."""

from helpers import meter_value, post_all, session_start, session_stop


def energy(client, session_id="SES-1"):
    return client.get(f"/sessions/{session_id}/energy")


def test_completed_session_energy_is_stop_reading_minus_start_reading(client):
    post_all(
        client,
        [
            session_start(session_id="SES-1", charger_id="CHG-335", meter_wh=1_000_000, timestamp="2026-11-02T06:00:00Z"),
            meter_value(session_id="SES-1", charger_id="CHG-335", meter_wh=1_005_000, timestamp="2026-11-02T06:20:00Z"),
            session_stop(session_id="SES-1", charger_id="CHG-335", meter_wh=1_013_967, timestamp="2026-11-02T06:40:00Z"),
        ],
    )

    assert energy(client).json() == {
        "session_id": "SES-1",
        "charger_id": "CHG-335",
        "energy_wh": 13967,
        "status": "completed",
    }


def test_in_progress_energy_uses_the_latest_meter_value(client):
    post_all(
        client,
        [
            session_start(session_id="SES-1", meter_wh=500, timestamp="2026-11-02T06:00:00Z"),
            meter_value(session_id="SES-1", meter_wh=800, timestamp="2026-11-02T06:10:00Z"),
            meter_value(session_id="SES-1", meter_wh=1300, timestamp="2026-11-02T06:30:00Z"),
        ],
    )

    assert energy(client).json()["status"] == "in_progress"
    assert energy(client).json()["energy_wh"] == 800


def test_in_progress_without_any_meter_value_is_zero(client):
    post_all(client, [session_start(session_id="SES-1", meter_wh=700)])

    body = energy(client).json()
    assert body["status"] == "in_progress"
    assert body["energy_wh"] == 0


def test_meter_values_arriving_out_of_order_use_timestamp_not_arrival(client):
    post_all(
        client,
        [
            session_start(session_id="SES-1", meter_wh=100, timestamp="2026-11-02T06:00:00Z"),
            meter_value(session_id="SES-1", meter_wh=400, timestamp="2026-11-02T06:20:00Z"),  # later instant
            meter_value(session_id="SES-1", meter_wh=250, timestamp="2026-11-02T06:10:00Z"),  # arrives last
        ],
    )

    # The latest reading by *timestamp* is 400 Wh, so 400 - 100 = 300.
    assert energy(client).json()["energy_wh"] == 300


def test_stop_arriving_before_start_still_completes_the_session(client):
    post_all(
        client,
        [
            session_stop(session_id="SES-1", meter_wh=2000, timestamp="2026-11-02T07:00:00Z"),
            session_start(session_id="SES-1", meter_wh=1200, timestamp="2026-11-02T06:00:00Z"),
        ],
    )

    body = energy(client).json()
    assert body["status"] == "completed"
    assert body["energy_wh"] == 800


def test_completed_session_uses_the_stop_reading_not_a_later_meter_value(client):
    post_all(
        client,
        [
            session_start(session_id="SES-1", meter_wh=1000, timestamp="2026-11-02T06:00:00Z"),
            session_stop(session_id="SES-1", meter_wh=1500, timestamp="2026-11-02T07:00:00Z"),
            # A straggler that arrives after the stop is not part of the bill.
            meter_value(session_id="SES-1", meter_wh=1900, timestamp="2026-11-02T06:59:00Z"),
        ],
    )

    assert energy(client).json()["energy_wh"] == 500


def test_meter_value_before_its_start_is_still_measured_once_the_start_arrives(client):
    meter = meter_value(session_id="SES-1", meter_wh=1400, timestamp="2026-11-02T06:10:00Z")
    client.post("/events", json=meter)
    assert energy(client).status_code == 409

    client.post("/events", json=session_start(session_id="SES-1", meter_wh=1000, timestamp="2026-11-02T06:00:00Z"))
    body = energy(client).json()
    assert body["status"] == "in_progress"
    assert body["energy_wh"] == 400


def test_session_with_no_start_returns_409_missing_start(client):
    post_all(client, [meter_value(session_id="SES-1", meter_wh=1400)])

    response = energy(client)
    assert response.status_code == 409
    assert response.json() == {"error": "missing_start"}


def test_stop_with_no_start_returns_409(client):
    post_all(client, [session_stop(session_id="SES-1", meter_wh=1400)])

    assert energy(client).status_code == 409


def test_missing_start_arriving_later_flips_the_answer(client):
    """Every answer reflects everything ingested so far."""
    post_all(client, [meter_value(session_id="SES-1", meter_wh=1400)])
    assert energy(client).status_code == 409

    post_all(client, [session_start(session_id="SES-1", meter_wh=1000)])
    assert energy(client).status_code == 200


def test_unknown_session_returns_404(client):
    response = energy(client, "SES-DOES-NOT-EXIST")

    assert response.status_code == 404


def test_energy_reported_in_utc_and_kept_per_session(client):
    """Two sessions, interleaved and out of order, do not bleed into each other."""
    post_all(
        client,
        [
            session_start(session_id="SES-A", charger_id="CHG-1", meter_wh=0, timestamp="2026-11-02T06:00:00Z"),
            session_start(session_id="SES-B", charger_id="CHG-2", meter_wh=5000, timestamp="2026-11-02T06:01:00Z"),
            session_stop(session_id="SES-B", charger_id="CHG-2", meter_wh=5600, timestamp="2026-11-02T06:30:00Z"),
            meter_value(session_id="SES-A", charger_id="CHG-1", meter_wh=120, timestamp="2026-11-02T06:20:00Z"),
        ],
    )

    assert energy(client, "SES-A").json() == {
        "session_id": "SES-A",
        "charger_id": "CHG-1",
        "energy_wh": 120,
        "status": "in_progress",
    }
    assert energy(client, "SES-B").json() == {
        "session_id": "SES-B",
        "charger_id": "CHG-2",
        "energy_wh": 600,
        "status": "completed",
    }
