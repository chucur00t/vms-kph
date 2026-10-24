"""Uji hardening ASVS L1 (2026-10-24): kunci global login, nama disamarkan, normalisasi TIME MySQL."""
import datetime as dt

import main as m
from database_mysql import _norm


def test_norm_mysql_types():
    assert _norm(dt.timedelta(hours=10, minutes=1)) == "10:01"
    assert _norm(dt.timedelta(0)) == "00:00"
    assert _norm(dt.date(2026, 10, 21)) == "2026-10-21"
    assert _norm(dt.datetime(2026, 10, 21, 9, 5, 7)) == "2026-10-21 09:05:07"
    assert _norm("x") == "x" and _norm(None) is None


def test_global_login_lockout(client, monkeypatch):
    m._login_failures.clear()
    monkeypatch.setattr(m, "LOGIN_FAIL_MAX", 3)
    for _ in range(3):
        assert client.post("/api/admin/login", json={"pin": "999999"}).status_code == 401
    # PIN benar pun ditolak selama terkunci
    assert client.post("/api/admin/login", json={"pin": m.ADMIN_TOKEN}).status_code == 429
    m._login_failures.clear()
    assert client.post("/api/admin/login", json={"pin": m.ADMIN_TOKEN}).status_code == 200


def test_active_visitor_name_masked(client):
    r = client.post("/api/visitor", json={"nama": "Suwarno Adi", "institusi": "Kodim 1205",
                                          "no_hp": "081234567890", "tujuan": "Koordinasi patroli",
                                          "kategori": "Koordinasi"})
    assert r.status_code in (200, 201), r.text
    data = client.get("/api/visitor/active").json()["data"]
    names = [d["nama"] for d in data]
    assert "Suw*** A***" in names
    assert all("Suwarno" not in n for n in names)
    assert all("no_hp" not in d for d in data)
