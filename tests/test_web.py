from decimal import Decimal

from fastapi.testclient import TestClient

from app.main import app
from app.pipeline import _persist
from app.schemas import RawOffer, SearchOutcome, SiteResult


def test_index_page_renders_region():
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "Свердловская область" in response.text
    assert "5320-2402010-10" in response.text


def test_health_endpoint_reports_sites():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["sites"] == 50


def test_short_article_returns_validation_error():
    with TestClient(app) as client:
        response = client.post("/search?partial=1", data={"article": "123"})
    assert response.status_code == 200
    assert "Введите артикул, OEM-номер или ключевые слова" in response.text


def test_search_outcome_sorts_offers_globally_and_csv_exports_sorted():
    outcome = SearchOutcome(
        article_input="5320-3502110-10",
        article_norm="5320350211010",
        region="Свердловская область",
        results=[
            SiteResult(
                site_key="kamarik",
                site_name="КАМА-RIK",
                region="Набережные Челны",
                offers=[
                    RawOffer(
                        site_key="kamarik",
                        site_name="КАМА-RIK",
                        title="Кулак разжимной",
                        article="5320-3502110-10",
                        price=Decimal("0.00"),
                        match_kind="exact",
                        match_score=100,
                        match_label="точный",
                    )
                ],
            ),
            SiteResult(
                site_key="opex",
                site_name="OPEX",
                region="Москва",
                offers=[
                    RawOffer(
                        site_key="opex",
                        site_name="OPEX",
                        title="Кулак разжимной вариант",
                        article="5320-3502110",
                        price=Decimal("1315.00"),
                        match_kind="variant",
                        match_score=92,
                        match_label="вариант",
                    )
                ],
            ),
            SiteResult(
                site_key="yarkamp",
                site_name="ЯрКамп",
                region="Ярославль",
                offers=[
                    RawOffer(
                        site_key="yarkamp",
                        site_name="ЯрКамп",
                        title="Кулак разжимной",
                        article="5320-3502110-10",
                        price=Decimal("2705.00"),
                        match_kind="exact",
                        match_score=100,
                        match_label="точный",
                    )
                ],
            ),
            SiteResult(
                site_key="autoopt",
                site_name="АвтоОпт",
                region="Москва",
                offers=[
                    RawOffer(
                        site_key="autoopt",
                        site_name="АвтоОпт",
                        title="Кулак разжимной",
                        article="5320-3502110-10",
                        price=Decimal("1518.00"),
                        match_kind="exact",
                        match_score=100,
                        match_label="точный",
                    )
                ],
            ),
        ],
    )

    assert [o.site_key for o in outcome.offers] == ["autoopt", "yarkamp", "kamarik", "opex"]

    run_id = _persist(outcome)
    assert run_id is not None

    with TestClient(app) as client:
        csv_resp = client.get(f"/export.csv?run_id={run_id}")
        assert csv_resp.status_code == 200
        lines = [line for line in csv_resp.text.lstrip("\ufeff").splitlines() if line]
        assert lines[1].startswith("АвтоОпт;1518,00;1669,80;151,80;")
        assert lines[2].startswith("ЯрКамп;2705,00;2975,50;270,50;")
        assert lines[3].startswith("КАМА-RIK;по запросу;по запросу;0,00;")
        assert lines[4].startswith("OPEX;1315,00;1446,50;131,50;")


def test_user_single_price_markup_and_admin_order_flow(monkeypatch):
    fake_outcome = SearchOutcome(
        article_input="5320-3502110-10",
        article_norm="5320350211010",
        region="Свердловская область",
        results=[
            SiteResult(
                site_key="autoopt",
                site_name="АвтоОпт",
                region="Москва",
                offers=[
                    RawOffer(
                        site_key="autoopt",
                        site_name="АвтоОпт",
                        title="Кулак разжимной 5320-3502110-10 задний правый",
                        article="5320-3502110-10",
                        price=Decimal("1000.00"),
                        url="https://www.autoopt.ru/catalog/ts/kamaz/5320-3502110-10",
                        brand="КАМАЗ",
                        availability="В наличии",
                        match_kind="exact",
                        match_score=100,
                        match_label="точный",
                    )
                ],
            ),
            SiteResult(
                site_key="yarkamp",
                site_name="ЯрКамп",
                region="Ярославль",
                offers=[
                    RawOffer(
                        site_key="yarkamp",
                        site_name="ЯрКамп",
                        title="Кулак разжимной 5320-3502110-10",
                        article="5320-3502110-10",
                        price=Decimal("1500.00"),
                        url="https://shop.yarkamp.ru/item/5320-3502110-10",
                        brand="КАМАЗ",
                        availability="В наличии",
                        match_kind="exact",
                        match_score=100,
                        match_label="точный",
                    )
                ],
            ),
        ],
    )
    fake_outcome.run_id = _persist(fake_outcome)

    async def fake_run_search(
        _article: str, _region: str | None = None, _vehicle: str | None = None
    ) -> SearchOutcome:
        return fake_outcome

    monkeypatch.setattr("app.main.run_search", fake_run_search)

    with TestClient(app) as client:
        # 1. Страница покупателя показывает ОДНУ цену: медиана (1000, 1500 → 1250) + 10% = 1 375 ₽
        search_resp = client.post("/search?partial=1", data={"article": "5320-3502110-10"})
        assert search_resp.status_code == 200
        assert "1 375 ₽" in search_resp.text
        # Покупатель не видит закупочную цену 1 000 ₽ и прямую ссылку на поставщика
        assert "https://www.autoopt.ru/catalog/ts/kamaz/5320-3502110-10" not in search_resp.text

        # 2. Покупатель оформляет заказ на 2 шт.
        best_offer_id = fake_outcome.offers[0].offer_id
        order_resp = client.post(
            "/order?partial=1",
            data={
                "customer_name": "Иван Петров",
                "customer_phone": "+79991112233",
                "customer_comment": "Екатеринбург, Сортировка",
                "quantity": "2",
                "run_id": str(fake_outcome.run_id),
                "offer_id": str(best_offer_id),
                "article": "5320-3502110-10",
            },
        )
        assert order_resp.status_code == 200
        assert "успешно оформлен" in order_resp.text
        assert "2 750 ₽" in order_resp.text

        # 3. У админа на /admin появляется заказ, заработок +750 ₽ и прямая ссылка на поставщика
        admin_resp = client.get("/admin")
        assert admin_resp.status_code == 200
        assert "Иван Петров" in admin_resp.text
        assert "+79991112233" in admin_resp.text
        assert "АвтоОпт" in admin_resp.text
        assert "https://www.autoopt.ru/catalog/ts/kamaz/5320-3502110-10" in admin_resp.text
        assert "+750 ₽" in admin_resp.text



def test_catalog_vin_prefill_and_category_search(monkeypatch):
    calls = {}

    async def fake_run_search(article, region=None, vehicle=None):
        calls["article"] = article
        calls["vehicle"] = vehicle
        return SearchOutcome(
            article_input=article,
            article_norm=article,
            region="Свердловская область",
            results=[],
        )

    monkeypatch.setattr("app.main.run_search", fake_run_search)

    with TestClient(app) as client:
        resp = client.get("/catalog?vin=XTC532000A1234567&category=brake_pads")

    assert resp.status_code == 200
    assert calls["article"] == "тормозные колодки"
    assert calls["vehicle"] == "КАМАЗ 5320"
    assert "КАМАЗ 5320" in resp.text

def test_vin_in_article_field_redirects_to_catalog(monkeypatch):
    async def fake_run_search(article, region=None, vehicle=None):
        return SearchOutcome(
            article_input=article,
            article_norm=article,
            region="Свердловская область",
            results=[],
        )

    monkeypatch.setattr("app.main.run_search", fake_run_search)

    with TestClient(app) as client:
        resp = client.post("/search?partial=1", data={"article": "YE13B2010AB088394"})
    assert resp.status_code == 200
    assert "vin=YE13B2010AB088394" in str(resp.url)
    assert "Van Hool" in resp.text


def test_catalog_vin_without_category_searches_vehicle(monkeypatch):
    calls = {}

    async def fake_run_search(article, region=None, vehicle=None):
        calls["article"] = article
        calls["vehicle"] = vehicle
        return SearchOutcome(
            article_input=article,
            article_norm=article,
            region="Свердловская область",
            results=[],
        )

    monkeypatch.setattr("app.main.run_search", fake_run_search)

    with TestClient(app) as client:
        resp = client.get("/catalog?vin=Y3M64220820001202")

    assert resp.status_code == 200
    assert calls["article"] == "МАЗ"
    assert calls["vehicle"] == "МАЗ 6422"
