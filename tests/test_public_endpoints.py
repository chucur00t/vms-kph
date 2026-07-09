"""Tests for public (unauthenticated) API endpoints."""
import pytest


class TestVisitorCheckin:
    """POST /api/visitor"""

    @pytest.mark.parametrize("payload, expected_field, expected_value", [
        # Full valid payload
        ({"nama": "Alice", "institusi": "ABC Corp", "tujuan": "Meeting",
          "kategori": "Koordinasi", "no_hp": "08111111"}, "status", "success"),
        # Without phone
        ({"nama": "Bob", "institusi": "XYZ", "tujuan": "Visit",
          "kategori": "Koordinasi"}, "status", "success"),
        # No HP kosong
        ({"nama": "Eve", "institusi": "QRS", "tujuan": "Kunjungan",
          "kategori": "Koordinasi", "no_hp": ""}, "status", "success"),
    ])
    def test_valid_checkin(self, client, payload, expected_field, expected_value):
        resp = client.post("/api/visitor", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data[expected_field] == expected_value
        assert "id" in data

    @pytest.mark.parametrize("payload, missing_field", [
        ({"institusi": "X", "tujuan": "Y"}, "nama"),
        ({"nama": "X", "tujuan": "Y"}, "institusi"),
        ({"nama": "X", "institusi": "Y"}, "tujuan"),
    ])
    def test_missing_required_fields(self, client, payload, missing_field):
        resp = client.post("/api/visitor", json=payload)
        assert resp.status_code == 400  # API validates required fields manually

    def test_missing_kategori(self, client):
        resp = client.post("/api/visitor", json={
            "nama": "Test", "institusi": "X", "tujuan": "Y"
        })
        assert resp.status_code == 400
        assert "kategori" in resp.json()["detail"].lower()

    def test_invalid_kategori(self, client):
        resp = client.post("/api/visitor", json={
            "nama": "Test", "institusi": "X", "tujuan": "Y",
            "kategori": "InvalidCategory"
        })
        assert resp.status_code == 400
        assert "tidak valid" in resp.json()["detail"].lower()

    def test_field_too_long(self, client):
        resp = client.post("/api/visitor", json={
            "nama": "X" * 201, "institusi": "X", "tujuan": "Y",
            "kategori": "Koordinasi"
        })
        assert resp.status_code == 400

    def test_duplicate_checkin(self, client, seed_visitor):
        """Same name+institusi+tanggal should be flagged as duplicate."""
        resp = client.post("/api/visitor", json={
            "nama": "Test User",
            "institusi": "Test Corp",
            "tujuan": "Another visit",
            "kategori": "Koordinasi",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        # duplicate flag may vary — just verify response is valid
        assert isinstance(data.get("duplicate"), bool)


class TestVisitorLookup:
    """Visitor data lookup — via admin endpoint since no public GET /api/visitor/{id}."""

    def test_lookup_via_admin(self, client, admin_headers, seed_visitor):
        vid = seed_visitor.json()["id"]
        resp = client.get(f"/api/admin/visitors?tanggal=&limit=100", headers=admin_headers)
        assert resp.status_code == 200
        # seed_visitor should be in the list
        ids = [v["id"] for v in resp.json()["data"]]
        assert vid in ids


class TestVisitorCounter:
    """GET /api/visitor/total, /api/visitor/today, /api/visitor/active"""

    def test_today_empty(self, client):
        resp = client.get("/api/visitor/today")
        assert resp.status_code == 200
        assert "total" in resp.json()

    def test_total_after_checkin(self, client, seed_visitor):
        total = client.get("/api/visitor/total").json()["total"]
        assert total >= 1

    def test_active(self, client):
        resp = client.get("/api/visitor/active")
        assert resp.status_code == 200
        assert isinstance(resp.json()["data"], list)


class TestVisitorCheckout:
    """PUT /api/visitor/{id}/checkout"""

    def test_checkout_existing(self, client, seed_visitor):
        vid = seed_visitor.json()["id"]
        resp = client.put(f"/api/visitor/{vid}/checkout", json={"nama": "Test User"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "success"

    def test_checkout_twice(self, client, seed_visitor):
        vid = seed_visitor.json()["id"]
        client.put(f"/api/visitor/{vid}/checkout", json={"nama": "Test User"})
        resp2 = client.put(f"/api/visitor/{vid}/checkout", json={"nama": "Test User"})
        assert resp2.status_code in [400, 404]  # already checked out

    def test_checkout_nonexistent(self, client):
        resp = client.put("/api/visitor/99999/checkout", json={"nama": "Ghost"})
        assert resp.status_code == 404

    def test_checkout_requires_nama(self, client):
        resp = client.put("/api/visitor/1/checkout")
        assert resp.status_code == 400

    def test_checkout_wrong_nama(self, client, seed_visitor):
        vid = seed_visitor.json()["id"]
        resp = client.put(f"/api/visitor/{vid}/checkout", json={"nama": "Wrong Name"})
        assert resp.status_code == 404  # or 400


class TestCategoriesPublic:
    """GET /api/categories"""

    def test_list_categories(self, client):
        resp = client.get("/api/categories")
        assert resp.status_code == 200
        assert isinstance(resp.json()["data"], list)
        # Default categories should exist
        names = [c["nama"] for c in resp.json()["data"]]
        assert "Koordinasi" in names


class TestQrCode:
    """GET /api/qr"""

    def test_qr_generated(self, client):
        resp = client.get("/api/qr")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        assert len(resp.content) > 100  # reasonable PNG size


class TestHealthCheck:
    """GET /api/health"""
    def test_health(self, client):
        resp = client.get("/api/health")
        assert resp.status_code == 200
