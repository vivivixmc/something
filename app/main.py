from __future__ import annotations

import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlparse

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, select

from .catalog import MANUFACTURERS, PART_CATEGORIES, REGIONS, category_phrase
from .config import BASE_DIR, get_settings, get_sites_config
from .db import SessionLocal, ensure_db, init_db
from .models import Offer as OfferModel
from .models import Order as OrderModel
from .models import SearchRun
from .normalize import calc_admin_profit, calc_client_price, clean_article, normalize_article
from .pipeline import (
    create_order,
    get_admin_stats,
    get_history,
    get_orders,
    get_recent_searches,
    is_keyword_query,
    keyword_tokens,
    run_search,
    update_order_status,
)
from .schemas import RawOffer, SearchOutcome
from .vehicles import VEHICLE_MAKES
from .vin import decode_vin, is_vin

WEB_DIR = BASE_DIR / "app" / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))

ORDER_STATUS_LABELS: dict[str, str] = {
    "new": "Новый заказ",
    "in_progress": "В работе",
    "ordered": "Заказан у поставщика",
    "done": "Выполнен",
    "cancelled": "Отменён",
}


def _rub(value: Decimal | float | int | None) -> str:
    if value is None:
        return "—"
    try:
        number = Decimal(str(value))
    except Exception:  # noqa: BLE001
        return "—"
    if number <= 0:
        return "по запросу"
    text = f"{number:,.2f}".replace(",", " ").replace(".", ",")
    if text.endswith(",00"):
        text = text[:-3]
    return f"{text} ₽"


def _client_rub(value: Decimal | float | int | None) -> str:
    markup = get_settings().markup_percent
    return _rub(calc_client_price(value, markup))


def _safe_url(value: str | None) -> str:
    if not value:
        return "#"
    parsed = urlparse(value)
    if parsed.scheme in {"http", "https"}:
        return value
    return "#"


def _dt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.strftime("%d.%m.%Y %H:%M")


def _status_label(value: str | None) -> str:
    return ORDER_STATUS_LABELS.get(value or "new", value or "Новый")


templates.env.filters["rub"] = _rub
templates.env.filters["client_rub"] = _client_rub
templates.env.filters["safe_url"] = _safe_url
templates.env.filters["dt"] = _dt
templates.env.filters["status_label"] = _status_label


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Сравнение цен и заказ запчастей", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")


def _base_context(request: Request) -> dict:
    stats = get_admin_stats()
    return {
        "request": request,
        "region": get_sites_config().region,
        "sites": get_sites_config().enabled_sites(),
        "markup_percent": get_settings().markup_percent,
        "admin_stats": stats,
        "vehicle_makes": VEHICLE_MAKES,
    }


def _build_client_variants(offers: list[RawOffer], best: RawOffer | None) -> list[RawOffer]:
    """Группирует предложения по модификации/бренду, оставляя ровно ОДНУ лучшую цену (+10%) без названия магазина."""
    seen: set[tuple[str, str]] = set()
    if best is not None:
        seen.add((normalize_article(best.article), (best.brand or "").strip().lower()))
    variants: list[RawOffer] = []
    for offer in offers:
        if offer.price is None or offer.price <= 0:
            continue
        key = (normalize_article(offer.article), (offer.brand or "").strip().lower())
        if key in seen:
            continue
        seen.add(key)
        variants.append(offer)
    return variants[:6]


def _query_too_short(query: str) -> bool:
    """Артикулу нужно минимум 5 значимых символов, ключевым словам — хотя бы одно слово."""
    cleaned = clean_article(query)
    if is_keyword_query(cleaned):
        return not keyword_tokens(cleaned)
    return len(normalize_article(cleaned)) < 5


def _median_price(offers: list[RawOffer]) -> Decimal | None:
    prices = sorted(o.price for o in offers if o.price is not None and o.price > 0)
    if not prices:
        return None
    mid = len(prices) // 2
    if len(prices) % 2:
        return prices[mid]
    return ((prices[mid - 1] + prices[mid]) / 2).quantize(Decimal("0.01"))


def _buyer_choices(offers: list[RawOffer]) -> list[RawOffer]:
    """Уникальные позиции для выбора покупателем: по одной (самой дешёвой) на артикул/название."""
    seen: set[str] = set()
    choices: list[RawOffer] = []
    for offer in offers:
        if offer.price is None or offer.price <= 0:
            continue
        key = normalize_article(offer.article) or offer.title.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        choices.append(offer)
    return choices


def _outcome_context(outcome: SearchOutcome) -> dict:
    offers = outcome.offers
    priced = [o for o in offers if o.price is not None and o.price > 0]
    exact_priced = [o for o in priced if o.match_kind == "exact"]
    best = min(exact_priced or priced, key=lambda o: o.price) if (exact_priced or priced) else None
    median = _median_price(priced)
    client_median = calc_client_price(median, get_settings().markup_percent) if median else None
    exact = sum(1 for o in offers if o.match_kind == "exact")
    variants = sum(1 for o in offers if o.match_kind == "variant")
    analogs = sum(1 for o in offers if o.match_kind == "analog")
    related = sum(1 for o in offers if o.match_kind == "related")
    site_stats = sorted(
        outcome.results,
        key=lambda r: (r.error is not None, r.min_price is None, r.min_price or Decimal("0")),
    )
    return {
        "outcome": outcome,
        "offers": offers,
        "is_keyword": is_keyword_query(outcome.article_input),
        "priced_count": len(priced),
        "best_offer": best,
        "median_price": median,
        "client_median_price": client_median,
        "client_variants": _build_client_variants(offers, best),
        "buyer_choices": _buyer_choices(offers),
        "exact_count": exact,
        "variant_count": variants,
        "analog_count": analogs,
        "related_count": related,
        "site_stats": site_stats,
        "errors": [r for r in outcome.results if r.error],
    }


def _vehicle_select_data(vin_info) -> dict[str, list[str]]:
    """Справочник марок/моделей для селектов; распознанная по VIN модель добавляется, если её нет."""
    vehicle_makes = {name: list(models) for name, models in VEHICLE_MAKES.items()}
    if vin_info and vin_info.make:
        models = vehicle_makes.setdefault(vin_info.make, [])
        if vin_info.model and vin_info.model not in models:
            models.insert(0, vin_info.model)
    return vehicle_makes


@app.get("/", response_class=HTMLResponse)
async def index(
    request: Request,
    article: str = "",
    error: str = "",
    order_created: int | None = None,
    make: str = "",
    model: str = "",
    vin: str = "",
):
    ensure_db()
    created_order: OrderModel | None = None
    if order_created is not None:
        with SessionLocal() as db:
            created_order = db.get(OrderModel, order_created)
    vin_value = (vin or "").strip().upper()
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        make = vin_info.make
        model = vin_info.model
    context = _base_context(request)
    context.update(
        {
            "article": article,
            "error": error,
            "recent": get_recent_searches(),
            "created_order": created_order,
            "make": make,
            "model": model,
            "vin": vin_value,
            "vin_info": vin_info,
            "vehicle_makes": _vehicle_select_data(vin_info),
            "regions": REGIONS,
        }
    )
    return templates.TemplateResponse(request, "index.html", context)


@app.get("/catalog", response_class=HTMLResponse)
async def catalog(
    request: Request,
    make: str = "",
    model: str = "",
    category: str = "",
    manufacturer: str = "",
    region: str = "",
    vin: str = "",
):
    vin_value = (vin or "").strip().upper()
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        make = vin_info.make
        model = vin_info.model
    context = _base_context(request)
    context.update(
        {
            "make": make,
            "model": model,
            "category": category,
            "manufacturer": manufacturer,
            "region_name": region,
            "vin": vin_value,
            "vin_info": vin_info,
            "vehicle_makes": _vehicle_select_data(vin_info),
            "part_categories": PART_CATEGORIES,
            "regions": REGIONS,
            "manufacturers": MANUFACTURERS,
        }
    )
    phrase = category_phrase(category)
    # В поисковую строку магазинов уходит категория и производитель детали.
    # Модель машины не добавляем: магазины ищут точное совпадение и «Scania R440» в названиях почти нет.
    query = " ".join(part for part in (phrase, manufacturer.strip()) if part)
    vehicle = f"{make} {model}".strip() or None
    if not query and vin_info and vehicle:
        # По VIN без категории: ищем всё по машине, приоритет у точной модели.
        query = make or vehicle
    if query:
        outcome = await run_search(query, region or None, vehicle)
        context.update(_outcome_context(outcome))
        context["article"] = query
    return templates.TemplateResponse(request, "catalog.html", context)


@app.post("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    article: str = Form(""),
    region: str = Form(""),
    vehicle_make: str = Form(""),
    vehicle_model: str = Form(""),
    category: str = Form(""),
    vin: str = Form(""),
    partial: int = Query(0),
):
    cleaned = clean_article(article)
    vin_value = (vin or "").strip().upper()
    if not vin_value and is_vin(cleaned):
        vin_value = cleaned.upper()
        cleaned = ""
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        vehicle_make = vin_info.make
        vehicle_model = vin_info.model
    phrase = category_phrase(category)
    query = f"{cleaned} {phrase}".strip() if phrase else cleaned
    if not query and vin_info:
        return RedirectResponse(f"/catalog?vin={vin_value}", status_code=303)
    if _query_too_short(query):
        message = "Введите артикул, OEM-номер или ключевые слова (например, «тормозные колодки»)."
        if partial:
            context = _base_context(request)
            context.update({"error": message, "article": article})
            return templates.TemplateResponse(request, "_error.html", context)
        return RedirectResponse(f"/?article={cleaned}&error={message}", status_code=303)

    vehicle = " ".join(part for part in (vehicle_make, vehicle_model) if part).strip()
    outcome = await run_search(query, region or None, vehicle or None)
    context = _base_context(request)
    context.update(_outcome_context(outcome))
    context["article"] = query

    if partial:
        return templates.TemplateResponse(request, "_results.html", context)
    context["recent"] = get_recent_searches()
    return templates.TemplateResponse(request, "index.html", context)


@app.post("/order", response_class=HTMLResponse)
async def place_order(
    request: Request,
    customer_name: str = Form(...),
    customer_phone: str = Form(...),
    customer_comment: str = Form(""),
    quantity: int = Form(1),
    offer_id: int | None = Form(None),
    run_id: int | None = Form(None),
    article: str = Form(""),
    price_mode: str = Form("median"),
    partial: int = Query(0),
):
    try:
        order = create_order(
            customer_name=customer_name,
            customer_phone=customer_phone,
            customer_comment=customer_comment,
            quantity=quantity,
            offer_id=offer_id,
            run_id=run_id,
            article=article,
            markup_percent=get_settings().markup_percent,
            price_mode=price_mode,
        )
    except ValueError as exc:
        if partial:
            context = _base_context(request)
            context.update({"error": str(exc), "article": article})
            return templates.TemplateResponse(request, "_error.html", context)
        return RedirectResponse(f"/?article={article}&error={exc}", status_code=303)

    if partial:
        context = _base_context(request)
        context["created_order"] = order
        return templates.TemplateResponse(request, "_order_success.html", context)
    return RedirectResponse(f"/?order_created={order.id}", status_code=303)


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    status: str = "all",
    article: str = "",
):
    orders = get_orders(limit=100, status=status)
    context = _base_context(request)
    context.update(
        {
            "orders": orders,
            "current_status": status,
            "article": article,
            "status_labels": ORDER_STATUS_LABELS,
        }
    )
    if article and len(normalize_article(clean_article(article))) >= 5:
        outcome = await run_search(clean_article(article))
        context.update(_outcome_context(outcome))
    return templates.TemplateResponse(request, "admin.html", context)


@app.post("/admin/search", response_class=HTMLResponse)
async def admin_search(
    request: Request,
    article: str = Form(""),
    region: str = Form(""),
    vehicle_make: str = Form(""),
    vehicle_model: str = Form(""),
    vin: str = Form(""),
    partial: int = Query(0),
):
    cleaned = clean_article(article)
    vin_value = (vin or "").strip().upper()
    if not vin_value and is_vin(cleaned):
        vin_value = cleaned.upper()
        cleaned = ""
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        vehicle_make = vin_info.make
        vehicle_model = vin_info.model
    if not cleaned and vin_info:
        return RedirectResponse(f"/?vin={vin_value}", status_code=303)
    if _query_too_short(cleaned):
        message = "Введите артикул, OEM-номер или ключевые слова (например, «тормозные колодки»)."
        if partial:
            context = _base_context(request)
            context.update({"error": message, "article": article})
            return templates.TemplateResponse(request, "_error.html", context)
        return RedirectResponse(f"/admin?error={message}", status_code=303)

    vehicle = " ".join(part for part in (vehicle_make, vehicle_model) if part).strip()
    outcome = await run_search(cleaned, region or None, vehicle or None)
    context = _base_context(request)
    context.update(_outcome_context(outcome))
    context["article"] = cleaned
    if partial:
        return templates.TemplateResponse(request, "_admin_results.html", context)
    context["orders"] = get_orders(limit=100, status="all")
    context["current_status"] = "all"
    context["status_labels"] = ORDER_STATUS_LABELS
    return templates.TemplateResponse(request, "admin.html", context)


@app.post("/admin/orders/{order_id}/status")
async def admin_update_order_status(
    order_id: int,
    status: str = Form(...),
    redirect_status: str = Form("all"),
):
    order = update_order_status(order_id, status)
    if order is None:
        raise HTTPException(status_code=404, detail="Заказ не найден")
    return RedirectResponse(f"/admin?status={redirect_status}#order-{order_id}", status_code=303)


@app.get("/history/{article_norm}", response_class=HTMLResponse)
async def history(request: Request, article_norm: str):
    norm = normalize_article(article_norm)
    if not norm:
        raise HTTPException(status_code=404)
    with SessionLocal() as db:
        latest = db.scalars(
            select(SearchRun)
            .where(SearchRun.article_norm == norm)
            .order_by(SearchRun.created_at.desc())
            .limit(1)
        ).first()
    snapshots = get_history(norm)
    groups: dict[str, list] = {}
    for snap in reversed(snapshots):
        groups.setdefault(snap.site_name, []).append(snap)
    context = _base_context(request)
    context.update(
        {
            "article_norm": norm,
            "article_input": latest.article_input if latest else article_norm,
            "latest": latest,
            "groups": groups,
            "snapshots": snapshots,
        }
    )
    return templates.TemplateResponse(request, "history.html", context)


@app.get("/export.csv")
async def export_csv(article: str = "", run_id: int | None = None):
    norm = normalize_article(article)
    with SessionLocal() as db:
        if run_id is not None:
            run = db.get(SearchRun, run_id)
        elif norm:
            run = db.scalars(
                select(SearchRun)
                .where(SearchRun.article_norm == norm)
                .order_by(SearchRun.created_at.desc())
                .limit(1)
            ).first()
        else:
            run = None
        if run is None:
            raise HTTPException(status_code=404, detail="Поиск не найден")
        offers = list(
            db.scalars(
                select(OfferModel)
                .where(OfferModel.run_id == run.id)
                .order_by(
                    case(
                        (OfferModel.match_kind == "exact", 0),
                        (OfferModel.match_kind == "variant", 1),
                        (OfferModel.match_kind == "analog", 2),
                        else_=3,
                    ),
                    case((OfferModel.price.is_(None) | (OfferModel.price <= 0), 1), else_=0),
                    OfferModel.price.asc(),
                )
            ).all()
        )

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";")
    writer.writerow(
        [
            "Магазин",
            "Цена поставщика, ₽",
            "Цена клиента (+10%), ₽",
            "Заработок админа (+10%), ₽",
            "Артикул",
            "Название",
            "Бренд",
            "Наличие",
            "Доставка",
            "Совпадение",
            "Ссылка на поставщика",
            "Запрос",
            "Дата",
        ]
    )
    markup = get_settings().markup_percent
    for offer in offers:
        has_price = offer.price is not None and offer.price > 0
        c_price = calc_client_price(offer.price, markup) if has_price else None
        profit = calc_admin_profit(offer.price, c_price, markup_percent=markup) if has_price else None
        writer.writerow(
            [
                offer.site_name,
                str(offer.price).replace(".", ",") if has_price else "по запросу",
                str(c_price).replace(".", ",") if c_price is not None else "по запросу",
                str(profit).replace(".", ",") if profit is not None else "0,00",
                offer.article,
                offer.title,
                offer.brand or "",
                offer.availability or "",
                offer.delivery or "",
                offer.match_kind,
                offer.url,
                run.article_input,
                _dt(run.created_at),
            ]
        )
    data = "\ufeff" + output.getvalue()
    filename = f"offers_{norm or run.id}.csv"
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/search")
async def api_search(article: str, vehicle: str = ""):
    cleaned = clean_article(article)
    if _query_too_short(cleaned):
        raise HTTPException(status_code=422, detail="Слишком короткий запрос")
    outcome = await run_search(cleaned, None, vehicle or None)
    priced = [o for o in outcome.offers if o.price is not None and o.price > 0]
    exact_priced = [o for o in priced if o.match_kind == "exact"]
    best = min(exact_priced or priced, key=lambda o: o.price) if (exact_priced or priced) else None
    return JSONResponse(
        {
            "article": cleaned,
            "article_norm": outcome.article_norm,
            "region": outcome.region,
            "run_id": outcome.run_id,
            "elapsed_ms": outcome.elapsed_ms,
            "client_offer": (
                {
                    "offer_id": best.offer_id,
                    "title": best.title,
                    "article": best.article,
                    "brand": best.brand,
                    "availability": best.availability,
                    "client_price": float(best.client_price) if best.client_price is not None else None,
                    "currency": best.currency,
                }
                if best
                else None
            ),
            "sites": [
                {
                    "key": r.site_key,
                    "name": r.site_name,
                    "region": r.region,
                    "ok": r.ok,
                    "error": r.error,
                    "elapsed_ms": r.elapsed_ms,
                    "offers": len(r.offers),
                }
                for r in outcome.results
            ],
            "offers": [
                {
                    "offer_id": o.offer_id,
                    "site": o.site_name,
                    "site_key": o.site_key,
                    "title": o.title,
                    "article": o.article,
                    "price": float(o.price) if (o.price is not None and o.price > 0) else None,
                    "client_price": float(o.client_price) if o.client_price is not None else None,
                    "admin_profit": float(o.admin_profit) if (o.price is not None and o.price > 0) else 0.0,
                    "currency": o.currency,
                    "url": o.url,
                    "brand": o.brand,
                    "availability": o.availability,
                    "delivery": o.delivery,
                    "match": o.match_kind,
                    "match_score": o.match_score,
                }
                for o in outcome.offers
            ],
        }
    )


@app.get("/api/orders")
async def api_orders(status: str = "all"):
    orders = get_orders(limit=100, status=status)
    return {
        "stats": {
            k: (float(v) if isinstance(v, Decimal) else v)
            for k, v in get_admin_stats().items()
        },
        "orders": [
            {
                "id": o.id,
                "status": o.status,
                "status_label": _status_label(o.status),
                "customer_name": o.customer_name,
                "customer_phone": o.customer_phone,
                "customer_comment": o.customer_comment,
                "region": o.region,
                "quantity": o.quantity,
                "article_requested": o.article_requested,
                "article_found": o.article_found,
                "title": o.title,
                "brand": o.brand,
                "site_key": o.site_key,
                "site_name": o.site_name,
                "supplier_url": o.supplier_url,
                "supplier_price": float(o.supplier_price),
                "client_price": float(o.client_price),
                "total_supplier_price": float(o.total_supplier_price),
                "total_client_price": float(o.total_client_price),
                "admin_profit": float(o.admin_profit),
                "created_at": o.created_at.isoformat(),
            }
            for o in orders
        ],
    }


@app.get("/api/history")
async def api_history(article: str):
    norm = normalize_article(article)
    if not norm:
        raise HTTPException(status_code=422, detail="Пустой артикул")
    snapshots = get_history(norm)
    return {
        "article_norm": norm,
        "points": [
            {
                "site": s.site_name,
                "site_key": s.site_key,
                "price": float(s.price),
                "created_at": s.created_at.isoformat(),
            }
            for s in snapshots
        ],
    }


@app.get("/health")
async def health():
    return {"ok": True, "sites": len(get_sites_config().enabled_sites())}
