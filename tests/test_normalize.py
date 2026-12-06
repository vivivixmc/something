from decimal import Decimal

from app.normalize import (
    article_from_text,
    clean_article,
    detect_availability,
    normalize_article,
    parse_delivery_days,
    parse_price,
)


def test_normalize_article_equivalence():
    assert normalize_article("5320-2402010-10") == "5320240201010"
    assert normalize_article("5320 2402010 10") == "5320240201010"
    assert normalize_article("5320/2402010/10") == "5320240201010"
    assert normalize_article(" 5320-2402010-10 ") == "5320240201010"


def test_normalize_article_transliterates_cyrillic_lookalikes():
    assert normalize_article("500А-2905410") == normalize_article("500A-2905410")
    assert normalize_article("АВС123") == "ABC123"


def test_clean_article_strips_prefix_and_quotes():
    assert clean_article("Артикул: 5320-3502110-10") == "5320-3502110-10"
    assert clean_article("арт. 740.30-3902001") == "740.30-3902001"
    assert clean_article('«040500-1000100-02»') == "040500-1000100-02"
    assert clean_article(None) == ""


def test_article_from_text():
    assert article_from_text("Артикул: 5320-3502110-10") == "5320-3502110-10"
    assert article_from_text("Код товара 5320-2402010-10") == "5320-2402010-10"
    assert article_from_text("нет артикула") == ""


def test_parse_price_with_currency():
    assert parse_price("1 234,56 ₽") == Decimal("1234.56")
    assert parse_price("182 900 ₽ /шт") == Decimal("182900.00")
    assert parse_price("2 705 руб.") == Decimal("2705.00")
    assert parse_price("14 542,00 ₽") == Decimal("14542.00")
    assert parse_price("по запросу") is None


def test_parse_price_without_currency_does_not_truncate_digits():
    # Регрессия: раньше «2599.00» превращалось в 259.00.
    assert parse_price("2599.00", require_currency=False) == Decimal("2599.00")
    assert parse_price("2705", require_currency=False) == Decimal("2705.00")
    assert parse_price("2535.31", require_currency=False) == Decimal("2535.31")
    assert parse_price("1 234,56", require_currency=False) == Decimal("1234.56")


def test_detect_availability():
    assert detect_availability("В наличии на складе") == "В наличии"
    assert detect_availability("Нет в наличии") == "Нет в наличии"
    assert detect_availability("Под заказ, 5 дней") == "Под заказ"
    assert detect_availability("что-то непонятное") is None


def test_parse_delivery_days():
    assert parse_delivery_days("Доставка 3 дня") == 3
    assert parse_delivery_days("7-10 дней") == 7
    assert parse_delivery_days("под заказ") is None
