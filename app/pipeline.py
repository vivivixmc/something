from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select

from .adapters.registry import build_adapters
from .config import get_sites_config
from .db import SessionLocal, ensure_db, session_scope
from .http_client import HttpClient
from .matching import best_article, looks_like_article, match_article, match_rank
from .models import Offer as OfferModel
from .models import Order as OrderModel
from .models import PriceSnapshot, SearchRun
from .normalize import calc_admin_profit, calc_client_price, clean_article, normalize_article, normalize_text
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
    kept.sort(key=lambda o: (o.price is None or o.price <= 0, o.price or Decimal("0"), o.site_name))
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
        )
    )
    return offers


async def run_search(article: str, region: str | None = None, vehicle: str | None = None) -> SearchOutcome:
    started = time.monotonic()
    sites = get_sites_config()
    region_name = region or ALL_RUSSIA
    adapters = build_adapters([s for s in sites.enabled_sites() if site_in_region(s.region, region_name)])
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
    deduped = _dedupe(all_offers)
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
    outcome.run_id = _persist(outcome)
    return outcome


def _persist(outcome: SearchOutcome) -> int | None:
    try:
        ensure_db()
        with session_scope() as db:
            run = SearchRun(
                article_input=outcome.article_input,
                article_norm=outcome.article_norm,
                region=outcome.region,
                duration_ms=outcome.elapsed_ms,
                offers_count=len(outcome.offers),
                sites_ok=outcome.sites_ok,
                sites_failed=outcome.sites_failed,
            )
            db.add(run)
            db.flush()

            persisted_offers: list[tuple[RawOffer, OfferModel]] = []
            for offer in outcome.offers:
                model = OfferModel(
                    run_id=run.id,
                    site_key=offer.site_key,
                    site_name=offer.site_name,
                    title=offer.title,
                    article=offer.article,
                    article_norm=normalize_article(offer.article),
                    price=offer.price,
                    currency=offer.currency,
                    url=offer.url,
                    brand=offer.brand,
                    availability=offer.availability,
                    delivery=offer.delivery,
                    match_kind=offer.match_kind,
                    match_score=offer.match_score,
                    raw_json=json.dumps(offer.raw, ensure_ascii=False),
                )
                db.add(model)
                persisted_offers.append((offer, model))

            min_by_site: dict[str, RawOffer] = {}
            for offer in outcome.offers:
                if offer.price is None or offer.price <= 0:
                    continue
                current = min_by_site.get(offer.site_key)
                if current is None or current.price is None or offer.price < current.price:
                    min_by_site[offer.site_key] = offer
            for offer in min_by_site.values():
                db.add(
                    PriceSnapshot(
                        article_norm=outcome.article_norm,
                        site_key=offer.site_key,
                        site_name=offer.site_name,
                        price=offer.price,
                    )
                )
            db.flush()
            for raw_offer, model in persisted_offers:
                raw_offer.offer_id = model.id
            return run.id
    except Exception:  # noqa: BLE001
        logger.exception("failed to persist search")
        return None


def get_history(article_norm: str, limit: int = 200) -> list[PriceSnapshot]:
    with SessionLocal() as db:
        stmt = (
            select(PriceSnapshot)
            .where(PriceSnapshot.article_norm == article_norm)
            .order_by(PriceSnapshot.created_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt).all())


def get_recent_searches(limit: int = 12) -> list[SearchRun]:
    ensure_db()
    with SessionLocal() as db:
        stmt = select(SearchRun).order_by(SearchRun.created_at.desc()).limit(limit)
        return list(db.scalars(stmt).all())


def create_order(
    *,
    customer_name: str,
    customer_phone: str,
    customer_comment: str = "",
    quantity: int = 1,
    offer_id: int | None = None,
    run_id: int | None = None,
    article: str = "",
    markup_percent: int = 10,
    price_mode: str = "median",
) -> OrderModel:
    """Создаёт заказ покупателя с наценкой +10% и привязывает поставщика и прямую ссылку."""
    ensure_db()
    qty = max(1, int(quantity or 1))
    with session_scope() as db:
        chosen_offer: OfferModel | None = None
        run: SearchRun | None = None

        if offer_id is not None:
            chosen_offer = db.get(OfferModel, offer_id)
            if chosen_offer is not None and run_id is None:
                run_id = chosen_offer.run_id

        if run_id is not None:
            run = db.get(SearchRun, run_id)

        all_run_offers: list[OfferModel] = []
        if run_id is not None:
            all_run_offers = list(
                db.scalars(
                    select(OfferModel)
                    .where(OfferModel.run_id == run_id)
                    .order_by(OfferModel.price.is_(None), OfferModel.price.asc())
                ).all()
            )
            priced_offers = [o for o in all_run_offers if o.price is not None and o.price > 0]
            exact_priced = [o for o in priced_offers if o.match_kind == "exact"]
            if chosen_offer is None and (exact_priced or priced_offers):
                chosen_offer = min(exact_priced or priced_offers, key=lambda o: o.price)

        if chosen_offer is None:
            raise ValueError("Предложение для заказа не найдено")

        supplier_price = Decimal(str(chosen_offer.price or "0")).quantize(Decimal("0.01"))
        price_base = supplier_price
        if price_mode != "offer" and run_id is not None and priced_offers:
            prices = sorted(o.price for o in priced_offers)
            mid = len(prices) // 2
            median = prices[mid] if len(prices) % 2 else (prices[mid - 1] + prices[mid]) / 2
            price_base = Decimal(str(median)).quantize(Decimal("0.01"))
        client_price = calc_client_price(price_base, markup_percent) or Decimal("0.00")
        total_supplier = (supplier_price * Decimal(qty)).quantize(Decimal("0.01"))
        total_client = (client_price * Decimal(qty)).quantize(Decimal("0.01"))
        profit = calc_admin_profit(supplier_price, client_price, quantity=qty, markup_percent=markup_percent)

        alternatives = []
        for alt in all_run_offers:
            if alt.id == chosen_offer.id or alt.price is None or alt.price <= 0:
                continue
            alternatives.append(
                {
                    "offer_id": alt.id,
                    "site_key": alt.site_key,
                    "site_name": alt.site_name,
                    "article": alt.article,
                    "title": alt.title,
                    "supplier_price": float(alt.price),
                    "client_price": float(calc_client_price(alt.price, markup_percent) or alt.price),
                    "url": alt.url,
                    "availability": alt.availability or "",
                }
            )
        alternatives.sort(key=lambda item: item["supplier_price"])

        order = OrderModel(
            run_id=run_id,
            offer_id=chosen_offer.id,
            status="new",
            customer_name=customer_name.strip() or "Покупатель",
            customer_phone=customer_phone.strip(),
            customer_comment=customer_comment.strip(),
            region=(run.region if run and run.region else get_sites_config().region.name),
            quantity=qty,
            article_requested=(run.article_input if run else article) or chosen_offer.article,
            article_found=chosen_offer.article,
            title=chosen_offer.title,
            brand=chosen_offer.brand,
            availability=chosen_offer.availability,
            site_key=chosen_offer.site_key,
            site_name=chosen_offer.site_name,
            supplier_url=chosen_offer.url,
            supplier_price=supplier_price,
            client_price=client_price,
            markup_percent=markup_percent,
            total_supplier_price=total_supplier,
            total_client_price=total_client,
            admin_profit=profit,
            alternatives_json=json.dumps(alternatives[:8], ensure_ascii=False),
        )
        db.add(order)
        db.flush()
        return order


def get_orders(limit: int = 100, status: str | None = None) -> list[OrderModel]:
    ensure_db()
    with SessionLocal() as db:
        stmt = select(OrderModel).order_by(OrderModel.created_at.desc()).limit(limit)
        if status and status != "all":
            stmt = stmt.where(OrderModel.status == status)
        return list(db.scalars(stmt).all())


def update_order_status(order_id: int, status: str) -> OrderModel | None:
    ensure_db()
    allowed = {"new", "in_progress", "ordered", "done", "cancelled"}
    if status not in allowed:
        raise ValueError(f"Недопустимый статус: {status}")
    with session_scope() as db:
        order = db.get(OrderModel, order_id)
        if order is None:
            return None
        order.status = status
        db.flush()
        return order


def get_admin_stats() -> dict:
    ensure_db()
    with SessionLocal() as db:
        orders = list(db.scalars(select(OrderModel)).all())
    active = [o for o in orders if o.status != "cancelled"]
    new_count = sum(1 for o in orders if o.status == "new")
    in_progress_count = sum(1 for o in orders if o.status in {"in_progress", "ordered"})
    done_count = sum(1 for o in orders if o.status == "done")
    total_revenue = sum((Decimal(str(o.total_client_price or 0)) for o in active), Decimal("0.00"))
    total_supplier = sum((Decimal(str(o.total_supplier_price or 0)) for o in active), Decimal("0.00"))
    total_profit = sum((Decimal(str(o.admin_profit or 0)) for o in active), Decimal("0.00"))
    return {
        "total_orders": len(orders),
        "new_orders": new_count,
        "in_progress_orders": in_progress_count,
        "done_orders": done_count,
        "total_revenue": total_revenue,
        "total_supplier": total_supplier,
        "total_profit": total_profit,
    }
