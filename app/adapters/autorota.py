from __future__ import annotations

from ..http_client import HttpClient
from ..matching import best_article
from ..normalize import detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of


class AutorotaAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for card in tree.css(".catalog_item"):
            title = first_text(card, [".item-title a", ".item-title", "a.dark_link"])
            href = first_attr(card, [".item-title a[href]", ".dark_link[href]", "a[href]"], "href")
            art = best_article(
                first_text(card, ".item-title"),
                href.replace("_", " "),
            )
            price = parse_price(first_attr(card, ".price", "data-value"), require_currency=False)
            if price is None:
                price = parse_price(first_text(card, [".price", ".cost"]))
            availability = detect_availability(text_of(card))
            if availability is None and "в корзину" in text_of(card).lower():
                availability = "В наличии"
            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    availability=availability,
                    image=self.cover_image(card),
                    raw={"search_article": article},
                )
            )
        return offers
