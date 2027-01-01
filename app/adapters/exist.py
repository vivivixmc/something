from __future__ import annotations

import asyncio
import re
from decimal import Decimal
from urllib.parse import parse_qs, urlparse

from ..http_client import HttpClient
from ..normalize import clean_article
from ..schemas import RawOffer
from .base import BaseAdapter, attr_of, parse_html, text_of


class ExistAdapter(BaseAdapter):
    """exist.ru: поиск по pcode -> карточки /Price/?pid=... -> цена из встроенного JSON."""

    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        query = clean_article(article)
        if not query or any(ch.isspace() for ch in query):
            return []  # Exist ищет только по точному артикулу/OEM
        search_url = f"{self.base_url}/Price/?pcode={query}"
        html = await self.get_html(http, search_url)
        tree = parse_html(html)
        links: list[tuple[str, str]] = []
        seen: set[str] = set()
        for node in tree.css("a[href]"):
            href = attr_of(node, "href")
            if "/Price/?pid=" not in href:
                continue
            pid = parse_qs(urlparse(href).query).get("pid", [""])[0]
            if not pid or pid in seen:
                continue
            seen.add(pid)
            links.append((pid, text_of(node)))

        sem = asyncio.Semaphore(6)

        async def load(pid: str, link_text: str) -> RawOffer | None:
            detail_url = f"{self.base_url}/Price/?pid={pid}"
            async with sem:
                try:
                    detail_html = await http.get_text(
                        detail_url, timeout=self.config.timeout, use_cache=True
                    )
                except Exception:  # noqa: BLE001
                    return None
            detail = parse_html(detail_html)
            title = text_of(detail.css_first("h1")) or link_text
            return self.offer(
                title=title,
                article=query,
                price=self._min_price(detail_html),
                url=detail_url,
            )

        results = await asyncio.gather(*(load(pid, text) for pid, text in links[:50]))
        return [offer for offer in results if offer is not None]

    @staticmethod
    def _min_price(html: str) -> Decimal | None:
        values = [Decimal(v) for v in re.findall(r'"price"\s*:\s*(\d+(?:\.\d+)?)', html) if Decimal(v) > 0]
        return min(values) if values else None
