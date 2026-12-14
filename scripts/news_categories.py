"""Closed topic dictionary for the news feed.

Raw categories arrive as free-form Google Alert keywords and per-source
labels in two languages ('логистика' vs 'logistics'). Map them onto a small
canonical set so topic statistics and filters stay honest. Unknown values
fall back to keyword matching over the raw label and title, then 'Другое'.
"""

CANONICAL = [
    'Логистика', 'Склады', 'Транспорт', 'Цепи поставок', 'Запасы', 'Закупки',
    'Маркетплейсы и e-commerce', 'Цифровые технологии', 'Дроны и роботы',
    'Таможня и ВЭД', 'Экономика и рынок', 'Другое',
]

# substring (lowercase) -> canonical topic; first match wins, keep order stable
_RULES = [
    ('маркетплейс', 'Маркетплейсы и e-commerce'), ('marketplace', 'Маркетплейсы и e-commerce'),
    ('e-commerce', 'Маркетплейсы и e-commerce'), ('электронная коммерция', 'Маркетплейсы и e-commerce'),
    ('wildberries', 'Маркетплейсы и e-commerce'), ('озон', 'Маркетплейсы и e-commerce'), ('ozon', 'Маркетплейсы и e-commerce'),
    ('дрон', 'Дроны и роботы'), ('беспилот', 'Дроны и роботы'), ('робот', 'Дроны и роботы'),
    ('цифров', 'Цифровые технологии'), ('digital', 'Цифровые технологии'),
    ('искусственный интеллект', 'Цифровые технологии'), (' ai ', 'Цифровые технологии'),
    ('автоматизац', 'Цифровые технологии'), ('wms', 'Цифровые технологии'), ('tms', 'Цифровые технологии'),
    ('блокчейн', 'Цифровые технологии'), ('iot', 'Цифровые технологии'), ('big data', 'Цифровые технологии'),
    ('таможн', 'Таможня и ВЭД'), ('вэд', 'Таможня и ВЭД'), ('импорт', 'Таможня и ВЭД'),
    ('экспорт', 'Таможня и ВЭД'), ('пошлин', 'Таможня и ВЭД'), ('внешнеэконом', 'Таможня и ВЭД'),
    ('склад', 'Склады'), ('warehouse', 'Склады'), ('фулфилмент', 'Склады'), ('fulfil', 'Склады'),
    ('запас', 'Запасы'), ('inventory', 'Запасы'), ('товарные остатки', 'Запасы'),
    ('закуп', 'Закупки'), ('снабжен', 'Закупки'), ('procurement', 'Закупки'), ('поставщик', 'Закупки'),
    ('цеп', 'Цепи поставок'), ('supply chain', 'Цепи поставок'), ('scm', 'Цепи поставок'),
    ('транспорт', 'Транспорт'), ('перевоз', 'Транспорт'), ('грузоперевоз', 'Транспорт'),
    ('доставк', 'Транспорт'), ('transport', 'Транспорт'), ('последняя миля', 'Транспорт'),
    ('экономик', 'Экономика и рынок'), ('инфляц', 'Экономика и рынок'), ('санкц', 'Экономика и рынок'),
    ('рынок', 'Экономика и рынок'), ('кризис', 'Экономика и рынок'),
    ('логистик', 'Логистика'), ('logistics', 'Логистика'), ('logistic', 'Логистика'),
]

_EXACT = {topic.lower(): topic for topic in CANONICAL}


def normalize_category(raw, title=''):
    """Map a free-form category (and optionally a title) to the canonical set."""
    text = f" {str(raw or '').strip().lower()} "
    if text.strip() in _EXACT:
        return _EXACT[text.strip()]
    haystacks = [text, f" {str(title or '').lower()} "]
    for haystack in haystacks:
        for needle, topic in _RULES:
            if needle in haystack:
                return topic
    return 'Другое'
