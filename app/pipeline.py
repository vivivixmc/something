from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict
from decimal import Decimal

from .adapters.registry import build_adapters
from .config import get_sites_config
from .http_client import HttpClient
from .matching import best_article, looks_like_article, match_article, match_rank
from .normalize import clean_article, normalize_article, normalize_text
from .schemas import RawOffer, SearchOutcome, SiteResult
from .vehicles import VEHICLE_ALIASES

logger = logging.getLogger(__name__)

ALL_RUSSIA = "Вся Россия"


def site_in_region(site_region: str, selected: str) -> bool:
    """Поставщик участвует в поиске, если регион выбран «Вся Россия» или поставщик федеральный/в выбранном городе."""
    if not selected or selected == ALL_RUSSIA:
        return True
    value = site_region or ""
    return selected in value or "Россия" in value or "РФ" in value

_WORD_SPLIT_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё]+")
_KEYWORD_STOP_WORDS = {"для", "или", "под", "при", "без", "шт", "штук", "новый", "новая", "новые"}

# Синонимы названий деталей: турбина = турбокомпрессор = ТКР.
_PART_ALIASES: dict[str, list[str]] = {
    "турбина": ["турбокомпрессор", "ткр"],
    "турбокомпрессор": ["турбина", "ткр"],
    "ткр": ["турбина", "турбокомпрессор"],
}


def _part_variants(token: str) -> tuple[str, ...]:
    return (token, *_PART_ALIASES.get(token, []))


def is_keyword_query(query: str) -> bool:
    """Поиск по словам (напр. «тормозные колодки») вместо артикула/OEM."""
    cleaned = clean_article(query)
    if not cleaned:
        return False
    if any(ch.isspace() for ch in cleaned):
        return True
    norm = normalize_article(cleaned)
    return bool(norm) and not any(ch.isdigit() for ch in norm)


# Признаки грузового/коммерческого транспорта — отсекаем на странице легковых.
TRUCK_MARKERS = [
    "камаз", "kamas", "маз", "газель", "gazel", "соболь", "валдай", "урал", "краз", "зил",
    "volvo fh", "volvo fm", "volvo fl", "scania", "man tga", "man tgs", "man tgx", "daf xf",
    "iveco stralis", "iveco eurocargo", "mercedes actros", "mercedes atego", "renault magnum",
    "howo", "shacman", "foton", "sinotruk", "sitrak", "hd65", "hd78", "hd120", "county",
    "мтз", "белаз", "комбайн", "экскаватор", "прицеп", "полуприцеп",
    "автобус", "паз", "лиаз", "самосвал", "тягач",
]

# Признаки легкового автомобиля — отсекаем на странице грузовых.
CAR_MARKERS = [
    "лада", "lada", "ваз", "vaz", "granta", "веста", "vesta", "приора", "калина",
    "toyota camry", "toyota corolla", "rav4", "hyundai solaris", "kia rio",
    "volkswagen golf", "passat", "polo", "bmw 3", "bmw 5", "audi a4",
    "skoda octavia", "renault logan", "ford focus", "mondeo", "matiz", "nexia", "lanos",
]


def filter_by_vehicle_type(offers: list[RawOffer], vehicle_type: str) -> list[RawOffer]:
    """Убирает грузовые детали из легковой выдачи и легковые из грузовой."""
    from .normalize import normalize_text

    markers = TRUCK_MARKERS if vehicle_type == "car" else CAR_MARKERS
    result: list[RawOffer] = []
    for offer in offers:
        haystack = normalize_text(" ".join(filter(None, [offer.title, offer.brand or ""])))
        if any(marker in haystack for marker in markers):
            continue
        result.append(offer)
    return result


def keyword_tokens(query: str) -> list[str]:
    tokens = [
        token
        for token in _WORD_SPLIT_RE.split(normalize_text(query))
        if len(token) >= 3 and token not in _KEYWORD_STOP_WORDS
    ]
    return tokens


def _token_matches(token: str, haystack: str) -> bool:
    # Простое усечение окончаний: «колодки» -> «колод», «тормозная» -> «тормо».
    # Начало слова обязательно, чтобы «маз» не находился внутри «камаз».
    # Короткие слова («ман», «даф») совпадают только целиком, иначе «ман» находит «манжета».
    stem = token if len(token) <= 5 else token[:5]
    ending = r"(?![0-9a-zа-яё])" if len(token) <= 4 else ""
    return re.search(r"(?<![0-9a-zа-яё])" + re.escape(stem) + ending, haystack) is not None


def _vehicle_token_matches(token: str, haystack: str) -> bool:
    variants = (token, *VEHICLE_ALIASES.get(token, []))
    return any(_token_matches(variant, haystack) for variant in variants)


def _part_token_matches(token: str, haystack: str) -> bool:
    return any(_token_matches(variant, haystack) for variant in _part_variants(token))


def _excludes_for(query: str) -> list[str]:
    """Стоп-слова для запроса: берём самую длинную подкатегорию, с которой начинается запрос."""
    from .catalog import PART_EXCLUDES

    normalized = normalize_text(query)
    best: list[str] = []
    best_len = 0
    for phrase, words in PART_EXCLUDES.items():
        key = normalize_text(phrase)
        if normalized.startswith(key) and len(key) > best_len:
            best, best_len = words, len(key)
    return best


def _head_token_match(tokens: list[str], haystack: str) -> bool:
    """Деталь названа в начале заголовка: «Компрессор ...», а не «Кольцо ... компрессора»."""
    for token in tokens:
        for variant in _part_variants(token):
            stem = variant if len(variant) <= 5 else variant[:5]
            match = re.search(r"(?<![0-9a-zа-яё])" + re.escape(stem), haystack)
            if match and match.start() <= 2:
                return True
    return False


def _enrich_keywords(offers: list[RawOffer], query: str, vehicle: str | None = None) -> list[RawOffer]:
    """Оставляет предложения со словами запроса; машина фильтрует строго, а если ничего не осталось — мягко."""
    tokens = keyword_tokens(query)
    vehicle_tokens = keyword_tokens(vehicle) if vehicle else []
    if not tokens:
        return offers
    total = len(tokens) + len(vehicle_tokens)

    excludes = _excludes_for(query)
    candidates: list[tuple[RawOffer, int, int, str]] = []
    for offer in offers:
        haystack = normalize_text(
            " ".join(filter(None, [offer.title, offer.brand or "", offer.article]))
        )
        if any(normalize_text(word) in haystack for word in excludes):
            continue
        matched = sum(1 for token in tokens if _part_token_matches(token, haystack))
        if matched == 0:
            continue
        vehicle_matched = sum(1 for token in vehicle_tokens if _vehicle_token_matches(token, haystack))
        candidates.append((offer, matched, vehicle_matched, haystack))

    # Сначала все слова запроса, затем большинство, затем хоть одно.
    half = max(1, (len(tokens) + 1) // 2)
    full = [item for item in candidates if item[1] >= len(tokens)]
    majority = [item for item in candidates if item[1] >= half]
    chosen = full or majority or candidates

    if vehicle_tokens:
        strict = [item for item in chosen if item[2] >= len(vehicle_tokens)]
        loose = [item for item in chosen if item[2] >= 1]
        # Если марка/модель в названиях не встречается, всё равно показываем
        # совпадения по категории — они часто подходят, просто без указания марки.
        chosen = strict or loose or chosen

    # Если деталь названа в начале хотя бы одного заголовка - оставляем только такие.
    head = [item for item in chosen if _head_token_match(tokens, item[3])]
    if head:
        chosen = head

    kept: list[RawOffer] = []
    for offer, matched, vehicle_matched, _haystack in chosen:
        offer.match_kind = "keyword"
        offer.match_score = int((matched + vehicle_matched) * 100 / total)
        offer.match_label = "по словам"
        kept.append(offer)
    kept.sort(key=lambda o: (o.site_name, o.title))
    return kept


def _friendly_error(exc: BaseException, timeout: float) -> str:
    if isinstance(exc, asyncio.TimeoutError):
        return f"таймаут {timeout:.0f} с"
    message = str(exc).strip() or exc.__class__.__name__
    if "HTTP 403" in message:
        return "сайт запретил запрос (HTTP 403)"
    if "HTTP 429" in message:
        return "слишком много запросов (HTTP 429)"
    if "HTTP 404" in message:
        return "поиск не найден (HTTP 404)"
    if "не удалось загрузить" in message:
        return "сайт не ответил"
    return message[:220]


def _dedupe(offers: list[RawOffer]) -> list[RawOffer]:
    """Убираем только абсолютные дубли одной и той же ссылки; разные предложения не схлопываем."""
    seen: set[str] = set()
    result: list[RawOffer] = []
    for offer in offers:
        key = offer.url or (offer.site_key, offer.title, offer.article, offer.price)
        if key in seen:
            continue
        seen.add(key)
        result.append(offer)
    return result


def _enrich(offers: list[RawOffer], requested: str) -> list[RawOffer]:
    for offer in offers:
        found = offer.article
        if not looks_like_article(found):
            found = best_article(offer.title, offer.url.replace("_", " "))
            offer.article = found
        match = match_article(requested, found, offer.title)
        offer.match_kind = match.kind
        offer.match_score = match.score
        offer.match_label = match.label
    offers = [
        offer
        for offer in offers
        if offer.match_kind in {"exact", "variant", "analog"}
    ]
    offers.sort(
        key=lambda o: (
            match_rank(o.match_kind),
            o.price is None or o.price <= 0,
            o.price or Decimal("0"),
            o.site_name,
            o.title,
        )
    )
    return offers


async def run_search(
    article: str,
    region: str | None = None,
    vehicle: str | None = None,
    vehicle_type: str = "truck",
) -> SearchOutcome:
    started = time.monotonic()
    sites = get_sites_config()
    region_name = region or ALL_RUSSIA
    types = {"salvage"} if vehicle_type == "salvage" else {vehicle_type, "both"}
    adapters = build_adapters(
        [
            s
            for s in sites.enabled_sites()
            if s.vehicle_type in types
            and site_in_region(s.region, region_name)
        ]
    )
    requested_norm = normalize_article(article)
    keyword_mode = is_keyword_query(article)
    # Марку/модель не добавляем в поисковую фразу: магазины ищут точное совпадение,
    # и «шатун Scania R440» даёт 0. Машина работает только фильтром в _enrich_keywords.
    shop_query = article
    if keyword_mode:
        from .vehicles import VEHICLE_MAKES

        tokens = keyword_tokens(article)
        vehicle_words: set[str] = set()
        for word in tokens:
            word_lower = word.lower()
            if word_lower in VEHICLE_MAKES or any(word_lower == m.lower() for models in VEHICLE_MAKES.values() for m in models):
                vehicle_words.add(word_lower)
        if vehicle_words:
            cleaned_tokens = [w for w in tokens if w.lower() not in vehicle_words]
            if cleaned_tokens:
                shop_query = " ".join(cleaned_tokens)
                if not vehicle:
                    vehicle = " ".join(sorted(vehicle_words))
    results: list[SiteResult] = []

    async with HttpClient() as http:
        sem = asyncio.Semaphore(http.settings.max_concurrency)

        async def run_one(adapter) -> SiteResult:  # type: ignore[no-untyped-def]
            async with sem:
                site_started = time.monotonic()
                timeout = adapter.config.timeout
                try:
                    offers = await asyncio.wait_for(adapter.search(http, shop_query), timeout=timeout + 2)
                    return SiteResult(
                        site_key=adapter.key,
                        site_name=adapter.name,
                        region=adapter.config.region,
                        offers=offers,
                        elapsed_ms=int((time.monotonic() - site_started) * 1000),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("site %s failed: %s", adapter.key, exc)
                    return SiteResult(
                        site_key=adapter.key,
                        site_name=adapter.name,
                        region=adapter.config.region,
                        error=_friendly_error(exc, timeout),
                        elapsed_ms=int((time.monotonic() - site_started) * 1000),
                    )

        results = list(await asyncio.gather(*(run_one(adapter) for adapter in adapters)))

    all_offers: list[RawOffer] = []
    for result in results:
        all_offers.extend(result.offers)
    deduped = filter_by_vehicle_type(_dedupe(all_offers), "truck") if vehicle_type != "salvage" else _dedupe(all_offers)
    if keyword_mode:
        all_offers = _enrich_keywords(deduped, article, vehicle=vehicle)
    else:
        all_offers = _enrich(deduped, article)

    # Разложить обогащённые предложения обратно по сайтам, чтобы статусы были точными.
    by_site: dict[str, list[RawOffer]] = defaultdict(list)
    for offer in all_offers:
        by_site[offer.site_key].append(offer)
    for result in results:
        result.offers = by_site.get(result.site_key, [])

    elapsed_ms = int((time.monotonic() - started) * 1000)
    outcome = SearchOutcome(
        article_input=article,
        article_norm=requested_norm,
        region=region_name,
        results=results,
        elapsed_ms=elapsed_ms,
    )
    return outcome


