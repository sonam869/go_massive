"""A tiny ASGI driver, used only by the sample-file replay test.

``TestClient`` builds a blocking portal for every single request, which on a
typical developer laptop costs ~10 ms. Replaying 9,094 events twice through it
takes nearly three minutes; the same replay over the ASGI protocol directly
takes a few seconds. The replay only needs status codes and JSON bodies, and
the HTTP contract itself is covered by the TestClient tests, so this helper
talks to the real app object through the real ASGI interface, just without the
per-request plumbing.
"""

import asyncio
import json


async def asgi_request(app, method: str, path: str, payload=None, query: str = ""):
    """Call the ASGI app once. Returns (status_code, decoded_json_or_None)."""
    if payload is None:
        body = b""
    else:
        body = json.dumps(payload).encode()
    headers = [(b"host", b"testserver")]
    if payload is not None:
        headers += [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
        ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.1"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 51234),
        "server": ("testserver", 80),
    }

    response = {"status": None, "body": b""}
    finished = asyncio.Event()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            response["status"] = message["status"]
        elif message["type"] == "http.response.body":
            response["body"] += message.get("body", b"")
            if not message.get("more_body"):
                finished.set()

    await app(scope, receive, send)
    await finished.wait()
    decoded = json.loads(response["body"]) if response["body"] else None
    return response["status"], decoded
