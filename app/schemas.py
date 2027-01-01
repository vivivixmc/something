from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass
class RawOffer:
    site_key: str
    site_name: str
    title: str
    article: str = ""
    price: Decimal | None = None
    currency: str = "RUB"
    url: str = ""
    brand: str | None = None
    availability: str | None = None
    delivery: str | None = None
    match_kind: str = "related"
    match_score: int = 0
    match_label: str = ""
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class SiteResult:
    site_key: str
    site_name: str
    region: str
    offers: list[RawOffer] = field(default_factory=list)
    error: str | None = None
    elapsed_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass
class SearchOutcome:
    article_input: str
    article_norm: str
    region: str
    results: list[SiteResult]
    elapsed_ms: int = 0

    @property
    def offers(self) -> list[RawOffer]:
        items: list[RawOffer] = []
        for result in self.results:
            items.extend(result.offers)
        items.sort(
            key=lambda o: (
                {"exact": 0, "variant": 1, "analog": 2, "related": 3}.get(o.match_kind, 4),
                o.site_name,
                o.title,
            )
        )
        return items

    @property
    def sites_ok(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def sites_total(self) -> int:
        return len(self.results)
