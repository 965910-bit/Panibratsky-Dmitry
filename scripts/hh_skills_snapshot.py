#!/usr/bin/env python3
"""Read-only HH snapshot: key skills and requirements in management-level logistics vacancies.

Why a separate script: vacancy *search* results never contain ``key_skills`` (that is why
``top_skills`` in data/hh_*.json stays empty), so this script opens vacancy cards
(/vacancies/{id}) for head-of-logistics, warehouse, transport and supply-chain roles.

HH search is "smart": a phrase query can return unrelated management vacancies, so every
candidate must pass a strict title rule (a management word AND a logistics root) before its
card is opened. For each opened card the script stores a compact public record (title,
employer, city, experience, monthly salary, key skills, matched requirement labels), so the
statistics can be recomputed offline. Writes hh_skills_snapshot.json; prints a short summary.
Never prints credentials, response bodies or request URLs with tokens.
"""
import html
import http.client
import json
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from urllib.parse import urlencode

UA = 'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'
RUSSIA = '113'
PERIOD_DAYS = 30
OUTPUT = 'hh_skills_snapshot.json'
TOTAL_BUDGET_SECONDS = 19 * 60
TARGET_REGION_KEYS = ('Ханты-Мансийский', 'Ямало-Ненецкий', 'Тюменская')

BOSS = r'руковод|начальник|директор|заведующ|управляющ|head\b|lead\b|chief'
# order matters: a title goes to the first group whose root it contains
GROUPS = [
    ('logistics_head', 'Руководитель / начальник отдела логистики, директор по логистике',
     r'логист|logist', 500,
     ['руководитель отдела логистики', 'начальник отдела логистики', 'руководитель логистики',
      'начальник логистики', 'директор по логистике', 'руководитель службы логистики', 'head of logistics']),
    ('scm_head', 'Цепи поставок, планирование поставок, снабжение',
     r'цеп[иьея]\w* поставок|supply chain|s&op|планировани\w* (поставок|запасов|спроса)|снабжени', 120,
     ['цепи поставок', 'supply chain', 'планирования поставок', 'начальник отдела снабжения']),
    ('warehouse_head', 'Начальник / руководитель склада, распределительного центра',
     r'склад|warehouse|распределительн\w* центр|фулфилмент|fulfil', 250,
     ['начальник склада', 'руководитель склада', 'директор склада', 'заведующий складом',
      'директор распределительного центра', 'руководитель распределительного центра']),
    ('transport_head', 'Руководитель транспорта, автоколонны, автопарка',
     r'транспорт|автоколонн|автопарк|перевоз|гараж|автобаз', 150,
     ['начальник транспортного отдела', 'руководитель транспортного отдела',
      'руководитель транспортной логистики', 'начальник автоколонны', 'начальник гаража',
      'руководитель автопарка']),
]
BOSS_RE = re.compile(BOSS, re.I)
GROUP_RE = [(g, label, re.compile(rx, re.I), cap) for g, label, rx, cap, _ in GROUPS]
EXCLUDE_RE = re.compile(r'продаж|sales|по работе с клиент|аккаунт|account|развити[ея] бизнеса|business development'
                        r'|маркетолог|рекрут|бухгалтер|юрист|программист|разработчик|преподавател|учител', re.I)

# label -> regex over the plain-text vacancy description (lower-cased, ё -> е)
REQUIREMENTS = [
    ('Опыт руководства / управления', r'опыт\w* (руковод|управлен)'),
    ('Управление персоналом / командой', r'управлени\w* (персонал|команд|коллектив|подчинен)|руковод\w* (команд|коллектив|персонал|отдел)'),
    ('Высшее образование', r'высше\w* (образован|профессиональн)'),
    ('1С', r'(?<![\w])1\s?[сc](?![а-яa-z])'),
    ('WMS', r'\bwms\b'),
    ('TMS', r'\btms\b'),
    ('ERP', r'\berp\b'),
    ('SAP', r'\bsap\b'),
    ('Excel', r'excel|эксель|ексель'),
    ('Power BI / BI-системы', r'power\s?bi|\bbi\b|qlik|tableau|дашборд'),
    ('Бюджет / бюджетирование', r'бюджет'),
    ('KPI', r'\bkpi\b|кпэ|ключев\w* показател'),
    ('Оптимизация затрат', r'(оптимизац|снижени|сокращени)\w* (затрат|расход|издерж|стоимост|себестоимост)'),
    ('Склад / складская логистика', r'склад'),
    ('Транспорт / перевозки', r'перевоз|транспорт'),
    ('Запасы / товарные остатки', r'запас|остатк|оборачиваем'),
    ('Инвентаризация', r'инвентаризац'),
    ('Закупки / снабжение', r'закуп|снабжен'),
    ('Тендеры / выбор перевозчиков', r'тендер|выбор\w* перевозчик|подбор\w* перевозчик'),
    ('Автопарк / ГСМ', r'автопарк|парк\w* (тс|транспорт|автомобил)|гсм|путев\w* лист'),
    ('Планирование / прогнозирование, S&OP', r's&op|s&amp;op|прогнозир|планировани\w* (продаж|спроса|поставок|закупок|перевозок)'),
    ('ABC/XYZ-анализ', r'\babc\b|\bxyz\b'),
    ('Регламенты / стандарты / SOP', r'регламент|стандарт\w* (работ|операц)|\bsop\b'),
    ('Lean / бережливое производство', r'\blean\b|бережлив|кайдзен|kaizen|\b5s\b'),
    ('Документооборот', r'документооборот|первичн\w* документ|\bупд\b|\bттн\b|товаросопроводит'),
    ('Охрана труда / ТБ', r'охран\w* труда|техник\w* безопасност|промышленн\w* безопасност'),
    ('ВЭД', r'\bвэд\b|внешнеэкономич'),
    ('Таможня', r'таможен'),
    ('Incoterms', r'incoterms|инкотермс'),
    ('Международные перевозки', r'международн\w* (перевоз|логист|доставк)'),
    ('ЖД / контейнеры / мультимодальные', r'железнодорож|\bжд\b|ж/д|контейнер|мультимодал'),
    ('3PL / аутсорсинг логистики', r'\b3pl\b|аутсорс|логистическ\w* оператор'),
    ('Маркетплейсы', r'маркетплейс|wildberries|\bozon\b|озон|вайлдберриз'),
    ('АТИ / биржи грузов', r'\bати\b|ati\.su|грузовые биржи|биржи грузов'),
    ('Английский язык', r'английск|english'),
    ('Командировки', r'командиров'),
    ('Водительские права / личный авто', r'права категори|водительск\w* (прав|удостоверен)|личн\w* (авто|автомобил)'),
    ('Нефтегаз / промышленность', r'нефт|нефтегаз|промышленн\w* предприят'),
]
REQUIREMENTS = [(label, re.compile(rx, re.I)) for label, rx in REQUIREMENTS]


def token():
    value = os.environ.get('HH_APP_ACCESS_TOKEN', '')
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', value):
        raise SystemExit('::error title=HH skills::reason=missing_token')
    return value


def get(path, tok, retries=4):
    """GET api.hh.ru JSON. Returns (status, data). Retries on throttling/5xx."""
    status = None
    for attempt in range(retries):
        connection = None
        try:
            connection = http.client.HTTPSConnection('api.hh.ru', timeout=30)
            connection.request('GET', path, headers={'Authorization': 'Bearer ' + tok, 'User-Agent': UA,
                                                     'Accept': 'application/json'})
            response = connection.getresponse()
            raw = response.read(8 * 1024 * 1024 + 1)
            status = response.status
            if status == 200 and len(raw) <= 8 * 1024 * 1024:
                return 200, json.loads(raw)
            if status in (429, 500, 502, 503, 504):
                time.sleep(4 * (attempt + 1))
                continue
            return status, None
        except Exception:
            time.sleep(2 * (attempt + 1))
        finally:
            if connection:
                try:
                    connection.close()
                except Exception:
                    pass
    return status, None


def region_area_ids(tok):
    """Map target region name -> {'root': region id, 'ids': region id and all descendant ids}."""
    status, tree = get('/areas/' + RUSSIA, tok)
    result = {}
    if status != 200 or not isinstance(tree, dict):
        print(f'::warning title=HH skills::areas_status={status}')
        return result

    def collect(node):
        ids = {str(node.get('id'))}
        for child in node.get('areas') or []:
            ids |= collect(child)
        return ids

    for region in tree.get('areas') or []:
        name = region.get('name') or ''
        if any(key in name for key in TARGET_REGION_KEYS):
            result[name] = {'root': str(region.get('id')), 'ids': collect(region)}
    return result


def classify(name):
    """Group id for a management-level logistics title, else None."""
    title = (name or '').lower().replace('ё', 'е')
    if not title or not BOSS_RE.search(title) or EXCLUDE_RE.search(title):
        return None
    for group, _, rx, _ in GROUP_RE:
        if rx.search(title):
            return group
    return None


def search(query, area, tok, max_pages):
    """Relevance-ordered results; stop when a page no longer brings eligible titles."""
    found = []
    for page in range(max_pages):
        params = {'text': query, 'search_field': 'name', 'area': area, 'period': PERIOD_DAYS,
                  'per_page': 100, 'page': page}
        status, data = get('/vacancies?' + urlencode(params), tok)
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get('items'), list):
            print(f'::warning title=HH skills::search_status={status} page={page + 1}')
            break
        items = data['items']
        found.extend(items)
        eligible = sum(1 for item in items if classify(item.get('name')))
        if page + 1 >= int(data.get('pages') or 0) or eligible < 3:
            break
        time.sleep(0.3)
    return found


def norm_skill(name):
    return re.sub(r'\s+', ' ', name.strip().lower().replace('ё', 'е'))


def plain_text(description):
    text = re.sub(r'<[^>]+>', ' ', description or '')
    return re.sub(r'\s+', ' ', html.unescape(text)).lower().replace('ё', 'е')


def monthly_salary(vacancy):
    rng = vacancy.get('salary_range')
    if isinstance(rng, dict):
        salary = rng if (rng.get('mode') or {}).get('id') == 'MONTH' else None
    else:
        salary = vacancy.get('salary')
    if not isinstance(salary, dict) or salary.get('currency') != 'RUR':
        return None

    def ok(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 10000 <= v <= 5000000 else None
    low, high = ok(salary.get('from')), ok(salary.get('to'))
    if low is None and high is None:
        return None
    k = 0.87 if salary.get('gross') is True else 1.0  # gross -> net (13% NDFL) for comparability
    return (round(low * k) if low else None, round(high * k) if high else None)


def record(vid, vacancy, meta, group, regional):
    sal = monthly_salary(vacancy)
    text = plain_text(vacancy.get('description'))
    skills, seen = [], set()
    for s in vacancy.get('key_skills') or []:
        name = s.get('name') if isinstance(s, dict) else None
        if isinstance(name, str) and name.strip() and norm_skill(name) not in seen:
            seen.add(norm_skill(name))
            skills.append(name.strip())
    return {
        'id': vid, 'group': group, 'regional': regional,
        'name': (vacancy.get('name') or meta['name'])[:160],
        'employer': ((vacancy.get('employer') or {}).get('name') or meta['employer'])[:120],
        'area': ((vacancy.get('area') or {}).get('name') or meta['area'])[:80],
        'experience': (vacancy.get('experience') or {}).get('id'),
        'salary_net_from': sal[0] if sal else None,
        'salary_net_to': sal[1] if sal else None,
        'key_skills': skills[:40],
        'requirements': [i for i, (_, rx) in enumerate(REQUIREMENTS) if rx.search(text)],
        'roles': [r.get('name') for r in vacancy.get('professional_roles') or [] if isinstance(r, dict)][:3],
    }


def summarize(records, top=60):
    skills, display, req, exp = Counter(), defaultdict(Counter), Counter(), Counter()
    sal_from = [r['salary_net_from'] for r in records if r['salary_net_from']]
    sal_to = [r['salary_net_to'] for r in records if r['salary_net_to']]
    for r in records:
        for s in r['key_skills']:
            skills[norm_skill(s)] += 1
            display[norm_skill(s)][s] += 1
        for i in r['requirements']:
            req[REQUIREMENTS[i][0]] += 1
        if r['experience']:
            exp[r['experience']] += 1
    med = lambda v: int(statistics.median(v)) if v else None  # noqa: E731
    return {
        'cards': len(records),
        'with_key_skills': sum(1 for r in records if r['key_skills']),
        'top_key_skills': [[display[k].most_common(1)[0][0], c] for k, c in skills.most_common(top)],
        'requirement_mentions': [[label, req[label]] for label, _ in REQUIREMENTS],
        'experience': dict(exp),
        'salary_net_month': {'from_sample': len(sal_from), 'from_median': med(sal_from),
                             'to_sample': len(sal_to), 'to_median': med(sal_to)},
    }


def main():
    tok = token()
    started = time.time()
    regions = region_area_ids(tok)
    region_ids = set().union(*(r['ids'] for r in regions.values())) if regions else set()
    region_roots = [r['root'] for r in regions.values()]
    print(f'Target regions found: {sorted(regions)}')

    # 1. candidates from Russia-wide and regional searches, filtered by the strict title rule
    meta, group_of = {}, {}
    search_calls = 0
    for _, _, _, _, queries in GROUPS:
        for query in queries:
            for area in [RUSSIA] + region_roots:
                items = search(query, area, tok, max_pages=10 if area == RUSSIA else 3)
                search_calls += 1
                for item in items:
                    vid = str(item.get('id', ''))
                    group = classify(item.get('name'))
                    if not vid.isdigit() or not group or vid in meta:
                        continue
                    area_info = item.get('area') or {}
                    meta[vid] = {'name': (item.get('name') or '')[:160],
                                 'employer': ((item.get('employer') or {}).get('name') or '')[:120],
                                 'area': (area_info.get('name') or '')[:80],
                                 'area_id': str(area_info.get('id', ''))}
                    group_of[vid] = group
    found = Counter(group_of.values())
    found_regional = Counter(group_of[v] for v in meta if meta[v]['area_id'] in region_ids)
    print(f'Search done in {int(time.time() - started)}s: eligible={dict(found)} regional={dict(found_regional)}')

    # 2. per-group queues (regional first), merged round-robin so every group gets cards
    queues = []
    for group, _, _, cap in GROUP_RE:
        ids = [v for v in meta if group_of[v] == group]
        local = [v for v in ids if meta[v]['area_id'] in region_ids]
        rest = [v for v in ids if meta[v]['area_id'] not in region_ids]
        queues.append((local + rest)[:max(cap, len(local))])
    order = [v for batch in zip(*[q + [None] * (max(map(len, queues)) - len(q)) for q in queues]) for v in batch if v]

    records, statuses = [], Counter()
    for vid in order:
        if time.time() - started > TOTAL_BUDGET_SECONDS:
            print('::warning title=HH skills::time_budget_reached')
            break
        status, vacancy = get('/vacancies/' + vid, tok)
        statuses[status] += 1
        if status == 200 and isinstance(vacancy, dict):
            records.append(record(vid, vacancy, meta[vid], group_of[vid], meta[vid]['area_id'] in region_ids))
        time.sleep(0.15)
    print('Detail statuses:', dict(statuses))

    result = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'source': 'hh.ru API (vacancy cards)',
        'period_days': PERIOD_DAYS,
        'regions': sorted(regions),
        'requirement_labels': [label for label, _ in REQUIREMENTS],
        'eligible_found': dict(found),
        'eligible_found_regional': dict(found_regional),
        'groups': {g: {'label': label, **summarize([r for r in records if r['group'] == g])}
                   for g, label, _, _ in GROUP_RE},
        'regional': summarize([r for r in records if r['regional']]),
        'records': records,
    }
    with open(OUTPUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=0)

    for g, data in list(result['groups'].items()) + [('regional', result['regional'])]:
        print(f"\n=== {g}: cards={data['cards']} with_key_skills={data['with_key_skills']} "
              f"salary={data['salary_net_month']}")
        print('  skills:', '; '.join(f'{n} ({c})' for n, c in data['top_key_skills'][:25]))
    print(f'\nSaved {OUTPUT}: {len(records)} cards in {int(time.time() - started)}s')
    return 0 if records else 1


if __name__ == '__main__':
    raise SystemExit(main())
