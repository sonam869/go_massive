"""Static server for the operations console.

    FRONTEND_PORT=3000 API_URL=http://localhost:8000 python server.py

It serves the three HTML pages from this folder and generates ``/config.js`` at
request time, so the API location comes from the environment rather than being
baked into the files. Nothing is written to disk and the app is read-only.
"""

import json
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
PORT = int(os.environ.get("FRONTEND_PORT", "3000"))
HOST = os.environ.get("FRONTEND_HOST", "127.0.0.1")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def do_GET(self):
        if self.path.split("?")[0] == "/config.js":
            body = f"window.API_URL = {json.dumps(API_URL)};\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}")


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Operations console on http://{HOST}:{PORT} (API_URL={API_URL})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
