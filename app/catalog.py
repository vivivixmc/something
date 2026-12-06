"""Категории запчастей для каталога: группа -> ключ -> поисковая фраза."""

PART_CATEGORIES: dict[str, dict[str, str]] = {
    "Тормозная система": {
        "brake_pads": "тормозные колодки",
        "brake_drums": "тормозной барабан",
        "brake_chambers": "тормозная камера",
        "brake_crane": "кран тормозной",
    },
    "Двигатель": {
        "pistons": "поршень",
        "liners": "гильза цилиндра",
        "rings": "кольца поршневые",
        "bearings": "вкладыши",
        "turbo": "турбина",
        "fuel_pump": "топливный насос",
    },
    "Подвеска": {
        "springs": "рессора",
        "shock": "амортизатор",
        "hub": "ступица колеса",
        "kingpin": "шкворень",
    },
    "Рулевое управление": {
        "tie_rod": "рулевая тяга",
        "steering_gear": "рулевой механизм",
    },
    "Фильтры": {
        "oil_filter": "фильтр масляный",
        "air_filter": "фильтр воздушный",
        "fuel_filter": "фильтр топливный",
    },
    "Трансмиссия": {
        "clutch": "сцепление",
        "gearbox": "коробка передач",
        "cardan": "кардан",
    },
    "Электрика": {
        "starter": "стартер",
        "alternator": "генератор",
        "headlight": "фара",
    },
}


def category_phrase(key: str) -> str:
    for group in PART_CATEGORIES.values():
        if key in group:
            return group[key]
    return ""
