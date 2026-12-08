from __future__ import annotations

import html as html_lib
import json
from decimal import Decimal

from ..http_client import HttpClient
from ..normalize import article_from_text, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of


class AutooptAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        page = await self.get_html(http, self.search_url(article))
        tree = parse_html(page)
        offers: list[RawOffer] = []
        for card in tree.css(".n-catalog-item"):
            # Карточки-салоны и рекламные блоки не имеют артикула — пропускаем.
            art = attr_of(card.css_first("product-item-gallery"), "article")
            article_text = first_text(card, ".n-catalog-item__article")
            if not art:
                art = article_from_text(article_text)
            if not art and not article_text:
                continue

            title = first_text(card, [".n-catalog-item__name-link", ".n-catalog-item__name"])
            href = first_attr(card, [".n-catalog-item__name-link[href]", "a[href]"], "href")
            code = first_text(card, ".n-catalog-item__code-box")

            price, quantity, brand, delivery = self._parse_prices(card)

            offers.append(
                self.offer(
                    title=title,
                    article=art,
                    price=price,
                    url=self.url(href) if href else "",
                    brand=brand,
                    availability="В наличии" if quantity > 0 else "Под заказ",
                    delivery=f"{delivery} дн." if delivery else None,
                    image=self.cover_image(card),
                    raw={"code": code, "quantity": quantity},
                )
            )
        return offers

    def _parse_prices(
        self, card: object
    ) -> tuple[Decimal | None, int, str | None, int | None]:
        """Возвращает (цена, количество, бренд, срок доставки).

        Autoopt отдаёт цены двумя способами: Vue-атрибут :prices со словарём
        типов цен (розница/опт) либо :offers со списком складских предложений.
        """
        prices: list[Decimal] = []
        base_price: Decimal | None = None
        quantity = 0
        brand: str | None = None
        delivery_days: list[int] = []

        prices_node = card.css_first("product-list-prices")  # type: ignore[attr-defined]
        if prices_node is not None:
            raw = attr_of(prices_node, ":prices")
            if raw:
                try:
                    data = json.loads(html_lib.unescape(raw))
                except ValueError:
                    data = {}
                if isinstance(data, dict):
                    for item in data.values():
                        if not isinstance(item, dict):
                            continue
                        price = parse_price(item.get("amount"), require_currency=False)
                        if price is None or price <= 0:
                            continue
                        prices.append(price)
                        if item.get("isBase"):
                            base_price = price
            quantity = int(parse_number(attr_of(prices_node, ":total-quantity")) or 0)

        offers_node = card.css_first("offers")  # type: ignore[attr-defined]
        if offers_node is not None:
            raw = attr_of(offers_node, ":offers")
            if raw:
                try:
                    data = json.loads(html_lib.unescape(raw))
                except ValueError:
                    data = []
                for item in data if isinstance(data, list) else []:
                    if not isinstance(item, dict):
                        continue
                    price = parse_price(item.get("price"), require_currency=False)
                    if price is not None and price > 0:
                        prices.append(price)
                    quantity += int(parse_number(item.get("quantity")) or 0)
                    days = parse_number(item.get("deliveryDate"))
                    if days:
                        delivery_days.append(int(days))
                    brand_data = item.get("brand")
                    if not brand and isinstance(brand_data, dict):
                        brand = brand_data.get("name") or brand_data.get("tradeMarkName")

        if not prices:
            # Резерв: вытащить самую низкую цену из текста карточки.
            text_price = parse_price(text_of(card))
            if text_price is not None and text_price > 0:
                prices.append(text_price)

        if brand is None:
            brand = first_text(
                card,
                [
                    ".n-catalog-item__brand a.brand-popover",
                    ".n-catalog-item__brand .n-catalog-item__ellipsis",
                    ".n-catalog-item__brand-name",
                ],
            ) or None

        price = base_price if base_price is not None else (min(prices) if prices else None)
        delivery = min(delivery_days) if delivery_days else None
        return price, quantity, brand, delivery


def parse_number(value: object) -> int | None:
    if value is None:
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return int(digits) if digits else None
