from __future__ import annotations

from ..http_client import HttpClient
from ..normalize import article_from_text, detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, first_attr, first_text, parse_html, text_of


class NochnojAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for card in tree.css(".table-view__item"):
            title = first_text(card, [".item-title a", ".item-title", "a.dark_link"])
            art = article_from_text(first_text(card, ".article_block"))
            price = parse_price(first_text(card, [".price", ".price_value", ".cost"]))
            href = first_attr(card, [".item-title a[href]", ".item-foto a[href]", "a[href]"], "href")
            stock = first_text(card, ".item-stock")
            availability = detect_availability(stock) or detect_availability(text_of(card))
            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    availability=availability,
                    image=self.cover_image(card),
                    raw={"stock": stock},
                )
            )
        return offers
