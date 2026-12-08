from __future__ import annotations

from ..http_client import HttpClient
from ..normalize import detect_availability, parse_int, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of


class KamarikAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for card in tree.css("tr.product-item"):
            title = first_text(card, ["[itemprop='name']", ".td_name", "a[itemprop='url']"])
            art = first_text(card, [".td_art", "[itemprop='sku']"])
            price = parse_price(first_attr(card, "[itemprop='price']", "content"))
            if price is None:
                price = parse_price(attr_of(card, "data-price"), require_currency=False)
            if price is None:
                price = parse_price(first_text(card, ".td_price"), require_currency=False)
            href = first_attr(card, ["a[itemprop='url']", ".td_name a[href]", "a[href]"], "href")
            brand = first_text(card, [".td_vend [itemprop='name']", ".td_vend"])
            stock = parse_int(attr_of(card, "data-stock"))
            availability = detect_availability(text_of(card))
            if availability is None and stock is not None:
                availability = "В наличии" if stock > 0 else "Под заказ"
            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    brand=brand or None,
                    availability=availability,
                    image=self.cover_image(card),
                    raw={"stock": stock},
                )
            )
        return offers
