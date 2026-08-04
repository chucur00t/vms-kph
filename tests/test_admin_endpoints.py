"""
Tests untuk endpoint admin.
Menggunakan fixtures dari conftest.py (TestClient + test_db).
Dijalankan dengan: pytest tests/test_admin_endpoints.py -v
"""

import pytest
import io
import csv


# ═══════════════════════════════════════════════
# Auth — unauthorized access
# ═══════════════════════════════════════════════
@pytest.mark.parametrize("method,url,body", [
    ("GET", "/api/admin/stats", None),
    ("GET", "/api/admin/chart", None),
    ("GET", "/api/admin/visitors", None),
    ("GET", "/api/admin/export", None),
    ("GET", "/api/admin/categories", None),
    ("POST", "/api/admin/categories", {"nama": "Test"}),
    ("DELETE", "/api/admin/visitors/1", None),
    ("PUT", "/api/admin/visitors/1", {"nama": "X"}),
    ("POST", "/api/admin/visitors/1/wa-send", {}),
])
def test_admin_unauthorized(client, method, url, body):
    if method == "GET":
        resp = client.get(url)
    elif method == "POST":
        resp = client.post(url, json=body)
    elif method == "PUT":
        resp = client.put(url, json=body)
    elif method == "DELETE":
        resp = client.delete(url)
    assert resp.status_code in [401, 403], f"Got {resp.status_code} for {method} {url}"


# ═══════════════════════════════════════════════
# Stats
# ═══════════════════════════════════════════════
def test_admin_stats_default(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "total" in data
    assert "all_time" in data
    assert "range" in data


def test_admin_stats_monthly(client, admin_headers):
    resp = client.get("/api/admin/stats?range=monthly", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["range"] == "monthly"


# ═══════════════════════════════════════════════
# Chart
# ═══════════════════════════════════════════════
def test_admin_chart(client, admin_headers):
    resp = client.get("/api/admin/chart", headers=admin_headers)
    assert resp.status_code in [200, 404, 422]


# ═══════════════════════════════════════════════
# Visitors List
# ═══════════════════════════════════════════════
def test_admin_visitors_list(client, admin_headers):
    resp = client.get("/api/admin/visitors", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "visitors" in data or "data" in data or isinstance(data, list)


# ═══════════════════════════════════════════════
# Update
# ═══════════════════════════════════════════════
def test_admin_update_nonexistent(client, admin_headers):
    resp = client.put(
        "/api/admin/visitors/99999",
        headers=admin_headers,
        json={"nama": "Update Test"},
    )
    assert resp.status_code in [404, 422, 400]


# ═══════════════════════════════════════════════
# Delete
# ═══════════════════════════════════════════════
def test_admin_delete_nonexistent(client, admin_headers):
    resp = client.delete("/api/admin/visitors/99999", headers=admin_headers)
    assert resp.status_code in [404, 400, 422]


# ═══════════════════════════════════════════════
# Categories
# ═══════════════════════════════════════════════
def test_admin_categories_list(client, admin_headers):
    resp = client.get("/api/admin/categories", headers=admin_headers)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert isinstance(data, list)


def test_admin_category_create(client, admin_headers):
    resp = client.post(
        "/api/admin/categories",
        headers=admin_headers,
        json={"nama": "Test Category"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert "id" in data


def test_admin_category_delete_unused(client, admin_headers):
    r = client.post(
        "/api/admin/categories",
        headers=admin_headers,
        json={"nama": "To Delete"},
    )
    assert r.status_code == 200
    cat_id = r.json()["id"]

    resp = client.delete(
        f"/api/admin/categories/{cat_id}",
        headers=admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"


def test_admin_category_delete_in_use(client, admin_headers):
    """Kategori yang dipakai visitor → 409."""
    client.post("/api/visitor", json={
        "nama": "Test User",
        "institusi": "Test Inc",
        "tujuan": "Meeting",
        "kategori": "Koordinasi",
        "no_hp": "081234567890",
    })
    r = client.get("/api/admin/categories", headers=admin_headers)
    cats = r.json()["data"]
    koordinasi = next((c for c in cats if c["nama"] == "Koordinasi"), None)
    assert koordinasi is not None, "Kategori Koordinasi harus ada"
    resp = client.delete(
        f"/api/admin/categories/{koordinasi['id']}",
        headers=admin_headers,
    )
    assert resp.status_code == 409


# ═══════════════════════════════════════════════
# Auth (session token)
# ═══════════════════════════════════════════════
def test_admin_login_wrong_pin(client):
    resp = client.post("/api/admin/login", json={"pin": "000000"})
    assert resp.status_code == 401


def test_admin_login_success(client):
    resp = client.post("/api/admin/login", json={"pin": "test123"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["token"]
    assert body["expires_in"] == 12 * 3600


def test_admin_pin_not_accepted_as_token(client):
    """Regresi: PIN statis TIDAK boleh diterima sebagai x-token."""
    resp = client.get("/api/admin/stats", headers={"x-token": "test123"})
    assert resp.status_code == 401


def test_admin_token_works(client, admin_headers):
    resp = client.get("/api/admin/stats", headers=admin_headers)
    assert resp.status_code == 200


def test_admin_logout_invalidates_token(client):
    resp = client.post("/api/admin/login", json={"pin": "test123"})
    token = resp.json()["token"]
    headers = {"x-token": token}
    assert client.get("/api/admin/stats", headers=headers).status_code == 200
    assert client.post("/api/admin/logout", headers=headers).status_code == 200
    assert client.get("/api/admin/stats", headers=headers).status_code == 401


# ═══════════════════════════════════════════════
# Export
# ═══════════════════════════════════════════════
def test_admin_export_csv(client, admin_headers):
    resp = client.get("/api/admin/export", headers=admin_headers)
    assert resp.status_code == 200
    assert "text/csv" in resp.headers.get("content-type", "")
    reader = csv.reader(io.StringIO(resp.text))
    header = next(reader)
    assert "Nama" in header
    assert "Institusi" in header
    assert "Kategori" in header


def test_admin_export_csv_formula_sanitize(client, admin_headers):
    """Nama/field yang diawali = + - @ harus di-prefix ' (cegah CSV injection)."""
    client.post("/api/visitor", json={
        "nama": "=HYPERLINK(\"http://evil.example\")",
        "institusi": "@cmd",
        "tujuan": "+SUM(1,1)",
        "kategori": "Koordinasi",
        "no_hp": "081234567890",
    })
    resp = client.get("/api/admin/export", headers=admin_headers)
    assert resp.status_code == 200
    text = resp.text
    assert "'=HYPERLINK" in text
    assert "'@cmd" in text
    assert "'+SUM" in text


# ═══════════════════════════════════════════════
# WA Send
# ═══════════════════════════════════════════════
def test_admin_wa_send_nonexistent(client, admin_headers):
    resp = client.post(
        "/api/admin/visitors/99999/wa-send",
        headers=admin_headers,
    )
    assert resp.status_code in [404, 422, 400]


# ═══════════════════════════════════════════════
# QR Download
# ═══════════════════════════════════════════════
def test_qr_download(client):
    resp = client.get("/qr-download")
    assert resp.status_code == 200
    assert "image/" in resp.headers.get("content-type", "")
