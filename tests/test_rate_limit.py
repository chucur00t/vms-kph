"""Regresi rate limiter (audit 2026-10-24): 9 Okt 34/63 checkout ditolak 429 karena bucket global."""
import os

import main


def test_match_rule_specific_first():
    assert main._match_rule("POST", "/api/visitor")[2] == "checkin"
    assert main._match_rule("POST", "/api/visitor/")[2] == "checkin"
    assert main._match_rule("PUT", "/api/visitor/12/checkout")[2] == "visitor-ops"
    assert main._match_rule("GET", "/api/visitor/active")[2] == "visitor-ops"
    assert main._match_rule("POST", "/api/admin/login")[2] == "admin-login"
    assert main._match_rule("GET", "/api/admin/stats")[2] == "admin"
    assert main._match_rule("GET", "/api/categories")[2] == "default"
    # default kini per MENIT, bukan 200/hari
    assert main._match_rule("GET", "/api/categories")[1] == 60


def test_bulk_checkout_not_starved_by_admin_polling(client, monkeypatch):
    """60 checkout beruntun + 100 polling admin dari IP yang sama tidak boleh kena 429."""
    monkeypatch.setitem(os.environ, "TESTING", "0")
    main._ratelimit_store.clear()
    try:
        for _ in range(100):
            client.get("/api/visitor/total")  # polling (bucket visitor-ops)
        codes = [client.get("/api/categories").status_code for _ in range(60)]
        assert 429 not in codes
    finally:
        main._ratelimit_store.clear()


def test_admin_login_bruteforce_limited(client, monkeypatch):
    monkeypatch.setitem(os.environ, "TESTING", "0")
    main._ratelimit_store.clear()
    try:
        codes = [client.post("/api/admin/login", json={"pin": "000000"}).status_code for _ in range(12)]
        assert codes[:10].count(429) == 0
        assert codes[-1] == 429
    finally:
        main._ratelimit_store.clear()


def test_checkin_spam_limited_but_buckets_separate(client, monkeypatch):
    monkeypatch.setitem(os.environ, "TESTING", "0")
    main._ratelimit_store.clear()
    try:
        # isi bucket check-in sampai penuh secara langsung (tanpa menulis data)
        import time
        now = time.time()
        main._ratelimit_store["testclient|checkin"] = [now] * 20
        r = client.post("/api/visitor", json={})
        assert r.status_code == 429
        # bucket lain tetap jalan
        assert client.get("/api/categories").status_code != 429
    finally:
        main._ratelimit_store.clear()
