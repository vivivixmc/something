from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import unquote

from ..http_client import HttpClient
from ..normalize import clean_article, normalize_article, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, parse_html, text_of

_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.IGNORECASE)
_AVAILABILITY = {
    "instock": "В наличии",
    "outofstock": "Нет в наличии",
    "preorder": "Под заказ",
    "backorder": "Под заказ",
}


class HardkamAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        requested = normalize_article(article)
        if not requested:
            return []

        candidates = await self._candidates(http, article, requested)
        if not candidates:
            return []

        semaphore = asyncio.Semaphore(4)
        tasks = [self._fetch_product(http, url, semaphore) for url in candidates[:8]]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        offers: list[RawOffer] = []
        seen: set[tuple[str, str]] = set()
        for item in results:
            if isinstance(item, Exception) or item is None:
                continue
            key = (normalize_article(item.article), item.url)
            if key in seen:
                continue
            seen.add(key)
            offers.append(item)
        return offers

    async def _candidates(self, http: HttpClient, article: str, requested: str) -> list[str]:
        sitemap_urls: list[str] = []
        try:
            index = await http.get_text(
                f"{self.base_url}/sitemap.xml",
                ttl=http.settings.sitemap_cache_ttl,
                timeout=self.config.timeout,
            )
            sitemap_urls = [
                loc
                for loc in _LOC_RE.findall(index)
                if "sitemap-products" in loc and loc.endswith(".xml")
            ]
        except Exception:
            sitemap_urls = []

        if not sitemap_urls:
            sitemap_urls = [
                f"{self.base_url}/sitemap-products/sitemap/0.xml",
                f"{self.base_url}/sitemap-products/sitemap/1.xml",
            ]

        product_urls: list[str] = []
        for url in sitemap_urls:
            try:
                xml = await http.get_text(
                    url,
                    ttl=http.settings.sitemap_cache_ttl,
                    timeout=self.config.timeout,
                )
            except Exception:
                continue
            product_urls.extend(loc for loc in _LOC_RE.findall(xml) if "/product/" in loc)

        if not product_urls:
            return [f"{self.base_url}/product/{article}"]

        exact: list[str] = []
        variants: list[str] = []
        for url in product_urls:
            slug = unquote(url.rstrip("/").rsplit("/", 1)[-1])
            norm = normalize_article(slug)
            if not norm:
                continue
            if norm == requested:
                exact.append(url)
            elif norm.startswith(requested) and len(norm) - len(requested) <= 4:
                variants.append(url)
            elif requested.startswith(norm) and len(requested) - len(norm) <= 4:
                variants.append(url)

        return list(dict.fromkeys(exact + variants))

    async def _fetch_product(
        self, http: HttpClient, url: str, semaphore: asyncio.Semaphore
    ) -> RawOffer | None:
        async with semaphore:
            try:
                page = await http.get_text(
                    url,
                    ttl=http.settings.search_cache_ttl,
                    timeout=self.config.timeout,
                )
            except Exception:
                return None

        tree = parse_html(page)
        product: dict | None = None
        for script in tree.css("script[type='application/ld+json']"):
            raw = script.text() or ""
            try:
                data = json.loads(raw)
            except ValueError:
                continue
            items = data if isinstance(data, list) else [data]
            for item in items:
                if isinstance(item, dict) and item.get("@type") == "Product":
                    product = item
                    break
            if product:
                break

        if not product:
            title = text_of(tree.css_first("h1")) or ""
            price = parse_price(text_of(tree.css_first("body")))
            return self.offer(
                title=title, article=self._article_from_url(url), price=price, url=url,
                image=self.cover_image(tree),
            )

        offers = product.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        price = parse_price(offers.get("price"), require_currency=False) if isinstance(offers, dict) else None
        availability_raw = str(offers.get("availability") or "").rstrip("/").rsplit("/", 1)[-1].lower()
        brand = product.get("brand")
        if isinstance(brand, dict):
            brand = brand.get("name")
        return self.offer(
            title=str(product.get("name") or ""),
            article=str(product.get("sku") or product.get("mpn") or self._article_from_url(url)),
            price=price,
            url=str(product.get("url") or url),
            brand=str(brand) if brand else None,
            availability=_AVAILABILITY.get(availability_raw),
            image=self.json_image(product.get("image")),
            raw={"sku": product.get("sku"), "mpn": product.get("mpn")},
        )

    @staticmethod
    def _article_from_url(url: str) -> str:
        return clean_article(unquote(url.rstrip("/").rsplit("/", 1)[-1]))
