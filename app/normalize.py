from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

# Кириллические символы, которые в артикулах почти всегда означают латиницу.
_CYR_TO_LAT = str.maketrans(
    {
        "А": "A",
        "В": "B",
        "С": "C",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "Т": "T",
        "У": "Y",
        "Х": "X",
        "а": "a",
        "в": "b",
        "с": "c",
        "е": "e",
        "к": "k",
        "м": "m",
        "н": "h",
        "о": "o",
        "р": "p",
        "т": "t",
        "у": "y",
        "х": "x",
    }
)

_ARTICLE_PREFIX_RE = re.compile(
    r"^\s*(?:артикул|арт\.?|код\s*(?:товара|детали)?|oem|номер)\s*[:\-]?\s*",
    re.IGNORECASE,
)
_ARTICLE_JUNK_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё]")
_NUMBER_PATTERN = (
    r"(?<![\d.,])"
    r"(\d{1,3}(?:[\s\u00a0\u202f]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"(?!\d)"
)
_PRICE_RE = re.compile(
    _NUMBER_PATTERN
    + r"\s*(?:₽|руб(?:\.|лей|ля|ль)?|р\.?(?![A-Za-zА-Яа-я]))",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(_NUMBER_PATTERN)


def clean_article(value: str | None) -> str:
    """Артикул в человеческом виде: без подписи «Артикул:» и мусора по краям."""
    if not value:
        return ""
    value = str(value).replace("\u00a0", " ").replace("\u202f", " ").strip()
    value = _ARTICLE_PREFIX_RE.sub("", value)
    value = re.sub(r"^[\s\"'«»]+|[\s\"'«».,;]+$", "", value)
    return value.strip()


def normalize_article(value: str | None) -> str:
    """Компактный ключ для сравнения: 5320-2402010-10 == 5320240201010."""
    value = clean_article(value)
    if not value:
        return ""
    value = value.translate(_CYR_TO_LAT).upper()
    return _ARTICLE_JUNK_RE.sub("", value)


def article_from_text(text: str | None) -> str:
    """Достаёт артикул из строки вида «Артикул: 5320-2402010-10»."""
    if not text:
        return ""
    match = re.search(
        r"(?:артикул|арт|oem|номер|код(?:\s+(?:товара|детали))?)\b[\s.,:;\-]*"
        r"([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9\-\/\.]{3,})",
        text,
        re.IGNORECASE,
    )
    if not match:
        return ""
    candidate = clean_article(match.group(1))
    return candidate if is_probably_article(candidate) else ""


def parse_price(text: str | None, *, require_currency: bool = True) -> Decimal | None:
    """Парсит цену из строки. «1 234,56 ₽» -> Decimal('1234.56')."""
    if text is None:
        return None
    value = str(text).replace("\u00a0", " ").replace("\u202f", " ")
    match = _PRICE_RE.search(value)
    if not match and not require_currency:
        match = _AMOUNT_RE.search(value)
    if not match:
        return None
    raw = match.group(1).replace(" ", "").replace("\u00a0", "")
    if "," in raw and "." in raw:
        # 1.234,56 -> 1234.56 ; 1,234.56 -> 1234.56
        if raw.rfind(",") > raw.rfind("."):
            raw = raw.replace(".", "").replace(",", ".")
        else:
            raw = raw.replace(",", "")
    elif "," in raw:
        raw = raw.replace(",", ".")
    try:
        return Decimal(raw).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_int(value: str | int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value
    match = re.search(r"\d+", str(value).replace("\u00a0", " "))
    return int(match.group()) if match else None


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    value = str(value).replace("Ё", "Е").replace("ё", "е").lower()
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def detect_availability(text: str | None) -> str | None:
    value = normalize_text(text)
    if not value:
        return None
    if "нет в наличии" in value or "отсутствует" in value or "снят с производства" in value:
        return "Нет в наличии"
    if "под заказ" in value or "ожидается" in value or "предзаказ" in value:
        return "Под заказ"
    if "в наличии" in value or "на складе" in value:
        return "В наличии"
    return None


def parse_delivery_days(text: str | None) -> int | None:
    if not text:
        return None
    matches = re.findall(
        r"(\d{1,2})(?:\s*[-–—]\s*\d{1,2})?\s*(?:дн|день|дня|сут)",
        str(text),
        re.IGNORECASE,
    )
    if not matches:
        return None
    values = [int(x) for x in matches if int(x) > 0]
    return min(values) if values else None


def is_probably_article(value: str | None) -> bool:
    norm = normalize_article(value)
    if len(norm) < 5:
        return False
    return any(ch.isdigit() for ch in norm)


def calc_client_price(supplier_price: Decimal | float | int | None, markup_percent: int = 10) -> Decimal | None:
    """Цена для покупателя с наценкой админа (+10% по умолчанию)."""
    if supplier_price is None:
        return None
    try:
        base = Decimal(str(supplier_price))
    except (InvalidOperation, ValueError):
        return None
    if base <= 0:
        return None
    multiplier = (Decimal(100) + Decimal(markup_percent)) / Decimal(100)
    return (base * multiplier).quantize(Decimal("0.01"))


def calc_admin_profit(
    supplier_price: Decimal | float | int | None,
    client_price: Decimal | float | int | None = None,
    *,
    quantity: int = 1,
    markup_percent: int = 10,
) -> Decimal:
    """Заработок админа с заказа (разница между ценой клиента и ценой поставщика * количество)."""
    if supplier_price is None:
        return Decimal("0.00")
    try:
        base = Decimal(str(supplier_price))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")
    if base <= 0:
        return Decimal("0.00")
    resolved_client = (
        Decimal(str(client_price))
        if client_price is not None
        else (calc_client_price(base, markup_percent) or base)
    )
    qty = max(1, int(quantity or 1))
    return ((resolved_client - base) * Decimal(qty)).quantize(Decimal("0.01"))
