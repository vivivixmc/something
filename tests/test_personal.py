from fastapi.testclient import TestClient

from app.main import app


def test_trucks_page():
    with TestClient(app) as client:
        resp = client.get("/trucks")
    assert resp.status_code == 200
    assert "Грузовые машины" in resp.text
    assert "Легковые машины" in resp.text
    assert "₽" not in resp.text


def test_cars_page():
    with TestClient(app) as client:
        resp = client.get("/cars")
    assert resp.status_code == 200
    assert "Легковые машины" in resp.text
    assert "Toyota" in resp.text
    assert "тормозные колодки" in resp.text


def test_health():
    with TestClient(app) as client:
        data = client.get("/health").json()
    assert data["ok"] is True
    assert data["trucks"] > 0
    assert data["cars"] > 0
    assert data["salvage"] > 0


def test_root_redirects_to_trucks():
    with TestClient(app) as client:
        resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/trucks"
