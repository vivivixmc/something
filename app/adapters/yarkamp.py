from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import quote

from ..http_client import HttpClient
from ..matching import best_article
from ..normalize import parse_price
from ..schemas import RawOffer
from .base import BaseAdapter

_CSRF_RE = re.compile(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', re.IGNORECASE)


class YarkampAdapter(BaseAdapter):
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        search_url = self.search_url(article)
        page = await http.get_text(search_url, timeout=self.config.timeout, use_cache=False)
        match = _CSRF_RE.search(page)
        if not match:
            raise RuntimeError("не найден CSRF-токен")

        token = match.group(1)
        offers: list[RawOffer] = []
        page_number = 1
        while page_number <= 3:
            payload = await http.post_json(
                f"{self.base_url}/shop/find",
                data={"term": article, "noanalogs": "true", "page": page_number},
                headers={
                    "X-CSRF-TOKEN": token,
                    "X-Requested-With": "XMLHttpRequest",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Referer": search_url,
                },
                timeout=self.config.timeout,
            )
            if not isinstance(payload, dict) or not payload.get("result"):
                break
            content = payload.get("content") or {}
            items = content.get("items") or []
            for item in items:
                info = item.get("info") or {}
                title = str(item.get("caption") or info.get("caption") or "")
                art = best_article(title, item.get("article"), info.get("article"))
                prices = self._prices(info)
                available = info.get("available") or {}
                exist = int(available.get("exist") or 0)
                href = str(item.get("url") or "")
                offers.append(
                    self.offer(
                        title=title,
                        article=art,
                        price=min(prices) if prices else None,
                        url=self.url(href) if href else "",
                        brand=info.get("manufacturer") or None,
                        availability="В наличии" if exist > 0 else "Под заказ",
                        image=self.json_image(item.get("image") or info.get("image")),
                        raw={"article_matched": item.get("article_matched"), "exist": exist},
                    )
                )
            last_page = int(content.get("last_page") or 1)
            if page_number >= last_page:
                break
            page_number += 1
        return offers

    @staticmethod
    def _prices(info: dict) -> list[Decimal]:
        prices: list[Decimal] = []
        # Основная цена магазина.
        for value in (info.get("price"), info.get("from_price")):
            price = parse_price(value, require_currency=False)
            if price is not None and price > 0:
                prices.append(price)
        if prices:
            return prices
        # Если своей цены нет — берём минимальную из внешних предложений.
        for item in info.get("external_price") or []:
            if isinstance(item, dict):
                price = parse_price(item.get("price"), require_currency=False)
                if price is not None and price > 0:
                    prices.append(price)
        return prices
