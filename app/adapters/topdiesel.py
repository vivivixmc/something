from __future__ import annotations

from ..http_client import HttpClient
from ..normalize import article_from_text, detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, first_attr, first_text, parse_html, text_of


class TopdieselAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        page = await self.get_html(http, self.search_url(article))
        tree = parse_html(page)
        offers: list[RawOffer] = []
        for card in tree.css(".catalog__item"):
            title = first_text(card, [".catalog__item-title", "a[itemprop='url']"])
            href = first_attr(card, [".catalog__item-title[href]", "a[itemprop='url'][href]"], "href")
            art = article_from_text(" ".join(text_of(node) for node in card.css(".catalog__item-tx")))
            price = parse_price(first_attr(card, "meta[itemprop='price']", "content"))
            if price is None:
                price = parse_price(first_text(card, [".catalog__item-price-now", ".catalog__item-price"]))
            brand = first_attr(card, "meta[itemprop='brand']", "content") or None
            availability = detect_availability(text_of(card))
            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    brand=brand,
                    availability=availability,
                    image=self.cover_image(card),
                    raw={},
                )
            )
        return offers
