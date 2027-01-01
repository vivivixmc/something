from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict

from .adapters.registry import build_adapters
from .config import get_sites_config
from .http_client import HttpClient
from .matching import best_article, looks_like_article, match_article, match_rank
from .normalize import clean_article, normalize_article, normalize_text
from .schemas import RawOffer, SearchOutcome, SiteResult
from .vehicles import VEHICLE_ALIASES

logger = logging.getLogger(__name__)

MAKE_FILTER = "МАЗ"

_WORD_SPLIT_RE = re.compile(r"[^0-9A-Za-zА-Яа-яЁё]+")
_KEYWORD_STOP_WORDS = {"для", "или", "под", "при", "без", "шт", "штук", "новый", "новая", "новые"}
_PART_ALIASES: dict[str, list[str]] = {
    "турбина": ["турбокомпрессор", "ткр"],
    "турбокомпрессор": ["турбина", "ткр"],
    "ткр": ["турбина", "турбокомпрессор"],
}


def keyword_tokens(query: str) -> list[str]:
    return [
        token
        for token in _WORD_SPLIT_RE.split(normalize_text(query))
        if len(token) >= 3 and token not in _KEYWORD_STOP_WORDS
    ]


def is_keyword_query(query: str) -> bool:
    cleaned = clean_article(query)
    if not cleaned:
        return False
    if any(ch.isspace() for ch in cleaned):
        return True
    norm = normalize_article(cleaned)
    return bool(norm) and not any(ch.isdigit() for ch in norm)


def _part_variants(token: str) -> tuple[str, ...]:
    return (token, *_PART_ALIASES.get(token, []))


def _token_matches(token: str, haystack: str) -> bool:
    stem = token if len(token) <= 5 else token[:5]
    ending = r"(?![0-9a-zа-яё])" if len(token) <= 4 else ""
    return re.search(r"(?<![0-9a-zа-яё])" + re.escape(stem) + ending, haystack) is not None


def _part_token_matches(token: str, haystack: str) -> bool:
    return any(_token_matches(variant, haystack) for variant in _part_variants(token))


def _vehicle_token_matches(token: str, haystack: str) -> bool:
    variants = (token, *VEHICLE_ALIASES.get(token, []))
    return any(_token_matches(variant, haystack) for variant in variants)


def _head_token_match(tokens: list[str], haystack: str) -> bool:
    for token in tokens:
        for variant in _part_variants(token):
            stem = variant if len(variant) <= 5 else variant[:5]
            match = re.search(r"(?<![0-9a-zа-яё])" + re.escape(stem), haystack)
            if match and match.start() <= 2:
                return True
    return False


def _excludes_for(query: str) -> list[str]:
    from .catalog import PART_EXCLUDES

    normalized = normalize_text(query)
    best: list[str] = []
    best_len = 0
    for phrase, words in PART_EXCLUDES.items():
        key = normalize_text(phrase)
        if normalized.startswith(key) and len(key) > best_len:
            best, best_len = words, len(key)
    return best


def _dedupe(offers: list[RawOffer]) -> list[RawOffer]:
    best: dict[tuple[str, str], RawOffer] = {}
    for offer in offers:
        norm = normalize_article(offer.article) or normalize_article(
            best_article(offer.title, offer.url.replace("_", " "))
        )
        key = (offer.site_key, norm or offer.title.lower())
        previous = best.get(key)
        if previous is None:
            best[key] = offer
            continue
        prev_price = previous.price
        new_price = offer.price
        if new_price is not None and new_price > 0 and (prev_price is None or prev_price <= 0 or new_price < prev_price):
            best[key] = offer
        elif prev_price is None and new_price is not None:
            best[key] = offer
    return list(best.values())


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
    offers = [o for o in offers if o.match_kind in {"exact", "variant", "analog"}]
    offers.sort(
        key=lambda o: (
            match_rank(o.match_kind),
            o.price is None or o.price <= 0,
            o.price or 0,
            o.site_name,
        )
    )
    return offers


def _enrich_keywords(offers: list[RawOffer], query: str, vehicle: str | None = None) -> list[RawOffer]:
    tokens = keyword_tokens(query)
    vehicle_tokens = keyword_tokens(vehicle) if vehicle else []
    if not tokens:
        return offers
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

    half = max(1, (len(tokens) + 1) // 2)
    full = [item for item in candidates if item[1] >= len(tokens)]
    majority = [item for item in candidates if item[1] >= half]
    chosen = full or majority or candidates

    if vehicle_tokens:
        strict = [item for item in chosen if item[2] >= len(vehicle_tokens)]
        loose = [item for item in chosen if item[2] >= 1]
        # Для личного поиска по МАЗ:
        # предложения с маркой в названии идут первыми, но не отбрасываем остальные —
        # в каталогах применяемость МАЗ часто указана отдельным полем, а не в названии.
        chosen = sorted(
            chosen,
            key=lambda item: (-item[2], item[0].site_name, item[0].title),
        )

    head = [item for item in chosen if _head_token_match(tokens, item[3])]
    if head:
        chosen = head

    kept: list[RawOffer] = []
    for offer, matched, vehicle_matched, _haystack in chosen:
        offer.match_kind = "keyword"
        offer.match_score = int((matched + vehicle_matched) * 100 / (len(tokens) + len(vehicle_tokens)))
        offer.match_label = "по словам"
        kept.append(offer)
    kept.sort(key=lambda o: (o.price is None or o.price <= 0, o.price or 0, o.site_name))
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


async def run_search(article: str, vehicle: str | None = MAKE_FILTER) -> SearchOutcome:
    started = time.monotonic()
    sites = get_sites_config()
    adapters = build_adapters(sites.enabled_sites())
    keyword_mode = is_keyword_query(article)

    # Марку/модель не добавляем в поисковую фразу: магазины ищут точное совпадение.
    shop_query = article

    results: list[SiteResult] = []

    async with HttpClient() as http:
        sem = asyncio.Semaphore(http.settings.max_concurrency)

        async def run_one(adapter) -> SiteResult:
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
    deduped = _dedupe(all_offers)
    all_offers = _enrich_keywords(deduped, article, vehicle=vehicle) if keyword_mode else _enrich(deduped, article)

    by_site: dict[str, list[RawOffer]] = defaultdict(list)
    for offer in all_offers:
        by_site[offer.site_key].append(offer)
    for result in results:
        result.offers = by_site.get(result.site_key, [])

    return SearchOutcome(
        article_input=article,
        article_norm=normalize_article(article),
        region=vehicle or "",
        results=results,
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
