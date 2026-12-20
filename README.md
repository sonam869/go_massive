# Charger heartbeat and session service

A small service that ingests charger events and answers two questions correctly whatever
order those events arrive in: **which chargers have gone silent**, and **how much energy a
session delivered**. It ships with a short-lived SQLite store, a pytest suite that names the
rule each test covers, and an optional read-only operations console.

* API: Python 3.11 + FastAPI, SQLite (stdlib `sqlite3`)
* Frontend: three plain HTML pages and one shared `app.js`, served by a 60-line Python
  static server. No Node, no npm, no build step.

Everything in section 08 of the brief is checked by `backend/tests/test_sample_file_replay.py`
and can be reproduced by hand with `tools/replay_events.py` (see below).

---

## Prerequisites

* Python 3.11 or newer (built and tested on CPython 3.11.9) with `pip`
* Nothing else. No database server, no Node, no Docker.

## Install

Each block runs from the project folder.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

## Storage

SQLite, one file, created on start. The schema is created automatically on first run, so
there is nothing to install or migrate. Default file: `backend/data.db` (next to `main.py`).

* Reset to empty: `rm -f data.db` (Windows: `del data.db`) — also remove `data.db-wal` and
  `data.db-shm` if they exist, or just delete all three.
* Different file: `DB_PATH=/tmp/events.db python main.py`

## Run the API — http://localhost:8000

```bash
cd backend
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python main.py
# another port:            PORT=9000 python main.py
# PowerShell:              $env:PORT=9000; python main.py
# quieter access log:      LOG_LEVEL=warning python main.py
```

Interactive OpenAPI docs are at http://localhost:8000/docs.

## Run the frontend — http://localhost:3000

```bash
cd frontend
python server.py
# another port / API:      API_URL=http://localhost:9000 FRONTEND_PORT=3100 python server.py
# PowerShell:              $env:API_URL="http://localhost:8000"; $env:FRONTEND_PORT="3000"; python server.py
```

It reads every number from the API over HTTP and writes nothing. `server.py` serves the three
pages and generates `/config.js` from `API_URL` at request time, so a fresh unzip can point the
console at any API without editing files. CORS is enabled on the API.

## Run the tests

```bash
cd backend
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pytest
```

58 tests, about 10 seconds. They skip cleanly when `charger_events.json` is not next to the
project, because the brief asks us not to ship it — so a fresh unzip reports `50 passed, 8
skipped`, and `58 passed` once you put `charger_events.json` at the top of the project (or in
`backend/`) — the replay test looks in both places.

## Reproduce the section 08 checks by hand

With the API running from a empty database:

```bash
cd backend
python ../tools/replay_events.py ../charger_events.json
```

Then, or with `curl`:

```bash
curl "http://localhost:8000/chargers/offline?at=2026-11-02T08:27:14Z"
curl "http://localhost:8000/sessions/SES-190FA3/energy"
curl "http://localhost:8000/sessions/SES-BF402D/energy"
curl "http://localhost:8000/chargers?at=2026-11-02T08:27:14Z"
curl "http://localhost:8000/sessions"
```

| Check | Expected | Result |
|---|---|---|
| POST every event in the file | 9,091 accepted, 3 rejected | 9,091 / 3 |
| `GET /chargers/offline?at=2026-11-02T08:27:14Z` | `["CHG-591"]` | `["CHG-591"]` |
| `GET /sessions/SES-190FA3/energy` | 13967, completed | 13967, completed |
| `GET /sessions/SES-BF402D/energy` | 6638, in_progress | 6638, in_progress |
| `GET /chargers?at=2026-11-02T08:27:14Z` | 30 chargers, only CHG-591 offline | 30 chargers, 1 offline (CHG-591) |
| `GET /sessions` | 92 sessions | 92 (65 completed, 25 in progress, 2 missing start) |
| POST the whole file a second time | every answer unchanged | unchanged, 9,086 accepted as retries |

The three rejected events in that file are one heartbeat with no `event_id`, one `meter_value`
with no `meter_wh`, and one heartbeat with no `charger_id`.

---

## How it works

**Ingest (`POST /events`).** One row per accepted event. `event_id` is the table's primary key,
so a retry is `INSERT OR IGNORE`: it returns 2xx and changes nothing. Because nothing derived is
stored, a duplicate cannot move an answer even if it arrives between two queries.

**No derived state at all.** Nothing about "offline" or "energy delivered" is written down at
ingest time. Every answer is computed from the events on disk when it is asked for. That is why
out-of-order arrival needs no special handling: a `session_stop` that arrives before its
`session_start` is simply a row that already exists when the start finally lands, and the next
query sees both. The cost is a scan per query (a few thousand rows here) — the right trade at
this size, and stated as such rather than hidden.

**Instants, not strings.** Timestamps are parsed once on the way in (`timeutil.parse_instant`)
and stored twice: `ts` as canonical ISO-8601 UTC for output, and `ts_epoch` as a float for
comparison. All comparisons are float comparisons, so `08:26:54Z`, `08:26:54.000Z` and
`13:56:54+05:30` are the same instant by construction.

**Offline rule.** For the instant `at`: a charger qualifies if it has at least one valid event
of the four types at or before `at`; it is offline if it has no heartbeat at or before `at`, or
if its latest such heartbeat is **more than** 300 s older. `at - heartbeat <= 300` is online, so
exactly 300 s is still online. One SQL query groups by charger and takes
`MAX(ts_epoch) FILTER (type = heartbeat AND ts_epoch <= at)`; the `<= at` inside the aggregate is
what makes heartbeats after `at` invisible instead of a post-filter mistake.

**Energy.** The earliest `session_start` (by instant) is the start reading; the earliest
`session_stop` is the stop reading. Stop arrived → `completed`, energy = stop reading − start
reading. No stop → `in_progress`, energy = latest `meter_value` by instant − start reading, or 0
if no meter value has arrived. No start at all → 409 `{"error": "missing_start"}`, and no events
for the session → 404. The session's charger comes from its start event.

## Decisions and trade-offs

| Decision | Why | What I gave up |
|---|---|---|
| SQLite file instead of in-memory dicts | Correct data survives a restart, and `INSERT OR IGNORE` on a primary key makes dedupe a property of the store rather than of my code | One fsync-ish cost per event; a file to reset |
| Compute answers per query | Removes a whole class of bugs: no cache to invalidate when a late `session_start` arrives | O(events) scan per request; fine at 9k rows, not at 9M |
| `event_id` as primary key | A retry cannot create a second row even if two requests race | A "retry" with a different payload is silently ignored — documented as an assumption |
| Session-type validation requires `meter_wh` | The field table marks it required for session events; billing without a reading is meaningless | A session event without a reading is rejected rather than stored partially |
| JSON array accepted as a bonus | Cheap once per-event validation is one function; handy for backfills | A batch is all-or-nothing: one malformed item rejects the whole batch and stores nothing (the brief says nothing must be stored from a malformed event) |
| `WAL` + `synchronous=NORMAL` | Durable across a service crash, which is what "a retry will keep retrying" needs, without an fsync per event | An OS-level crash can lose the last transactions |
| Plain HTML/CSS/JS, no framework | The grader unzips and runs one command; a React build adds npm, a dev-server port and a failure mode for zero scoring benefit | No component reuse; three HTML files share the markup of the top bar |
| Fonts from the OS (Segoe UI / Consolas) | The console must look right offline, in a fresh unzip, with no network | Slightly different faces on macOS/Linux |
| `/config.js` generated by `server.py` | `API_URL` comes from the environment without editing files or rebuilding | One extra tiny endpoint |
| One uvicorn worker | Single-writer SQLite; correctness over throughput | Ingest throughput is ~1.7 ms/event, so a 9k replay takes ~15 s |

## Assumptions where the brief was unclear

1. **A timestamp with no UTC offset** (`2026-11-02T08:27:14`) is read as UTC rather than rejected.
   The brief says timestamps carry an offset; being lenient here cannot lose an event.
2. **Unknown event types** (`status_notification`, `firmware_boot`, …) are accepted with 2xx even
   if they lack `event_id`, `charger_id` or `timestamp`, because section 03 says they have "no
   required fields here". They are never stored, so they cannot onboard a charger or affect an
   answer. A body with no `type` at all is 400: I cannot classify it, so I cannot know what it
   requires.
3. **`meter_wh` is required for all three session types**, including `session_start`, since the
   start reading is what the bill is measured from.
4. **Several `session_start` (or `session_stop`) events for one session** with different
   `event_id`s: the earliest by instant wins. The sample file has no such conflict; retries
   carry the same `event_id` and are dropped at insert.
5. **Ties on the same instant** are broken by `event_id` so that two identical requests always
   produce identical output.
6. **`GET /chargers` with nothing ingested** answers `{"at": null, "chargers": []}` rather than
   400, so the console can render an empty state instead of an error.
7. **Error bodies** are not specified beyond status codes: `400 {"error": "malformed_event",
   "detail": ...}` (+ `"index"` for a batch), `409 {"error": "missing_start"}`, `404 {"error":
   "unknown_session"}`, `400 {"error": "invalid_at"}`.
8. **`first_seen`** is the charger's earliest valid event of the four types; for a charger that is
   listed at `at` this is the same whether or not it is limited by `at`.

## AI notes

**What the AI wrote.** I used an AI assistant to draft essentially all of the code and prose,
working from the brief section by section, and I directed it: the decisions table above, the
assumptions, and the "no derived state" design are the ones I argued for and can defend. Every
line passed through me: I ran each check, read the generated modules end to end, and rewrote the
parts where the AI's default was wrong for this brief.

**What I changed after reviewing its output.** Each of these was caught by a check, not by luck:

* The first mobile render put the silent-charger ids in a crushed one-word-per-line column at
  390 px, because the annunciator keeps two columns at every width. Fixed with a single-column
  rule in the narrow breakpoint, then re-rendered to confirm.
* The energy readouts wrapped as `372 411` / `Wh`, orphaning the unit and making the cards
  uneven. The big number is now kWh with the exact Wh count in the note underneath.
* Its replay test drove 9,094 POSTs through Starlette's `TestClient`, which builds a blocking
  portal per request: 165 s (measured with `--durations`). I kept `TestClient` for the contract
  tests and drove the replay through the ASGI interface directly — the suite went to ~10 s.
* It validated with one `if` chain per event type; I collapsed that into a `KNOWN_TYPES` set plus
  the base-field / session-field split, so section 03's table is a data structure instead of six
  branches to keep in sync.
* Its Refresh button re-rendered with whatever instant was already in the URL state instead of the
  one typed into the box, and on the Sessions page — which has no instant box — the button was
  never wired up at all. Caught by driving the console with Playwright at a fixed `at` and
  comparing with the API's own answer: the dashboard said 4 chargers silent where the API said
  `["CHG-591"]`. Both fixed by routing every trigger through one `apply()` that saves the input
  first; re-checked at the same instant and the two agree.

**One bug the AI put into my code, and how I caught it.** While changing the dashboard's energy
readouts I let the assistant patch the files with a scripted find-and-replace instead of editing
them. The script targeted the CSS selector `.annunciator__value {` and matched it *inside*
`.annunciator--clear .annunciator__value {` (the rule that turns the panel green when every
charger is online). The new rule was injected into the middle of that selector, so the "all
clear" state silently stopped being green. Nothing failed: no test renders CSS and the page still
showed the right numbers. I caught it by grepping the stylesheet for the rule I had just added
(`grep -n "annunciator__asof" style.css`) and finding a selector with half a rename in it, fixed
it by hand, and re-rendered the page to confirm both the amber and the green state paint. The
same scripted edit silently did nothing to `index.html` because of a line-ending mismatch on
Windows — which is why I stopped patching source with scripts after this.

Two smaller things in the same spirit: the first version of the re-replay test asserted that a
second POST of the whole file returns 2xx for *every* event, which cannot be true — the three
malformed events are correctly rejected again; and an earlier version of the suite asserted an
AI-written batch test's `index` field without checking which item was malformed. Both were wrong
assertions rather than wrong service code, and both are worth noting because a test that asserts
the wrong thing is worse than no test.

## What I chose not to do

* No auth, rate limiting or API keys: the brief is a private service on localhost.
* No pagination on `/sessions` or `/chargers`: 92 and 30 rows here, and the console needs all of
  them to total energy.
* No live updates (polling/SSE): "a refresh to see new data is enough" per section 06.
* No materialised state or caching: see the trade-off table.
* No Docker/CI: one machine, one command each, as the README promises.

## Project layout

```
.
├── README.md
├── .gitignore
├── backend/
│   ├── main.py            HTTP layer: 5 endpoints, CORS, JSON errors, uvicorn entry
│   ├── events.py          which events are stored / rejected / accepted-and-ignored
│   ├── store.py           SQLite schema, dedupe, offline and energy queries
│   ├── timeutil.py        ISO-8601 parsing and canonical UTC output
│   ├── requirements.txt
│   ├── conftest.py        per-test empty database
│   └── tests/
│       ├── helpers.py                   event builders
│       ├── asgi.py                      tiny ASGI driver used by the replay test
│       ├── test_ingest_rules.py         section 03/04: required fields, ignored types, duplicates, batches
│       ├── test_offline_chargers.py     section 05.2: the 300 s boundary, `at`, offsets, sorting
│       ├── test_session_energy.py       section 05.3: completed, in progress, missing start, order
│       ├── test_read_endpoints.py       section 06.4-5: /chargers, /sessions
│       └── test_sample_file_replay.py   section 08: the whole file, twice
├── frontend/
│   ├── server.py          static server + generated /config.js
│   ├── index.html         dashboard: silent chargers, counts, energy totals
│   ├── chargers.html      every charger with status, last heartbeat, first seen
│   ├── sessions.html      every session with status and energy
│   ├── app.js             fetch, formatting, the three page renderers
│   └── style.css          one token block, then components
└── tools/
    └── replay_events.py   POST a file into a running API and print the answers
```
