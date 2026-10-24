"""Uji login admin VMS via SSO Zitadel (2026-10-24)."""
H = "X-Auth-Request-Email"


def test_sso_disabled_404(client, monkeypatch):
    monkeypatch.delenv("VMS_SSO_ENABLED", raising=False)
    assert client.get("/api/admin/sso", headers={H: "a@b.id"}).status_code == 404


def test_sso_no_header_401(client, monkeypatch):
    monkeypatch.setenv("VMS_SSO_ENABLED", "1")
    assert client.get("/api/admin/sso").status_code == 401


def test_sso_not_allowed_403(client, monkeypatch):
    monkeypatch.setenv("VMS_SSO_ENABLED", "1")
    monkeypatch.setenv("VMS_SSO_ADMIN_EMAILS", "admin@kph.id")
    assert client.get("/api/admin/sso", headers={H: "orang@lain.id"}).status_code == 403


def test_sso_allowed_token_works(client, monkeypatch):
    monkeypatch.setenv("VMS_SSO_ENABLED", "1")
    monkeypatch.setenv("VMS_SSO_ADMIN_EMAILS", "admin@kph.id, kedua@kph.id")
    r = client.get("/api/admin/sso", headers={H: "Admin@KPH.id"})
    assert r.status_code == 200 and r.json()["email"] == "admin@kph.id"
    tok = r.json()["token"]
    assert client.get("/api/admin/stats?range=daily", headers={"X-Token": tok}).status_code == 200
