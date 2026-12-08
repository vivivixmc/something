from __future__ import annotations

from ..http_client import HttpClient
from ..normalize import article_from_text, detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of


class RemzapAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for card in tree.css(".catalog-item"):
            title = first_text(card, [".name h5", ".name", "h5"])
            art = article_from_text(first_text(card, ".article")) or first_text(card, ".article")
            price = parse_price(first_text(card, [".price-1", ".priceItem", ".price"]))
            href = first_attr(card, [".name-article a[href]", ".img a[href]", "a[href]"], "href")
            availability = detect_availability(text_of(card))
            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    availability=availability,
                    image=self.cover_image(card),
                    raw={"price_text": first_text(card, ".priceItem")},
                )
            )
        return offers
