from __future__ import annotations

from ..http_client import HttpClient
from ..normalize import detect_availability, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of


class ArzAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for card in tree.css(".catalog-item"):
            title = first_text(card, [".blk_name", ".blk_name a", "[data-name]"]) or attr_of(card, "data-name")
            art = first_text(card, [".art_value", ".blk_art"])
            price = parse_price(attr_of(card, "data-price"), require_currency=False)
            if price is None:
                price = parse_price(first_text(card, [".blk_price .cen", ".blk_price"]), require_currency=False)
            href = first_attr(card, [".blk_name a[href]", ".image-default a[href]", "a[href]"], "href")
            stock = first_text(card, ".blk_stock")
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
