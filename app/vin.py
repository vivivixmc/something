"""Разбор VIN: марка по WMI, модель по номеру в VIN, год по 10-му символу."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from .vehicles import VEHICLE_MAKES

VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")

# WMI (первые 3 символа VIN) -> марка.
WMI_MAKES: dict[str, str] = {
    "XTC": "КАМАЗ",
    "X96": "ГАЗ",
    "XTH": "ГАЗ",
    "Y3M": "МАЗ",
    "X1P": "Урал",
    "YE1": "Van Hool",
    "YV2": "Volvo",
}

# Год выпуска: 10-й символ VIN, 30-летний цикл с 1980 года.
YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"


@dataclass(frozen=True)
class VinInfo:
    vin: str
    make: str = ""
    model: str = ""
    year: int | None = None


def is_vin(value: str | None) -> bool:
    if not value:
        return False
    return bool(VIN_RE.match(str(value).strip().upper()))


def _decode_year(vin: str) -> int | None:
    if len(vin) < 10:
        return None
    index = YEAR_CODES.find(vin[9])
    if index < 0:
        return None
    year = 1980 + index
    current = date.today().year
    while year + 30 <= current:
        year += 30
    return year


def _decode_model(vin: str, make: str) -> str:
    models = VEHICLE_MAKES.get(make, [])
    region = vin[3:9]
    candidates = [m for m in models if m.isdigit() and m in region]
    if candidates:
        return max(candidates, key=len)
    # Модель обычно зашита в начале VDS: Y3M6422... -> 6422, XTC5320... -> 5320
    head = vin[3:7]
    return head if head.isdigit() else ""


def decode_vin(value: str) -> VinInfo:
    vin = (value or "").strip().upper()
    if not is_vin(vin):
        return VinInfo(vin=vin)
    make = WMI_MAKES.get(vin[:3], "")
    return VinInfo(
        vin=vin,
        make=make,
        model=_decode_model(vin, make) if make else "",
        year=_decode_year(vin),
    )
