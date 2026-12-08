from __future__ import annotations

import re
from decimal import Decimal

from ..http_client import HttpClient
from ..normalize import clean_article, is_probably_article, parse_price
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, first_attr, first_text, parse_html, text_of

_HEADER_ARTICLE_RE = re.compile(
    r"^\s*([A-Za-zА-Яа-я0-9][A-Za-zА-Яа-я0-9\-./]{4,})\s+(.*)$",
    re.DOTALL,
)


class OpexAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        html = await self.get_html(http, self.search_url(article))
        tree = parse_html(html)
        offers: list[RawOffer] = []
        for section in tree.css(".x-detail"):
            header = first_text(section, ".shell__quarry")
            header_article = ""
            title = header
            match = _HEADER_ARTICLE_RE.match(header)
            if match and is_probably_article(match.group(1)):
                header_article = clean_article(match.group(1))
                title = match.group(2).strip()

            rows = section.css("[data-detail]")
            prices: list[Decimal] = []
            periods: list[int] = []
            brands: list[str] = []
            available = False
            fallback_article = ""
            fallback_title = ""
            for row in rows:
                price = parse_price(attr_of(row, "data-price"), require_currency=False)
                if price is not None and price > 0:
                    prices.append(price)
                period = attr_of(row, "data-period")
                if period.isdigit() and int(period) > 0:
                    periods.append(int(period))
                brand = attr_of(row, "data-brand").strip()
                if brand:
                    brands.append(brand)
                if attr_of(row, "data-available") == "1":
                    available = True
                if not fallback_article:
                    fallback_article = attr_of(row, "data-number")
                if not fallback_title:
                    fallback_title = attr_of(row, "data-name")

            art = header_article or fallback_article
            href = first_attr(section, [".shell__link[href]", "a[href]"], "href")
            if not href and rows:
                href = f"/catalog/offers/{attr_of(rows[0], 'data-detail')}/"
            offers.append(
                self.offer(
                    title=title or fallback_title,
                    article=art,
                    price=min(prices) if prices else None,
                    url=self.url(href) if href else "",
                    brand=brands[0] if brands else None,
                    availability="В наличии" if available else "Под заказ",
                    delivery=f"{min(periods)} дн." if periods else None,
                    image=self.cover_image(section),
                    raw={"rows": len(rows), "header": header},
                )
            )
        return offers
