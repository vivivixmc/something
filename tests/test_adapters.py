import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.adapters.autoopt import AutooptAdapter
from app.adapters.autorota import AutorotaAdapter
from app.adapters.arz import ArzAdapter
from app.adapters.generic import GenericAdapter
from app.adapters.hardkam import HardkamAdapter
from app.adapters.kamarik import KamarikAdapter
from app.adapters.nochnoj import NochnojAdapter
from app.adapters.opex import OpexAdapter
from app.adapters.registry import ADAPTERS, build_adapters
from app.adapters.remzap import RemzapAdapter
from app.adapters.topdiesel import TopdieselAdapter
from app.adapters.yarkamp import YarkampAdapter
from app.config import SiteConfig, get_sites_config, reload_config

FIXTURES = Path(__file__).parent / "fixtures"


def make_config(key: str) -> SiteConfig:
    return SiteConfig(
        key=key,
        name=key,
        adapter=key,
        base_url="https://example.com",
        search_url="https://example.com/search?q={article}",
    )


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


async def collect(adapter, article: str, html: str):
    async def fake_get_html(_http, _url):
        return html

    adapter.get_html = fake_get_html  # type: ignore[method-assign]
    return await adapter.search(None, article)  # type: ignore[arg-type]


def test_registry_has_all_fifty_sites():
    reload_config()
    enabled = get_sites_config().enabled_sites()
    assert len(enabled) == 50
    assert len(ADAPTERS) == 50
    adapters = build_adapters(enabled)
    assert len(adapters) == 50


async def test_generic_adapter_parses_cards_and_json_ld():
    adapter = GenericAdapter(make_config("gazkamaz"))
    offers = await collect(adapter, "5320-2402010-10", fixture("remzap.html"))
    assert offers
    assert offers[0].article == "5320-2402010-10"
    assert offers[0].price == Decimal("105000.00")


async def test_remzap_adapter():
    adapter = RemzapAdapter(make_config("remzap"))
    offers = await collect(adapter, "5320-2402010-10", fixture("remzap.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-2402010-10"
    assert first.price == Decimal("105000.00")
    assert first.url.startswith("https://example.com/katalog/")


async def test_nochnoj_adapter():
    adapter = NochnojAdapter(make_config("nochnoj"))
    offers = await collect(adapter, "5320-2402010-10", fixture("nochnoj.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-2402010-10"
    assert first.price == Decimal("182900.00")
    assert first.availability == "Нет в наличии"


async def test_kamarik_adapter():
    adapter = KamarikAdapter(make_config("kamarik"))
    offers = await collect(adapter, "5320-2402010-10", fixture("kamarik.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-2402010-10"
    assert first.price == Decimal("123000.00")
    assert first.availability == "Под заказ"


async def test_arz_adapter():
    adapter = ArzAdapter(make_config("arz"))
    offers = await collect(adapter, "5320-2402010-10", fixture("arz.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-2402010-10"
    assert first.price == Decimal("125832.00")


async def test_opex_adapter():
    adapter = OpexAdapter(make_config("opex"))
    offers = await collect(adapter, "5320-3502110-10", fixture("opex.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-2402010-10"
    assert first.price == Decimal("294271.00")
    assert first.brand == "КАМАЗ"


async def test_autorota_adapter_extracts_article_from_title():
    adapter = AutorotaAdapter(make_config("autorota"))
    offers = await collect(adapter, "5320-2402010-10", fixture("autorota.html"))
    assert offers
    first = offers[0]
    assert first.article == "53205-2402010-40"
    assert first.price == Decimal("197560.00")


async def test_autoopt_adapter_offers_json():
    adapter = AutooptAdapter(make_config("autoopt"))
    offers = await collect(adapter, "5320-2402010-10", fixture("autoopt.html"))
    assert offers
    first = offers[0]
    assert first.article == "53205-2402010-10"
    assert first.price == Decimal("227559.00")
    assert first.brand == "КАМАЗ"


async def test_autoopt_adapter_prices_json_prefers_retail():
    adapter = AutooptAdapter(make_config("autoopt"))
    offers = await collect(adapter, "5320-3502110-10", fixture("autoopt_prices.html"))
    assert offers
    first = offers[0]
    assert first.article == "5320-3502110-10"
    assert first.price == Decimal("3030.00")
    assert first.brand == "КТС"


async def test_topdiesel_adapter():
    adapter = TopdieselAdapter(make_config("topdiesel"))
    offers = await collect(adapter, "500A2905410", fixture("topdiesel.html"))
    assert offers
    first = offers[0]
    assert first.price == Decimal("60.00")
    assert first.article == "500A2905410"


class FakeHttp:
    def __init__(self, page: str, payload: dict):
        self.page = page
        self.payload = payload
        self.posted: list[dict] = []

    async def get_text(self, *_args, **_kwargs):
        return self.page

    async def post_json(self, _url, *, data, **_kwargs):
        self.posted.append(data)
        return self.payload


async def test_yarkamp_adapter_prefers_own_price():
    payload = json.loads(fixture("yarkamp_find.json"))
    http = FakeHttp('<meta name="csrf-token" content="token-123">', payload)
    adapter = YarkampAdapter(make_config("yarkamp"))
    offers = await adapter.search(http, "5320-3502110-10")  # type: ignore[arg-type]
    assert offers
    first = offers[0]
    assert first.price == Decimal("2705.00")
    assert first.article == "5320350211010"
    assert http.posted[0]["term"] == "5320-3502110-10"


async def test_hardkam_adapter_parses_json_ld(monkeypatch):
    product_line = next(
        line
        for line in fixture("hardkam_ldjson.txt").splitlines()
        if '"@type":"Product"' in line
    )
    html = (
        "<html><body><h1>Кулак разжимной</h1>"
        f'<script type="application/ld+json">{product_line}</script>'
        "</body></html>"
    )

    adapter = HardkamAdapter(make_config("hardkam"))

    async def fake_candidates(_http, _article, _requested):
        return ["https://example.com/product/5320-3502110-10"]

    monkeypatch.setattr(adapter, "_candidates", fake_candidates)

    class Http:
        settings = type("Settings", (), {"search_cache_ttl": 900})()

        async def get_text(self, *_args, **_kwargs):
            return html

    offers = await adapter.search(Http(), "5320-3502110-10")  # type: ignore[arg-type]
    assert len(offers) == 1
    offer = offers[0]
    assert offer.article == "5320-3502110-10"
    assert offer.price == Decimal("2726.50")
    assert offer.availability == "В наличии"

def test_cover_image_and_json_image():
    from app.adapters.base import BaseAdapter, parse_html

    class Dummy(BaseAdapter):
        async def search(self, http, article):
            return []

    adapter = Dummy(make_config("dummy"))
    card = parse_html('<div class="card"><a href="/x"><img data-src="/img/part.jpg"></a></div>').css_first(".card")
    assert adapter.cover_image(card) == "https://example.com/img/part.jpg"
    assert adapter.json_image({"url": "//cdn.example.com/a.png"}) == "https://cdn.example.com/a.png"
    assert adapter.json_image(["https://cdn.example.com/b.png"]) == "https://cdn.example.com/b.png"
    assert adapter.cover_image(None) == ""
    assert adapter.json_image(None) == ""
    # Логотипы и заглушки вместо фото запчасти не показываем.
    logo_then_part = parse_html(
        '<div class="c"><img src="/img/logo.png"><img data-src="/img/part2.jpg"></div>'
    ).css_first(".c")
    assert adapter.cover_image(logo_then_part) == "https://example.com/img/part2.jpg"
    no_photo = parse_html('<div class="c"><img src="/static/no_photo.png"></div>').css_first(".c")
    assert adapter.cover_image(no_photo) == ""
    assert adapter.json_image("https://cdn.example.com/logo.svg") == ""
    assert adapter.json_image("https://cdn.example.com/placeholder.png") == ""
