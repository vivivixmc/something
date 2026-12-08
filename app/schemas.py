from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


from .normalize import calc_admin_profit, calc_client_price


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
    image: str = ""
    match_kind: str = "related"
    match_score: int = 0
    match_label: str = ""
    offer_id: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def client_price(self) -> Decimal | None:
        return calc_client_price(self.price, 10)

    @property
    def admin_profit(self) -> Decimal:
        return calc_admin_profit(self.price, self.client_price, quantity=1, markup_percent=10)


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

    @property
    def min_price(self) -> Decimal | None:
        prices = [o.price for o in self.offers if o.price is not None and o.price > 0]
        return min(prices) if prices else None


@dataclass
class SearchOutcome:
    article_input: str
    article_norm: str
    region: str
    results: list[SiteResult]
    elapsed_ms: int = 0
    run_id: int | None = None

    @property
    def offers(self) -> list[RawOffer]:
        items: list[RawOffer] = []
        for result in self.results:
            items.extend(result.offers)
        items.sort(
            key=lambda o: (
                {"exact": 0, "variant": 1, "analog": 2, "related": 3}.get(o.match_kind, 4),
                o.price is None or o.price <= 0,
                o.price or Decimal("0"),
                o.site_name,
            )
        )
        return items

    @property
    def sites_ok(self) -> int:
        return sum(1 for r in self.results if r.ok)

    @property
    def sites_failed(self) -> int:
        return sum(1 for r in self.results if not r.ok and not _is_disabled(r))

    @property
    def sites_total(self) -> int:
        return len(self.results)


def _is_disabled(result: SiteResult) -> bool:
    return bool(result.error and result.error.startswith("disabled:"))
