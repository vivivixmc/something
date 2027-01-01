from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import MAKE_FILTER


def test_home_page():
    with TestClient(app) as client:
        resp = client.get("/")
    assert resp.status_code == 200
    assert "МАЗ" in resp.text
    assert "цена" not in resp.text.lower()
    assert "админ" not in resp.text.lower()


def test_health():
    with TestClient(app) as client:
        data = client.get("/health").json()
    assert data["ok"] is True
    assert data["make"] == "МАЗ"
    assert data["sites"] == 29


def test_only_maz_make():
    assert MAKE_FILTER == "МАЗ"
