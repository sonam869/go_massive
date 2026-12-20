"""Replay a JSON file of charger events into a running API, one POST per event.

    python tools/replay_events.py charger_events.json
    python tools/replay_events.py charger_events.json http://localhost:9000

Useful for the section 08 self-check: it prints how many posts were accepted and
rejected, then the four answers to compare by eye. It is a development tool and
nothing in the service depends on it.
"""

import collections
import json
import sys

import httpx


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    path = argv[0]
    base_url = argv[1].rstrip("/") if len(argv) > 1 else "http://localhost:8000"

    events = json.loads(open(path, encoding="utf-8").read())
    codes: collections.Counter[int] = collections.Counter()

    with httpx.Client(base_url=base_url, timeout=30) as client:
        for event in events:
            codes[client.post("/events", json=event).status_code] += 1
        accepted = sum(count for code, count in codes.items() if 200 <= code < 300)

        print(f"posted {len(events)} events to {base_url}")
        print(f"  accepted (2xx): {accepted}")
        print(f"  rejected (400): {codes.get(400, 0)}")
        for code, count in sorted(codes.items()):
            print(f"    {code}: {count}")

        at = "2026-11-02T08:27:14Z"
        offline = client.get("/chargers/offline", params={"at": at}).json()
        print(f"\nGET /chargers/offline?at={at}")
        print(f"  {offline}")

        for session_id in ("SES-190FA3", "SES-BF402D"):
            response = client.get(f"/sessions/{session_id}/energy")
            print(f"GET /sessions/{session_id}/energy -> {response.status_code} {response.json()}")

        chargers = client.get("/chargers", params={"at": at}).json()
        statuses = collections.Counter(charger["status"] for charger in chargers["chargers"])
        print(f"GET /chargers?at={at} -> {len(chargers['chargers'])} chargers {dict(statuses)}")

        sessions = client.get("/sessions").json()["sessions"]
        statuses = collections.Counter(session["status"] for session in sessions)
        print(f"GET /sessions -> {len(sessions)} sessions {dict(statuses)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
