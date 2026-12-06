from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .normalize import clean_article, normalize_article

_ARTICLE_TOKEN_RE = re.compile(
    r"(?<![A-Za-zА-Яа-я0-9])"
    r"([A-Za-zА-Яа-я0-9]{1,8}(?:[-./][A-Za-zА-Яа-я0-9]{1,10}){1,5})"
    r"(?![A-Za-zА-Яа-я0-9])"
)


@dataclass(frozen=True)
class MatchResult:
    score: int
    kind: str  # exact | variant | analog | related
    label: str


def extract_article_candidates(text: str | None) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for match in _ARTICLE_TOKEN_RE.finditer(str(text)):
        candidate = clean_article(match.group(1))
        norm = normalize_article(candidate)
        if len(norm) < 6 or not any(ch.isdigit() for ch in norm):
            continue
        # Отсекаем «а/м», «з/ч», размеры и прочий короткий мусор.
        if candidate.lower() in {"а/м", "з/ч", "т/с"}:
            continue
        found.append(candidate)
    # Уникальные, сначала более длинные/похожие на артикул.
    unique = list(dict.fromkeys(found))
    unique.sort(key=lambda x: (("-" in x), len(normalize_article(x))), reverse=True)
    return unique


def _looks_like_article(value: str | None) -> bool:
    """Отсекает названия товаров и прочий текст, оставляя только артикулы."""
    if not value:
        return False
    cleaned = clean_article(value)
    norm = normalize_article(cleaned)
    if len(norm) < 5 or len(norm) > 32:
        return False
    if any(ch.isspace() for ch in cleaned):
        return False
    return any(ch.isdigit() for ch in norm)


def best_article(*candidates: str | None) -> str:
    for value in candidates:
        if value:
            cleaned = clean_article(value)
            if _looks_like_article(cleaned):
                return cleaned
    for value in candidates:
        if value:
            extracted = extract_article_candidates(value)
            if extracted:
                return extracted[0]
    return ""


def match_article(requested: str, found: str, title: str = "") -> MatchResult:
    req = normalize_article(requested)
    got = normalize_article(found)
    if not req or not got:
        return MatchResult(0, "related", "не определён")
    if req == got:
        return MatchResult(100, "exact", "точный")

    title_norm = title.lower()
    ratio = SequenceMatcher(None, req, got).ratio()

    if got.startswith(req) or req.startswith(got):
        diff = abs(len(req) - len(got))
        if diff <= 2:
            return MatchResult(92, "variant", "вариант")
        if diff <= 5 and ratio >= 0.82:
            return MatchResult(84, "variant", "вариант")

    if ratio >= 0.94:
        score, kind, label = 76, "analog", "аналог"
    elif ratio >= 0.86:
        score, kind, label = 62, "analog", "аналог"
    elif ratio >= 0.72:
        score, kind, label = 45, "related", "похожий"
    else:
        score, kind, label = 25, "related", "сопутствующий"

    if "аналог" in title_norm and kind == "analog":
        score = min(score, 58)

    return MatchResult(score, kind, label)


def match_rank(kind: str) -> int:
    return {"exact": 0, "variant": 1, "analog": 2, "related": 3}.get(kind, 4)


def looks_like_article(value: str | None) -> bool:
    return _looks_like_article(value)
