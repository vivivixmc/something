from __future__ import annotations

import re
from abc import ABC, abstractmethod
from urllib.parse import quote, urljoin, urlparse

from selectolax.lexbor import LexborHTMLParser

from ..config import SiteConfig
from ..http_client import HttpClient
from ..normalize import clean_article
from ..schemas import RawOffer

# Картинки-заглушки и логотипы поставщиков вместо фото запчасти.
_PLACEHOLDER_IMAGE_RE = re.compile(
    r"(logo|no[-_]?(image|photo|picture)|placeholder|nophoto|stub|blank|spacer|transparent|1x1|pixel)",
    re.IGNORECASE,
)


def _is_placeholder_image(url: str) -> bool:
    if not url:
        return True
    path = urlparse(url).path
    if path.lower().endswith(".svg"):
        return True
    return bool(_PLACEHOLDER_IMAGE_RE.search(path))


def parse_html(html: str) -> LexborHTMLParser:
    return LexborHTMLParser(html)


def text_of(node: object | None) -> str:
    if node is None:
        return ""
    try:
        raw = node.text(separator=" ")  # type: ignore[attr-defined]
    except TypeError:
        raw = node.text()  # type: ignore[attr-defined]
    return " ".join((raw or "").split())


def attr_of(node: object | None, name: str) -> str:
    if node is None:
        return ""
    return str(node.attributes.get(name) or "")  # type: ignore[attr-defined]


def first_text(root: object, selectors: str | list[str]) -> str:
    if isinstance(selectors, str):
        selectors = [selectors]
    for selector in selectors:
        node = root.css_first(selector)  # type: ignore[attr-defined]
        value = text_of(node)
        if value:
            return value
    return ""


def first_attr(root: object, selectors: str | list[str], name: str) -> str:
    if isinstance(selectors, str):
        selectors = [selectors]
    for selector in selectors:
        node = root.css_first(selector)  # type: ignore[attr-defined]
        value = attr_of(node, name)
        if value:
            return value
    return ""


class BaseAdapter(ABC):
    key = "base"
    name = "Base"

    def __init__(self, config: SiteConfig):
        self.config = config
        self.key = config.key
        self.name = config.name
        self.base_url = config.base_url.rstrip("/")

    def url(self, path: str) -> str:
        return urljoin(self.base_url + "/", path)

    def absolute_url(self, path: str | None) -> str:
        value = (path or "").strip()
        if not value or value.startswith("data:"):
            return ""
        if value.startswith("//"):
            return "https:" + value
        if value.startswith(("http://", "https://")):
            return value
        return urljoin(self.base_url + "/", value)

    def cover_image(self, card: object | None) -> str:
        """Ссылка на картинку товара из карточки каталога (без логотипов и заглушек)."""
        if card is None:
            return ""
        for node in card.css("img"):  # type: ignore[attr-defined]
            for attr in ("src", "data-src", "data-original", "data-lazy"):
                src = attr_of(node, attr)
                if not src:
                    continue
                absolute = self.absolute_url(src.split()[0])
                if absolute and not _is_placeholder_image(absolute):
                    return absolute
        return ""

    def json_image(self, value: object) -> str:
        """Картинка из JSON-LD/API: строка, список или объект."""
        image = ""
        if isinstance(value, str):
            image = self.absolute_url(value)
        elif isinstance(value, list) and value:
            image = self.json_image(value[0])
        elif isinstance(value, dict):
            image = self.json_image(value.get("url") or value.get("contentUrl"))
        return "" if _is_placeholder_image(image) else image

    def search_url(self, article: str) -> str:
        if not self.config.search_url:
            raise RuntimeError("search_url не настроен")
        return self.config.search_url.format(article=quote(article, safe=""))

    async def get_html(self, http: HttpClient, url: str) -> str:
        return await http.get_text(
            url,
            timeout=self.config.timeout,
            ttl=http.settings.search_cache_ttl,
        )

    def offer(
        self,
        *,
        title: str,
        article: str = "",
        price: object = None,
        url: str = "",
        brand: str | None = None,
        availability: str | None = None,
        delivery: str | None = None,
        image: str = "",
        raw: dict | None = None,
        currency: str = "RUB",
    ) -> RawOffer:
        from decimal import Decimal

        price_value = price if isinstance(price, Decimal) else None
        return RawOffer(
            site_key=self.key,
            site_name=self.name,
            title=" ".join((title or "").split()) or clean_article(article) or "Без названия",
            article=clean_article(article),
            price=price_value,
            currency=currency,
            url=url or self.base_url,
            brand=brand,
            availability=availability,
            delivery=delivery,
            image=image,
            raw=raw or {},
        )

    @abstractmethod
    async def search(self, http: HttpClient, article: str) -> list[RawOffer]:
        raise NotImplementedError
