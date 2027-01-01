from __future__ import annotations

from decimal import Decimal

from ..http_client import HttpClient
from ..normalize import parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, first_attr, first_text, parse_html, text_of


class GruzrazborAdapter(BaseAdapter):
    """gruzrazbor.ru (Joomla/VirtueMart): POST / с searchword -> карточки .product."""

    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        form = {
            "searchword": article,
            "task": "search",
            "option": "com_virtuemart",
            "Itemid": "0",
        }
        response = await http.client.post(self.base_url + "/", data=form, timeout=self.config.timeout)
        response.raise_for_status()
        tree = parse_html(response.text)
        offers: list[RawOffer] = []
        for card in tree.css(".product"):
            title = first_text(card, [".product-name", "h3", "h4", "a"])
            href = first_attr(card, "a[href]", "href")
            price = parse_price(first_text(card, [".product-price", ".price", ".PricesaleDisplay"]))
            if not title:
                continue
            offers.append(
                self.offer(
                    title=title,
                    price=price,
                    url=self.url(href) if href else "",
                )
            )
        return offers
