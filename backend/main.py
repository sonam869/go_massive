"""Charger heartbeat and session service - HTTP layer.

Run it with:  python main.py          (port 8000, or $PORT)
Database:     data.db next to this file, or $DB_PATH        (delete it to reset)

Endpoints
    POST /events                        ingest one event (also accepts an array)
    GET  /chargers/offline?at=...       chargers silent at that instant
    GET  /sessions/{session_id}/energy  energy a session delivered
    GET  /chargers?at=...               every charger + status (frontend)
    GET  /sessions                      every session + status/energy (frontend)
"""

import json
import os

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from events import MalformedEvent, validate
from store import Store
from timeutil import epoch_to_iso, parse_instant, to_epoch


def _bad_request(detail: str, **extra) -> JSONResponse:
    body = {"error": "malformed_event", "detail": detail}
    body.update(extra)
    return JSONResponse(body, status_code=400)


def _parse_at(raw: str | None):
    """The ``at`` query parameter, as an aware UTC datetime, or None if unusable."""
    return parse_instant(raw)


def create_app(db_path: str = "data.db") -> FastAPI:
    app = FastAPI(title="Charger heartbeat and session service", version="1.0.0")
    # The frontend is a separate app on another port, so the API allows CORS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    store = Store(db_path)
    app.state.store = store

    @app.get("/")
    def index():
        return {"service": "charger-events", "endpoints": [
            "POST /events",
            "GET /chargers/offline?at=...",
            "GET /sessions/{session_id}/energy",
            "GET /chargers?at=...",
            "GET /sessions",
        ]}

    # ---------------------------------------------------------- 1. ingest

    @app.post("/events")
    async def post_event(request: Request):
        raw_body = await request.body()
        try:
            payload = json.loads(raw_body)
        except (ValueError, UnicodeDecodeError):
            return _bad_request("body must be JSON")

        is_batch = isinstance(payload, list)
        items = payload if is_batch else [payload]

        accepted = []
        ignored = 0
        for position, item in enumerate(items):
            try:
                event = validate(item)
            except MalformedEvent as error:
                # Nothing from a malformed event is stored - including when it
                # arrives inside an array, so a batch is all-or-nothing.
                return _bad_request(str(error), index=position if is_batch else None)
            if event is None:  # some other event type: accepted and ignored
                ignored += 1
            else:
                accepted.append(event)

        stored, duplicates = store.ingest(accepted)

        if is_batch:
            return JSONResponse(
                {
                    "accepted": stored,
                    "duplicates": duplicates,
                    "ignored": ignored,
                    "total": len(items),
                },
                status_code=201,
            )
        if duplicates:
            # A retry: 2xx, and the answer must not move.
            return JSONResponse({"status": "duplicate", "event_id": accepted[0].event_id}, status_code=200)
        if not accepted:
            return JSONResponse({"status": "ignored", "type": items[0].get("type")}, status_code=202)
        return JSONResponse({"status": "accepted", "event_id": accepted[0].event_id}, status_code=201)

    # ----------------------------------------------- 2. chargers offline

    @app.get("/chargers/offline")
    def get_offline_chargers(request: Request):
        raw_at = request.query_params.get("at")
        if raw_at is None:
            return JSONResponse({"error": "invalid_at", "detail": "at is required"}, status_code=400)
        instant = _parse_at(raw_at)
        if instant is None:
            return JSONResponse({"error": "invalid_at", "detail": "at is not a valid timestamp"}, status_code=400)
        at_epoch = to_epoch(instant)
        return {
            "at": epoch_to_iso(at_epoch),
            "offline": store.offline_chargers_at(at_epoch),
        }

    # ------------------------------------------------ 3. session energy

    @app.get("/sessions/{session_id}/energy")
    def get_session_energy(session_id: str):
        answer = store.session_energy(session_id)
        if answer is None:
            return JSONResponse({"error": "unknown_session"}, status_code=404)
        if answer["status"] == "missing_start":
            return JSONResponse({"error": "missing_start"}, status_code=409)
        return answer

    # ------------------------------------------- 4. all chargers (frontend)

    @app.get("/chargers")
    def get_chargers(request: Request):
        raw_at = request.query_params.get("at")
        if raw_at is None or raw_at == "":
            # Default: the latest event timestamp ingested.
            latest = store.latest_event_epoch()
            if latest is None:
                return {"at": None, "chargers": []}
            at_epoch = latest
        else:
            instant = _parse_at(raw_at)
            if instant is None:
                return JSONResponse({"error": "invalid_at", "detail": "at is not a valid timestamp"}, status_code=400)
            at_epoch = to_epoch(instant)
        return {"at": epoch_to_iso(at_epoch), "chargers": store.chargers_at(at_epoch)}

    # -------------------------------------------- 5. all sessions (frontend)

    @app.get("/sessions")
    def get_sessions():
        return {"sessions": store.sessions()}

    return app


app = create_app(os.environ.get("DB_PATH", "data.db"))


if __name__ == "__main__":
    uvicorn.run(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        log_level=os.environ.get("LOG_LEVEL", "info"),
    )
