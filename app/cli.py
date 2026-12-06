from __future__ import annotations

import argparse
import asyncio
import json

from .config import get_sites_config
from .pipeline import run_search


def _fmt_price(value: object) -> str:
    if value is None:
        return "—"
    number = float(value)  # type: ignore[arg-type]
    if number <= 0:
        return "по запросу"
    return f"{number:,.2f}".replace(",", " ").replace(".", ",") + " ₽"


async def _run(article: str, output_json: bool) -> int:
    outcome = await run_search(article)
    if output_json:
        print(
            json.dumps(
                {
                    "article": outcome.article_input,
                    "article_norm": outcome.article_norm,
                    "region": outcome.region,
                    "elapsed_ms": outcome.elapsed_ms,
                    "sites": [
                        {
                            "key": r.site_key,
                            "name": r.site_name,
                            "ok": r.ok,
                            "error": r.error,
                            "offers": len(r.offers),
                            "min_price": float(r.min_price) if r.min_price is not None else None,
                        }
                        for r in outcome.results
                    ],
                    "offers": [
                        {
                            "site": o.site_name,
                            "title": o.title,
                            "article": o.article,
                            "price": float(o.price) if (o.price is not None and o.price > 0) else None,
                            "url": o.url,
                            "availability": o.availability,
                            "match": o.match_kind,
                            "match_score": o.match_score,
                        }
                        for o in outcome.offers
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    region = get_sites_config().region
    print(f"Артикул: {outcome.article_input}  ({outcome.article_norm})")
    print(f"Регион: {region.name} / {region.city}")
    print(f"Время: {outcome.elapsed_ms} мс, предложений: {len(outcome.offers)}")
    print()
    print(f"{'Цена':>12}  {'Совпадение':10}  {'Магазин':16}  {'Артикул':22}  Название")
    print("-" * 120)
    for offer in outcome.offers:
        print(
            f"{_fmt_price(offer.price):>12}  {offer.match_label:10}  "
            f"{offer.site_name[:16]:16}  {(offer.article or '—')[:22]:22}  {offer.title[:60]}"
        )
    print()
    print("Магазины:")
    for result in outcome.results:
        status = f"ошибка: {result.error}" if result.error else f"{len(result.offers)} предл."
        minimum = f", от {_fmt_price(result.min_price)}" if result.min_price else ""
        print(f"  {result.site_name:16} {status}{minimum}  ({result.elapsed_ms} мс)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Поиск запчастей по артикулу без веб-интерфейса")
    parser.add_argument("article", help="OEM / артикул, например 5320-2402010-10")
    parser.add_argument("--json", action="store_true", help="Вывести результат в JSON")
    args = parser.parse_args()
    return asyncio.run(_run(args.article, args.json))


if __name__ == "__main__":
    raise SystemExit(main())
