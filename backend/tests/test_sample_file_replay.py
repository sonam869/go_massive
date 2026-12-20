"""Section 08: replay the four hours of sample events and check every number.

The module fixture replays the whole file twice - once to check the brief's
numbers, once more to prove that a retry never moves an answer - and stashes the
answers both times. Skipped when charger_events.json is not present, because the
brief asks us not to ship or publish it.
"""

import asyncio
import json

import pytest

from asgi import asgi_request
from conftest import SAMPLE_FILE

OFFLINE_AT = "2026-11-02T08:27:14Z"


def _snapshot(app):
    async def collect():
        offline = await asgi_request(app, "GET", "/chargers/offline", query=f"at={OFFLINE_AT}")
        chargers = await asgi_request(app, "GET", "/chargers", query=f"at={OFFLINE_AT}")
        sessions = await asgi_request(app, "GET", "/sessions")
        completed = await asgi_request(app, "GET", "/sessions/SES-190FA3/energy")
        in_progress = await asgi_request(app, "GET", "/sessions/SES-BF402D/energy")
        missing_start = await asgi_request(app, "GET", "/sessions/SES-073E9D/energy")
        return {
            "offline": offline,
            "chargers": chargers,
            "sessions": sessions,
            "completed": completed,
            "in_progress": in_progress,
            "missing_start": missing_start,
        }

    return asyncio.run(collect())


def _replay(app, events):
    async def post_all():
        codes = []
        for event in events:
            status, _ = await asgi_request(app, "POST", "/events", payload=event)
            codes.append(status)
        return codes

    return asyncio.run(post_all())


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    """POST the whole file twice against a fresh database."""
    if not SAMPLE_FILE.exists():
        pytest.skip("charger_events.json not present")

    from main import create_app

    app = create_app(str(tmp_path_factory.mktemp("sample") / "events.db"))
    events = json.loads(SAMPLE_FILE.read_text())

    first_codes = _replay(app, events)
    first_answers = _snapshot(app)
    second_codes = _replay(app, events)
    second_answers = _snapshot(app)

    return {
        "events": events,
        "first_codes": first_codes,
        "first_answers": first_answers,
        "second_codes": second_codes,
        "second_answers": second_answers,
    }


def test_sample_file_accepts_9091_and_rejects_3(replay):
    assert len(replay["events"]) == 9094
    assert sum(1 for code in replay["first_codes"] if 200 <= code < 300) == 9091
    assert sum(1 for code in replay["first_codes"] if code == 400) == 3


def test_sample_file_offline_at_0827_14_is_only_chg_591(replay):
    status, body = replay["first_answers"]["offline"]

    assert status == 200
    assert body == {"at": OFFLINE_AT, "offline": ["CHG-591"]}


def test_sample_file_completed_session_energy_is_13967(replay):
    status, body = replay["first_answers"]["completed"]

    assert status == 200
    assert body == {
        "session_id": "SES-190FA3",
        "charger_id": "CHG-335",
        "energy_wh": 13967,
        "status": "completed",
    }


def test_sample_file_in_progress_session_energy_is_6638(replay):
    status, body = replay["first_answers"]["in_progress"]

    assert status == 200
    assert body["energy_wh"] == 6638
    assert body["status"] == "in_progress"


def test_sample_file_session_with_no_start_is_409_missing_start(replay):
    status, body = replay["first_answers"]["missing_start"]

    assert status == 409
    assert body == {"error": "missing_start"}


def test_sample_file_chargers_lists_30_with_only_chg_591_offline(replay):
    status, body = replay["first_answers"]["chargers"]

    assert status == 200
    chargers = body["chargers"]
    assert len(chargers) == 30
    assert [c["charger_id"] for c in chargers] == sorted(c["charger_id"] for c in chargers)
    assert [c["charger_id"] for c in chargers if c["status"] == "offline"] == ["CHG-591"]


def test_sample_file_sessions_lists_92(replay):
    status, body = replay["first_answers"]["sessions"]

    assert status == 200
    sessions = body["sessions"]
    assert len(sessions) == 92
    assert len({s["session_id"] for s in sessions}) == 92
    assert all(s["session_id"] == sid for s, sid in zip(sessions, sorted(s["session_id"] for s in sessions)))


def test_replaying_the_whole_file_changes_no_answer(replay):
    """A retry must never be an error and must never move an answer."""
    assert sum(1 for code in replay["second_codes"] if 200 <= code < 300) == 9091
    # The same three malformed events are rejected again, and rejecting them
    # a second time disturbs nothing.
    assert sum(1 for code in replay["second_codes"] if code == 400) == 3

    assert replay["second_answers"] == replay["first_answers"]
