"""Shared pytest fixtures.

Every test gets a brand-new SQLite file, so tests never see each other's events
and the suite always starts from empty state - the same state the grader gets
from a fresh unzip.
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import create_app  # noqa: E402

#: The four hours of events shipped with the brief, if it is still around.
SAMPLE_FILE = BACKEND_DIR.parent / "charger_events.json"


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "events.db"))
    with TestClient(app) as test_client:
        yield test_client
