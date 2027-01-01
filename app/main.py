from __future__ import annotations

from urllib.parse import urlparse

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .catalog import MANUFACTURERS, PART_CATEGORIES, REGIONS, category_phrase
from .config import BASE_DIR, get_sites_config
from .normalize import clean_article, normalize_article
from .pipeline import is_keyword_query, keyword_tokens, run_search
from .schemas import RawOffer, SearchOutcome
from .vehicles import VEHICLE_MAKES
from .vin import decode_vin, is_vin

WEB_DIR = BASE_DIR / "app" / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def _safe_url(value: str | None) -> str:
    if not value:
        return "#"
    parsed = urlparse(value)
    return value if parsed.scheme in {"http", "https"} else "#"


templates.env.filters["safe_url"] = _safe_url

app = FastAPI(title="Подбор запчастей грузовых автомобилей")
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")


def _base_context(request: Request) -> dict:
    return {
        "request": request,
        "sites": get_sites_config().enabled_sites(),
        "vehicle_makes": VEHICLE_MAKES,
        "regions": REGIONS,
    }


def _query_too_short(query: str) -> bool:
    cleaned = clean_article(query)
    if is_keyword_query(cleaned):
        return not keyword_tokens(cleaned)
    return len(normalize_article(cleaned)) < 3


def _vehicle_select_data(vin_info) -> dict[str, list[str]]:
    vehicle_makes = {name: list(models) for name, models in VEHICLE_MAKES.items()}
    if vin_info and vin_info.make:
        models = vehicle_makes.setdefault(vin_info.make, [])
        if vin_info.model and vin_info.model not in models:
            models.insert(0, vin_info.model)
    return vehicle_makes


def _outcome_context(outcome: SearchOutcome) -> dict:
    offers = outcome.offers
    exact = sum(1 for o in offers if o.match_kind == "exact")
    variants = sum(1 for o in offers if o.match_kind == "variant")
    analogs = sum(1 for o in offers if o.match_kind == "analog")
    related = sum(1 for o in offers if o.match_kind == "related")
    return {
        "outcome": outcome,
        "offers": offers,
        "choices": _unique_choices(offers),
        "is_keyword": is_keyword_query(outcome.article_input),
        "exact_count": exact,
        "variant_count": variants,
        "analog_count": analogs,
        "related_count": related,
        "site_stats": sorted(outcome.results, key=lambda r: (r.error is not None, -len(r.offers))),
        "errors": [r for r in outcome.results if r.error],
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
async def index(
    request: Request,
    article: str = "",
    error: str = "",
    make: str = "",
    model: str = "",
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
            "article": article,
            "error": error,
            "make": make,
            "model": model,
            "vin": vin_value,
            "vin_info": vin_info,
            "vehicle_makes": _vehicle_select_data(vin_info),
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
            "manufacturers": MANUFACTURERS,
        }
    )
    phrase = category_phrase(category)
    query = " ".join(part for part in (phrase, manufacturer.strip()) if part)
    vehicle = f"{make} {model}".strip() or None
    if not query and vin_info and vehicle:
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
    q: str = Form(""),
    region: str = Form(""),
    vehicle_make: str = Form(""),
    vehicle_model: str = Form(""),
    vin: str = Form(""),
    partial: int = Query(0),
):
    cleaned = clean_article(article or q)
    vin_value = (vin or "").strip().upper()
    if not vin_value and is_vin(cleaned):
        vin_value = cleaned.upper()
        cleaned = ""
    vin_info = decode_vin(vin_value) if is_vin(vin_value) else None
    if vin_info and vin_info.make:
        vehicle_make = vin_info.make
        vehicle_model = vin_info.model
    if not cleaned and vin_info:
        return RedirectResponse(f"/catalog?vin={vin_value}", status_code=303)
    if _query_too_short(cleaned):
        message = "Введите артикул, OEM-номер или ключевые слова (например, «тормозные колодки»)."
        if partial:
            return templates.TemplateResponse(
                request, "_error.html", {**_base_context(request), "error": message}, status_code=200
            )
        return RedirectResponse(f"/?article={cleaned}&error={message}", status_code=303)

    vehicle = " ".join(part for part in (vehicle_make, vehicle_model) if part).strip()
    outcome = await run_search(cleaned, region or None, vehicle or None)
    context = _base_context(request)
    context.update(_outcome_context(outcome))
    context["article"] = cleaned
    return templates.TemplateResponse(request, "_results.html" if partial else "index.html", context)


@app.get("/api/search")
async def api_search(article: str, region: str = "", vehicle: str = ""):
    cleaned = clean_article(article)
    if _query_too_short(cleaned):
        raise HTTPException(status_code=422, detail="Слишком короткий запрос")
    outcome = await run_search(cleaned, region or None, vehicle or None)
    return JSONResponse(
        {
            "article": cleaned,
            "article_norm": outcome.article_norm,
            "region": outcome.region,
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
    return {"ok": True, "sites": len(get_sites_config().enabled_sites())}
