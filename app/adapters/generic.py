from __future__ import annotations

import json
import re
from typing import Any

from ..http_client import HttpClient
from ..matching import best_article
from ..normalize import article_from_text, clean_article, detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of

DEFAULT_CARD_SELECTORS = [
    ".catalog-item",
    ".product-item",
    ".product-card",
    ".catalog-card",
    ".goods-item",
    ".item-card",
    ".b-product",
    ".product-layout",
    ".search-item",
    ".catalog_item",
    ".list_item",
    "tr.product-item",
    "[itemtype*='schema.org/Product']",
]

DEFAULT_TITLE_SELECTORS = [
    "[itemprop='name']",
    ".product-item-title",
    ".product-title",
    ".product-card__title",
    ".catalog-item__title",
    ".item-title",
    ".goods-title",
    ".name h5",
    ".name a",
    ".name",
    ".title a",
    ".title",
    ".td_name",
    "h3 a",
    "h4 a",
    "h5 a",
    "h3",
    "h4",
]

DEFAULT_ARTICLE_SELECTORS = [
    "[itemprop='sku']",
    "[itemprop='mpn']",
    ".article",
    ".articul",
    ".sku",
    ".product-article",
    ".catalog-item__article",
    ".td_art",
    ".code",
    ".art",
]

DEFAULT_PRICE_SELECTORS = [
    "[itemprop='price']",
    ".product-item-price-current",
    ".price-current",
    ".current-price",
    ".price-value",
    ".price_value",
    ".product-price",
    ".price-1",
    ".priceItem",
    ".td_price",
    ".price",
    ".cost",
]

DEFAULT_LINK_SELECTORS = [
    "a[itemprop='url']",
    ".product-item-title a[href]",
    ".product-title a[href]",
    ".name a[href]",
    ".title a[href]",
    ".td_name a[href]",
    "h3 a[href]",
    "h4 a[href]",
    "h5 a[href]",
    "a[href*='/catalog/']",
    "a[href*='/katalog/']",
    "a[href*='/product/']",
    "a[href*='/goods/']",
    "a[href*='/parts/']",
    "a[href]",
]

DEFAULT_BRAND_SELECTORS = [
    "[itemprop='brand'] [itemprop='name']",
    "[itemprop='brand']",
    ".brand",
    ".vendor",
    ".manufacturer",
    ".producer",
    ".td_vend",
]


class GenericAdapter(BaseAdapter):
    """Универсальный адаптер для магазинов на Bitrix, OpenCart, CS-Cart, InSales, WooCommerce и микроразметке."""

    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []

        # 1. Пробуем селекторы карточек (кастомные из options или стандартные CMS)
        opts = self.config.options or {}
        card_selectors = (
            [opts["card"]] if isinstance(opts.get("card"), str) else opts.get("card") or DEFAULT_CARD_SELECTORS
        )
        title_selectors = (
            [opts["title"]] if isinstance(opts.get("title"), str) else opts.get("title") or DEFAULT_TITLE_SELECTORS
        )
        article_selectors = (
            [opts["article"]]
            if isinstance(opts.get("article"), str)
            else opts.get("article") or DEFAULT_ARTICLE_SELECTORS
        )
        price_selectors = (
            [opts["price"]] if isinstance(opts.get("price"), str) else opts.get("price") or DEFAULT_PRICE_SELECTORS
        )
        link_selectors = (
            [opts["link"]] if isinstance(opts.get("link"), str) else opts.get("link") or DEFAULT_LINK_SELECTORS
        )
        brand_selectors = (
            [opts["brand"]] if isinstance(opts.get("brand"), str) else opts.get("brand") or DEFAULT_BRAND_SELECTORS
        )

        cards = []
        for selector in card_selectors:
            found = tree.css(selector)
            if found:
                cards = found
                break

        for card in cards[:25]:
            title = first_text(card, title_selectors)
            href = first_attr(card, link_selectors, "href")
            art_raw = first_text(card, article_selectors) or first_attr(card, article_selectors, "content")
            art = article_from_text(art_raw) or clean_article(art_raw)
            if not art:
                art = article_from_text(text_of(card)) or best_article(title, href)

            price = parse_price(first_attr(card, "[itemprop='price']", "content"), require_currency=False)
            if price is None:
                price = parse_price(attr_of(card, "data-price"), require_currency=False)
            if price is None:
                price_text = first_text(card, price_selectors)
                price = parse_price(price_text) or parse_price(price_text, require_currency=False)
            if price is None:
                price = parse_price(text_of(card))

            if not title and not art:
                continue

            brand = first_text(card, brand_selectors) or None
            availability = detect_availability(text_of(card))
            offers.append(
                self.offer(
                    title=title or art,
                    article=art or article,
                    price=price,
                    url=self.url(href) if href else self.search_url(article),
                    brand=brand,
                    availability=availability,
                    image=self.cover_image(card),
                )
            )

        # 2. Fallback на JSON-LD (Product / ItemList), если CSS-селекторы не дали результатов
        if not offers:
            offers.extend(self._extract_json_ld(tree, article))

        return offers

    def _extract_json_ld(self, tree: Any, requested_article: str) -> list[RawOffer]:
        offers: list[RawOffer] = []
        for script in tree.css("script[type='application/ld+json']"):
            raw = (script.text() or "").strip()
            if not raw:
                continue
            cleaned = re.sub(r"[\x00-\x1f]", " ", raw)
            try:
                payload = json.loads(cleaned)
            except ValueError:
                continue
            for product in self._iter_products(payload):
                title = str(product.get("name") or "").strip()
                art = clean_article(str(product.get("sku") or product.get("mpn") or ""))
                if not art:
                    art = best_article(title) or requested_article
                brand_field = product.get("brand")
                if isinstance(brand_field, dict):
                    brand = str(brand_field.get("name") or "").strip() or None
                elif isinstance(brand_field, str):
                    brand = brand_field.strip() or None
                else:
                    brand = None

                offer_data = product.get("offers")
                if isinstance(offer_data, list):
                    offer_data = offer_data[0] if offer_data else {}
                if not isinstance(offer_data, dict):
                    offer_data = {}

                price = parse_price(
                    str(offer_data.get("price") or offer_data.get("lowPrice") or ""),
                    require_currency=False,
                )
                href = str(offer_data.get("url") or product.get("url") or "").strip()
                avail_raw = str(offer_data.get("availability") or "")
                if "InStock" in avail_raw:
                    availability = "В наличии"
                elif "OutOfStock" in avail_raw:
                    availability = "Нет в наличии"
                else:
                    availability = detect_availability(avail_raw)

                if title or price is not None:
                    offers.append(
                        self.offer(
                            title=title or art,
                            article=art,
                            price=price,
                            url=self.url(href) if href else self.search_url(requested_article),
                            brand=brand,
                            availability=availability,
                            image=self.json_image(product.get("image")),
                        )
                    )
        return offers

    def _iter_products(self, payload: Any) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        if isinstance(payload, list):
            for item in payload:
                found.extend(self._iter_products(item))
        elif isinstance(payload, dict):
            kind = str(payload.get("@type") or "")
            if kind == "Product":
                found.append(payload)
            for key in ("@graph", "itemListElement", "mainEntity"):
                if key in payload:
                    found.extend(self._iter_products(payload[key]))
            if "item" in payload and isinstance(payload["item"], dict):
                found.extend(self._iter_products(payload["item"]))
        return found
