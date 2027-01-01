from __future__ import annotations

from urllib.parse import urlparse

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR, get_sites_config
from .normalize import clean_article, normalize_article
from .pipeline import MAKE_FILTER, run_search

WEB_DIR = BASE_DIR / "app" / "web"
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def _safe_url(value: str | None) -> str:
    if not value:
        return "#"
    parsed = urlparse(value)
    return value if parsed.scheme in {"http", "https"} else "#"


templates.env.filters["safe_url"] = _safe_url

app = FastAPI(title="Подбор запчастей МАЗ")
app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")


@app.get("/", response_class=HTMLResponse)
async def index(
    request: Request,
    q: str = "",
    article: str = "",
    error: str = "",
):
    q = q or article
    context = {"request": request, "q": q, "error": error, "sites": get_sites_config().enabled_sites()}
    if q.strip() and not error:
        outcome = await run_search(clean_article(q), vehicle=MAKE_FILTER)
        context["offers"] = outcome.offers
        context["sites_ok"] = outcome.sites_ok
        context["sites_total"] = outcome.sites_total
        context["elapsed_ms"] = outcome.elapsed_ms
    return templates.TemplateResponse(request, "index.html", context)


@app.post("/search", response_class=HTMLResponse)
async def search(
    request: Request,
    q: str = Form(""),
    article: str = Form(""),
    partial: int = Query(0),
):
    query = clean_article(q or article)
    if len(normalize_article(query)) < 3:
        message = "Введите артикул, OEM-номер или название детали (минимум 3 символа)."
        if partial:
            return templates.TemplateResponse(
                request, "_error.html", {"request": request, "error": message}, status_code=200
            )
        return index(request, q=q, error=message)
    outcome = await run_search(query, vehicle=MAKE_FILTER)
    context = {
        "request": request,
        "q": query,
        "error": "",
        "offers": outcome.offers,
        "sites_ok": outcome.sites_ok,
        "sites_total": outcome.sites_total,
        "elapsed_ms": outcome.elapsed_ms,
        "sites": get_sites_config().enabled_sites(),
    }
    return templates.TemplateResponse(request, "_results.html" if partial else "index.html", context)


@app.get("/health")
async def health():
    return {"ok": True, "sites": len(get_sites_config().enabled_sites()), "make": "МАЗ"}
