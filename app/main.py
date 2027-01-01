from __future__ import annotations

from urllib.parse import urlparse

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .catalog import CAR_CATEGORIES, MANUFACTURERS, PART_CATEGORIES, REGIONS, category_phrase
from .config import BASE_DIR, get_sites_config
from .normalize import clean_article, normalize_article
from .pipeline import is_keyword_query, keyword_tokens, run_search
from .schemas import RawOffer, SearchOutcome
from .vehicles import CAR_MAKES, VEHICLE_ALIASES, VEHICLE_MAKES
from .vin import decode_vin, is_vin

WEB_DIR = BASE_DIR / "app" / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def _rub(value) -> str:
    if value is None:
        return "—"
    try:
        from decimal import Decimal
        number = Decimal(str(value))
    except Exception:  # noqa: BLE001
        return "—"
    if number <= 0:
        return "по запросу"
    text = f"{number:,.2f}".replace(",", " ").replace(".", ",")
    if text.endswith(",00"):
        text = text[:-3]
    return f"{text} ₽"


def _safe_url(value: str | None) -> str:
    if not value:
        return "#"
    parsed = urlparse(value)
    return value if parsed.scheme in {"http", "https"} else "#"


templates.env.filters["safe_url"] = _safe_url
templates.env.filters["rub"] = _rub

app = FastAPI(title="Подбор запчастей — грузовые и легковые")
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")


def _context(request: Request, vehicle_type: str) -> dict:
    return {
        "request": request,
        "vehicle_type": vehicle_type,
        "sites": get_sites_config().enabled_sites(vehicle_type),
        "vehicle_makes": VEHICLE_MAKES if vehicle_type in {"truck", "salvage"} else CAR_MAKES,
        "part_categories": PART_CATEGORIES if vehicle_type in {"truck", "salvage"} else CAR_CATEGORIES,
        "regions": REGIONS,
        "manufacturers": MANUFACTURERS,
    }


def _query_too_short(query: str) -> bool:
    cleaned = clean_article(query)
    if is_keyword_query(cleaned):
        return not keyword_tokens(cleaned)
    return len(normalize_article(cleaned)) < 3


def _vehicle_select_data(vehicle_type: str, vin_info) -> dict[str, list[str]]:
    makes = {name: list(models) for name, models in (VEHICLE_MAKES if vehicle_type == "truck" else CAR_MAKES).items()}
    if vin_info and vin_info.make:
        models = makes.setdefault(vin_info.make, [])
        if vin_info.model and vin_info.model not in models:
            models.insert(0, vin_info.model)
    return makes


def _outcome_context(outcome: SearchOutcome, vehicle_type: str) -> dict:
    offers = outcome.offers
    return {
        "outcome": outcome,
        "offers": offers,
        "choices": _unique_choices(offers),
        "is_keyword": is_keyword_query(outcome.article_input),
        "exact_count": sum(1 for o in offers if o.match_kind == "exact"),
        "variant_count": sum(1 for o in offers if o.match_kind == "variant"),
        "analog_count": sum(1 for o in offers if o.match_kind == "analog"),
        "related_count": sum(1 for o in offers if o.match_kind == "related"),
        "site_stats": sorted(outcome.results, key=lambda r: (r.error is not None, -len(r.offers))),
        "errors": [r for r in outcome.results if r.error],
        "vehicle_type": vehicle_type,
    }


def _unique_choices(offers: list[RawOffer]) -> list[RawOffer]:
    seen: set[str] = set()
    choices: list[RawOffer] = []
    for offer in offers:
        key = normalize_article(offer.article) or offer.title.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        choices.append(offer)
    return choices


@app.get("/", response_class=HTMLResponse)
async def root():
    return RedirectResponse("/trucks", status_code=303)


@app.get("/trucks", response_class=HTMLResponse)
async def trucks(
    request: Request,
    article: str = "",
    error: str = "",
    make: str = "",
    model: str = "",
    vin: str = "",
):
    return await page(request, "truck", article, error, make, model, vin)


@app.get("/cars", response_class=HTMLResponse)
async def cars(
    request: Request,
    article: str = "",
    error: str = "",
    make: str = "",
    model: str = "",
    vin: str = "",
):
    return await page(request, "car", article, error, make, model, vin)


@app.get("/salvage", response_class=HTMLResponse)
async def salvage(
    request: Request,
    article: str = "",
    error: str = "",
    make: str = "",
    model: str = "",
    vin: str = "",
):
    return await page(request, "salvage", article, error, make, model, vin)


async def page(request: Request, vehicle_type: str, article: str, error: str, make: str, model: str, vin: str):
    vin_value = (vin or "").strip().upper()
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        make = vin_info.make
        model = vin_info.model
    context = _context(request, vehicle_type)
    context.update(
        {
            "article": article,
            "error": error,
            "make": make,
            "model": model,
            "vin": vin_value,
            "vin_info": vin_info,
            "vehicle_makes": _vehicle_select_data(vehicle_type, vin_info),
        }
    )
    return templates.TemplateResponse(request, "index.html", context)


@app.post("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    article: str = Form(""),
    q: str = Form(""),
    region: str = Form(""),
    vehicle_make: str = Form(""),
    vehicle_model: str = Form(""),
    category: str = Form(""),
    manufacturer: str = Form(""),
    vin: str = Form(""),
    vehicle_type: str = Form("truck"),
    partial: int = Query(0),
):
    if vehicle_type not in {"truck", "car", "salvage"}:
        vehicle_type = "truck"
    cleaned = clean_article(article or q)
    vin_value = (vin or "").strip().upper()
    if not vin_value and is_vin(cleaned):
        vin_value = cleaned.upper()
        cleaned = ""
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        vehicle_make = vin_info.make
        vehicle_model = vin_info.model

    categories = PART_CATEGORIES if vehicle_type == "truck" else CAR_CATEGORIES
    phrase = category_phrase(category, categories)
    query = " ".join(part for part in (cleaned, phrase, manufacturer.strip()) if part)
    if not query and vin_info:
        return RedirectResponse(f"/{ 'trucks' if vehicle_type == 'truck' else 'cars' }?vin={vin_value}", status_code=303)
    if _query_too_short(query):
        message = "Введите артикул, OEM-номер или ключевые слова (например, «тормозные колодки»)."
        if partial:
            return templates.TemplateResponse(
                request, "_error.html", {**_context(request, vehicle_type), "error": message}, status_code=200
            )
        prefix = "/trucks" if vehicle_type == "truck" else ("/cars" if vehicle_type == "car" else "/salvage")
        return RedirectResponse(f"{prefix}?article={cleaned}&error={message}", status_code=303)

    vehicle = " ".join(part for part in (vehicle_make, vehicle_model) if part).strip()
    outcome = await run_search(query, region or None, vehicle or None, vehicle_type=vehicle_type)
    context = _context(request, vehicle_type)
    context.update(_outcome_context(outcome, vehicle_type))
    context["article"] = query
    return templates.TemplateResponse(request, "_results.html" if partial else "index.html", context)


@app.get("/api/search")
async def api_search(
    article: str,
    region: str = "",
    vehicle: str = "",
    vehicle_type: str = "truck",
):
    if vehicle_type not in {"truck", "car", "salvage"}:
        vehicle_type = "truck"
    cleaned = clean_article(article)
    if _query_too_short(cleaned):
        raise HTTPException(status_code=422, detail="Слишком короткий запрос")
    outcome = await run_search(cleaned, region or None, vehicle or None, vehicle_type=vehicle_type)
    return JSONResponse(
        {
            "article": cleaned,
            "article_norm": outcome.article_norm,
            "region": outcome.region,
            "vehicle_type": vehicle_type,
            "elapsed_ms": outcome.elapsed_ms,
            "sites": [
                {
                    "key": r.site_key,
                    "name": r.site_name,
                    "region": r.region,
                    "ok": r.ok,
                    "error": r.error,
                    "offers": len(r.offers),
                }
                for r in outcome.results
            ],
            "offers": [
                {
                    "site": o.site_name,
                    "site_key": o.site_key,
                    "title": o.title,
                    "article": o.article,
                    "brand": o.brand,
                    "price": float(o.price) if o.price else None,
                    "availability": o.availability,
                    "delivery": o.delivery,
                    "url": o.url,
                    "match": o.match_kind,
                    "match_score": o.match_score,
                }
                for o in outcome.offers
            ],
        }
    )


@app.get("/health")
async def health():
    return {
        "ok": True,
        "trucks": len(get_sites_config().enabled_sites("truck")),
        "cars": len(get_sites_config().enabled_sites("car")),
        "salvage": len(get_sites_config().enabled_sites("salvage")),
    }
