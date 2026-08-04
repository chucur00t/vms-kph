"""
Shared fixtures for VMS API tests.
Uses temp-file SQLite (not :memory:) so all connections share the same database.
"""
import os
import sys
import tempfile
import pytest
from unittest.mock import patch

# Ensure backend/ is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

# ── Use temp FILE for SQLite ──────────────────────────────────
# :memory: creates a NEW in-memory DB per sqlite3.connect() call —
# get_db() → new connection → empty DB → all inserts invisible to handlers.
# Using a temp file ensures every get_db() call connects to the same DB.
_TEST_DB = os.path.join(tempfile.gettempdir(), "test_vms_pytest.db")

# Remove any leftover from a previous crashed test run
if os.path.exists(_TEST_DB):
    try:
        os.remove(_TEST_DB)
    except OSError:
        pass

# ── Set env vars BEFORE importing main ─────────────────────────
# main.py lines 33-39 loads the real .env file and clobbers any env vars we set.
# We set them here anyway so that if .env is missing or has no override, tests work.
# After import we'll force-correct main.ADMIN_TOKEN.
os.environ["VMS_BASE_URL"] = "https://test.example.com"
os.environ["WAHA_URL"] = "http://localhost:3000"
os.environ["WAHA_API_KEY"] = "test-waha-key"
os.environ["TELEGRAM_BOT_TOKEN"] = "test-tg-token"
os.environ["TELEGRAM_CHAT_ID"] = "test-chat-id"
os.environ["VMS_ADMIN_PIN"] = "test123"
os.environ["TESTING"] = "1"  # disable rate limiter during tests

# Swap DB path before any imports that might use it
import database
database.DB_PATH = _TEST_DB

# Now import main — .env loading will overwrite env vars, but we'll fix below
from main import app
import main as _main_module

# Force-correct ADMIN_TOKEN (overwritten by .env loading in main.py line 112)
_main_module.ADMIN_TOKEN = "test123"


@pytest.fixture(autouse=True)
def mock_notifications():
    """Silence Telegram & WAHA calls during tests."""
    with (
        patch("main._telegram_notify", lambda *a, **kw: None),
        patch("main._wa_notify_checkin", lambda *a, **kw: None),
        patch("main._wa_notify_checkout", lambda *a, **kw: None),
        patch("main._wa_send", lambda *a, **kw: False),
    ):
        yield


@pytest.fixture
def test_db():
    """Create schema in temp-file DB, seed default categories."""
    database.init_db()  # creates tables + seeds categories
    yield
    # Cleanup: drop tables, remove file
    conn = database.get_db()
    try:
        conn.execute("DROP TABLE IF EXISTS visitors")
        conn.execute("DROP TABLE IF EXISTS categories")
        conn.commit()
    except Exception:
        pass
    finally:
        conn.close()
    # Remove the temp file
    if os.path.exists(_TEST_DB):
        try:
            os.remove(_TEST_DB)
        except OSError:
            pass


@pytest.fixture
def client(test_db):
    """Return FastAPI TestClient with temp-file DB.
    Context manager agar lifespan startup (init_db) ikut berjalan — setia ke produksi.
    init_db idempotent; categories seed check COUNT(*) > 0 sebelum insert."""
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c


@pytest.fixture
def admin_headers(client):
    """Valid session token for admin endpoints (login dengan PIN → token)."""
    resp = client.post("/api/admin/login", json={"pin": "test123"})
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    return {"x-token": token}


@pytest.fixture
def seed_visitor(client):
    """Insert a test visitor via the public endpoint, return the response."""
    resp = client.post("/api/visitor", json={
        "nama": "Test User",
        "institusi": "Test Institution",
        "tujuan": "Meeting",
        "kategori": "Koordinasi",
        "no_hp": "081234567890",
    })
    return resp
