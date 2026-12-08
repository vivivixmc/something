from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SearchRun(Base):
    __tablename__ = "search_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_input: Mapped[str] = mapped_column(String(128), index=True)
    article_norm: Mapped[str] = mapped_column(String(128), index=True)
    region: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    offers_count: Mapped[int] = mapped_column(Integer, default=0)
    sites_ok: Mapped[int] = mapped_column(Integer, default=0)
    sites_failed: Mapped[int] = mapped_column(Integer, default=0)

    offers: Mapped[list["Offer"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("search_runs.id", ondelete="CASCADE"), index=True)
    site_key: Mapped[str] = mapped_column(String(64), index=True)
    site_name: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(Text)
    article: Mapped[str] = mapped_column(String(128), default="")
    article_norm: Mapped[str] = mapped_column(String(128), index=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True, index=True)
    currency: Mapped[str] = mapped_column(String(8), default="RUB")
    url: Mapped[str] = mapped_column(Text, default="")
    brand: Mapped[str | None] = mapped_column(String(128), nullable=True)
    availability: Mapped[str | None] = mapped_column(String(64), nullable=True)
    delivery: Mapped[str | None] = mapped_column(String(128), nullable=True)
    image: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    match_kind: Mapped[str] = mapped_column(String(32), default="related")
    match_score: Mapped[int] = mapped_column(Integer, default=0)
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    run: Mapped[SearchRun] = relationship(back_populates="offers")

    @property
    def raw(self) -> dict:
        try:
            return json.loads(self.raw_json or "{}")
        except ValueError:
            return {}


class PriceSnapshot(Base):
    """Минимальная цена сайта по артикулу — для истории и графиков."""

    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_norm: Mapped[str] = mapped_column(String(128), index=True)
    site_key: Mapped[str] = mapped_column(String(64), index=True)
    site_name: Mapped[str] = mapped_column(String(128))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Order(Base):
    """Заказ покупателя с +10% наценкой и прямой ссылкой на поставщика для админа."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    offer_id: Mapped[int | None] = mapped_column(
        ForeignKey("offers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="new", index=True)

    # Покупатель
    customer_name: Mapped[str] = mapped_column(String(128))
    customer_phone: Mapped[str] = mapped_column(String(128))
    customer_comment: Mapped[str] = mapped_column(Text, default="")
    region: Mapped[str] = mapped_column(String(128), default="Свердловская область")
    quantity: Mapped[int] = mapped_column(Integer, default=1)

    # Товар
    article_requested: Mapped[str] = mapped_column(String(128), index=True)
    article_found: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(String(128), nullable=True)
    availability: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Поставщик (виден только админу)
    site_key: Mapped[str] = mapped_column(String(64), index=True)
    site_name: Mapped[str] = mapped_column(String(128))
    supplier_url: Mapped[str] = mapped_column(Text, default="")

    # Цены и заработок админа (+10%)
    supplier_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    client_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    markup_percent: Mapped[int] = mapped_column(Integer, default=10)
    total_supplier_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    total_client_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    admin_profit: Mapped[Decimal] = mapped_column(Numeric(12, 2))

    # Резервные поставщики из того же поиска
    alternatives_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    @property
    def alternatives(self) -> list[dict]:
        try:
            data = json.loads(self.alternatives_json or "[]")
            return data if isinstance(data, list) else []
        except ValueError:
            return []
