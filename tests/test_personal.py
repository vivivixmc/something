from fastapi.testclient import TestClient

from app.main import app


def test_home_page():
    with TestClient(app) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    assert "Каталог по машине" in resp.text
    assert "VIN" in resp.text
    assert "₽" not in resp.text
    assert "админ" not in resp.text.lower()


def test_catalog_page():
    with TestClient(app) as client:
        resp = client.get("/catalog")
    assert resp.status_code == 200
    assert "ЯЗДА" in resp.text
    assert "Регион поиска" in resp.text


def test_health():
    with TestClient(app) as client:
        data = client.get("/health").json()
    assert data["ok"] is True
    assert data["sites"] == 29
