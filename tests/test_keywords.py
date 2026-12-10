from decimal import Decimal

from app.pipeline import _enrich_keywords, is_keyword_query, keyword_tokens
from app.schemas import RawOffer


def _offer(title: str, price: str = "1000.00", site: str = "Магазин") -> RawOffer:
    return RawOffer(
        site_key=site.lower(),
        site_name=site,
        title=title,
        price=Decimal(price),
    )


def test_is_keyword_query():
    assert is_keyword_query("тормозные колодки")
    assert is_keyword_query("колодки")
    assert not is_keyword_query("5320-2402010-10")
    assert not is_keyword_query("HU13125X")
    assert not is_keyword_query("")


def test_keyword_tokens_drop_stop_words():
    assert keyword_tokens("тормозные колодки для КАМАЗ") == ["тормозные", "колодки", "камаз"]
    assert keyword_tokens("  ") == []


def test_enrich_keywords_requires_all_words_for_short_query():
    offers = [
        _offer("Колодка тормозная 5320-3501080", site="A", price="900"),
        _offer("Тормозной диск передний", site="B", price="800"),
        _offer("Фильтр масляный", site="C", price="700"),
        _offer("Колодки тормозные задние КАМАЗ", site="D", price="950"),
    ]
    kept = _enrich_keywords(offers, "тормозные колодки")
    titles = [o.title for o in kept]
    assert len(kept) == 2
    assert "Тормозной диск передний" not in titles
    assert "Фильтр масляный" not in titles
    assert all(o.match_kind == "keyword" for o in kept)
    assert all(o.match_score == 100 for o in kept)
    # сортировка по цене
    assert [o.price for o in kept] == sorted(o.price for o in kept)


def test_enrich_keywords_single_word():
    offers = [
        _offer("Колодки тормозные", site="A"),
        _offer("Колодка сцепления", site="B"),
        _offer("Радиатор", site="C"),
    ]
    kept = _enrich_keywords(offers, "колодки")
    assert [o.site_name for o in kept] == ["A", "B"]


def test_enrich_keywords_vehicle_filter():
    offers = [
        _offer("Патрубок радиатора КАМАЗ 5320", site="A"),
        _offer("Патрубок радиатора ГАЗ", site="B"),
        _offer("Патрубок радиатора", site="C"),
    ]
    kept = _enrich_keywords(offers, "патрубок", vehicle="КАМАЗ 5320")
    assert [o.site_name for o in kept] == ["A"]


def test_enrich_keywords_vehicle_prefers_exact_model():
    offers = [
        _offer("Патрубок МАЗ 6422", site="A"),
        _offer("Патрубок МАЗ 5335", site="B"),
    ]
    kept = _enrich_keywords(offers, "патрубок", vehicle="МАЗ 6422")
    assert [o.site_name for o in kept] == ["A"]


def test_enrich_keywords_vehicle_falls_back_to_make():
    offers = [
        _offer("Патрубок радиатора МАЗ", site="A"),
        _offer("Патрубок радиатора КАМАЗ", site="B"),
    ]
    kept = _enrich_keywords(offers, "патрубок", vehicle="МАЗ 6422")
    assert [o.site_name for o in kept] == ["A"]


def test_enrich_keywords_vehicle_alias():
    offers = [
        _offer("Патрубок ВОЛЬВО FH", site="A"),
        _offer("Патрубок КАМАЗ", site="B"),
    ]
    kept = _enrich_keywords(offers, "патрубок", vehicle="Volvo")
    assert [o.site_name for o in kept] == ["A"]

def test_enrich_keywords_prefers_head_matches():
    offers = [
        _offer("Кольцо уплотнительное компрессора VOLVO FH12", site="A", price="25"),
        _offer("Компрессор Volvo FH12", site="B", price="30000"),
        _offer("Патрубок компрессора Volvo FH12", site="C", price="500"),
    ]
    kept = _enrich_keywords(offers, "компрессор volvo fh12")
    assert [o.site_name for o in kept] == ["B"]


def test_enrich_keywords_head_fallback_when_no_head_matches():
    offers = [_offer("Кольцо компрессора VOLVO", site="A")]
    kept = _enrich_keywords(offers, "компрессор volvo")
    assert [o.site_name for o in kept] == ["A"]

def test_enrich_keywords_requires_all_words_before_relaxing():
    offers = [
        _offer("Компрессор кондиционера Volvo FH12", site="A", price="15000"),
        _offer("Компрессор воздушный Volvo FH12", site="B", price="40000"),
    ]
    kept = _enrich_keywords(offers, "компрессор воздушный volvo fh12")
    assert [o.site_name for o in kept] == ["B"]


def test_enrich_keywords_relaxes_when_all_words_missing():
    offers = [_offer("Компрессор Volvo FH12", site="A")]
    kept = _enrich_keywords(offers, "компрессор воздушный volvo fh12")
    assert [o.site_name for o in kept] == ["A"]

def test_enrich_keywords_turbo_alias():
    offers = [
        _offer("Кольцо уплотнительное турбины", site="A"),
        _offer("Турбокомпрессор КАМАЗ S300G", site="B", price="35000"),
        _offer("ТКР-7 турбина КАМАЗ", site="C", price="30000"),
    ]
    kept = _enrich_keywords(offers, "турбина")
    sites = [o.site_name for o in kept]
    assert "B" in sites
    assert "C" in sites
    assert "A" not in sites

def test_site_in_region_all_russia_and_city():
    from app.pipeline import ALL_RUSSIA, site_in_region

    assert site_in_region("Москва", ALL_RUSSIA)
    assert site_in_region("Москва", "Москва")
    assert not site_in_region("Набережные Челны", "Москва")
    assert site_in_region("Россия", "Москва")
    assert site_in_region("Екатеринбург / РФ", "Москва")


def test_short_brand_does_not_match_inside_word():
    from app.pipeline import _token_matches

    assert not _token_matches("ман", "манжета 70x92x13")
    assert _token_matches("ман", "запчасти ман tgx")
    assert _token_matches("маз", "маз 6422")


def test_new_categories_and_makes_exist():
    from app.catalog import PART_CATEGORIES, category_phrase
    from app.vehicles import VEHICLE_MAKES

    assert len(PART_CATEGORIES) >= 15
    assert category_phrase("brake_pads") == "тормозные колодки"
    assert "Scania" in VEHICLE_MAKES and "MAN" in VEHICLE_MAKES and "Mercedes-Benz" in VEHICLE_MAKES

def test_exclude_words_drop_wrong_parts():
    from app.pipeline import _enrich_keywords

    offers = [
        _offer("Поршень компрессора 2-х цил.", site="A", price="120"),
        _offer("Поршень ГАЗ 3110 сцепления", site="B", price="215"),
        _offer("Поршень ГАЗ 3110 рабочего цилиндра", site="C", price="300"),
    ]
    kept = _enrich_keywords(offers, "поршень")
    assert [o.site_name for o in kept] == ["C"]


def test_exclude_words_only_for_matching_phrase():
    from app.pipeline import _excludes_for

    assert "коромысел" in _excludes_for("мост")
    assert "коромысел" in _excludes_for("мост ведущий")
    assert _excludes_for("тормозные колодки") == []

def test_vehicle_filter_falls_back_to_category_when_no_brand_in_titles():
    from app.pipeline import _enrich_keywords

    offers = [
        _offer("Шатун КАМАЗ компрессора", site="A", price="300"),
        _offer("Шатун коленчатого вала дизеля", site="B", price="2000"),
    ]
    kept = _enrich_keywords(offers, "шатун", vehicle="Scania R440")
    assert [o.site_name for o in kept] == ["A", "B"]
