#!/usr/bin/env python3
"""Read-only HH snapshot: key skills and requirements in management-level logistics vacancies.

Why a separate script: vacancy *search* results never contain ``key_skills`` (that is why
``top_skills`` in data/hh_*.json stays empty), so this script opens vacancy cards
(/vacancies/{id}) for head-of-logistics, warehouse, transport and supply-chain roles and counts:
  * key skills set by employers;
  * how often typical requirements are mentioned in vacancy descriptions;
  * experience and monthly salary ranges;
  * the same for Khanty-Mansiysk / Yamalo-Nenets / Tyumen regions.
Writes hh_skills_snapshot.json (uploaded as a workflow artifact) and prints a short summary.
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
DETAIL_BUDGET_SECONDS = 15 * 60
TARGET_REGION_KEYS = ('Ханты-Мансийский', 'Ямало-Ненецкий', 'Тюменская')

GROUPS = {
    'logistics_head': {
        'label': 'Руководитель / начальник отдела логистики, директор по логистике',
        'queries': ['руководитель отдела логистики', 'начальник отдела логистики', 'руководитель логистики',
                    'начальник логистики', 'директор по логистике', 'руководитель службы логистики',
                    'head of logistics'],
        'detail_cap': 700,
    },
    'warehouse_head': {
        'label': 'Начальник / руководитель склада',
        'queries': ['начальник склада', 'руководитель склада', 'директор склада'],
        'detail_cap': 300,
    },
    'transport_head': {
        'label': 'Руководитель транспортного отдела / транспортной логистики',
        'queries': ['руководитель транспортного отдела', 'начальник транспортного отдела',
                    'руководитель транспортной логистики', 'начальник транспортной логистики',
                    'начальник автоколонны'],
        'detail_cap': 150,
    },
    'scm_head': {
        'label': 'Цепи поставок (SCM)',
        'queries': ['руководитель цепи поставок', 'менеджер цепи поставок', 'директор по цепям поставок',
                    'supply chain manager', 'руководитель отдела планирования поставок'],
        'detail_cap': 150,
    },
}

MANAGER_RE = re.compile(r'руковод|начальник|директор|заведующ|управляющ|head|lead|manager|менеджер цеп', re.I)
EXCLUDE_RE = re.compile(r'продаж|sales|по работе с клиент|аккаунт|account|развити[ея] бизнеса|business development'
                        r'|маркетолог|рекрут|бухгалтер|юрист|программист|разработчик', re.I)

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


def search(query, area, tok):
    """All accessible search results for a vacancy-title query (HH caps the window at 2000)."""
    found = []
    for page in range(20):
        params = {'text': query, 'search_field': 'name', 'area': area, 'period': PERIOD_DAYS,
                  'per_page': 100, 'page': page}
        status, data = get('/vacancies?' + urlencode(params), tok)
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get('items'), list):
            print(f'::warning title=HH skills::search_status={status} page={page + 1}')
            break
        found.extend(data['items'])
        if page + 1 >= int(data.get('pages') or 0):
            break
        time.sleep(0.4)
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
    # convert gross ("до вычета налогов") to net with 13% NDFL for comparability
    k = 0.87 if salary.get('gross') is True else 1.0
    return (round(low * k) if low else None, round(high * k) if high else None)


class Stats:
    def __init__(self, label):
        self.label = label
        self.details = 0
        self.with_skills = 0
        self.skills = Counter()
        self.display = defaultdict(Counter)
        self.requirements = Counter()
        self.experience = Counter()
        self.roles = Counter()
        self.salary_from = []
        self.salary_to = []

    def add(self, vacancy):
        self.details += 1
        names = [s.get('name') for s in vacancy.get('key_skills') or [] if isinstance(s, dict)]
        names = [n for n in names if isinstance(n, str) and n.strip()]
        if names:
            self.with_skills += 1
        seen = {}
        for n in names:
            seen.setdefault(norm_skill(n), n.strip())  # first spelling in the card wins
        for key, original in seen.items():
            self.skills[key] += 1
            self.display[key][original] += 1
        text = plain_text(vacancy.get('description'))
        for label, rx in REQUIREMENTS:
            if rx.search(text):
                self.requirements[label] += 1
        exp = (vacancy.get('experience') or {}).get('id')
        if exp:
            self.experience[exp] += 1
        for role in vacancy.get('professional_roles') or []:
            if isinstance(role, dict) and role.get('name'):
                self.roles[role['name']] += 1
        sal = monthly_salary(vacancy)
        if sal:
            if sal[0]:
                self.salary_from.append(sal[0])
            if sal[1]:
                self.salary_to.append(sal[1])

    def as_dict(self, top=150):
        def med(values):
            return int(statistics.median(values)) if values else None
        return {
            'label': self.label,
            'details': self.details,
            'with_key_skills': self.with_skills,
            'top_key_skills': [[self.display[k].most_common(1)[0][0], c] for k, c in self.skills.most_common(top)],
            'requirement_mentions': [[label, self.requirements[label]] for label, _ in REQUIREMENTS],
            'experience': dict(self.experience),
            'professional_roles': self.roles.most_common(15),
            'salary_net_month': {'from_sample': len(self.salary_from), 'from_median': med(self.salary_from),
                                 'to_sample': len(self.salary_to), 'to_median': med(self.salary_to)},
        }


def eligible(name):
    return bool(name) and bool(MANAGER_RE.search(name)) and not EXCLUDE_RE.search(name)


def main():
    tok = token()
    started = time.time()
    regions = region_area_ids(tok)
    region_ids = set().union(*(r['ids'] for r in regions.values())) if regions else set()
    region_roots = [r['root'] for r in regions.values()]
    print(f'Target regions found: {sorted(regions)}')

    # 1. search: Russia-wide + target regions; each vacancy belongs to the first group that finds it
    owner, meta, found_counts = {}, {}, Counter()
    order = defaultdict(list)
    for group, cfg in GROUPS.items():
        for query in cfg['queries']:
            for area in [RUSSIA] + region_roots:
                for item in search(query, area, tok):
                    vid = str(item.get('id', ''))
                    if not vid.isdigit() or not eligible(item.get('name', '')):
                        continue
                    if vid not in owner:
                        owner[vid] = group
                        area_info = item.get('area') or {}
                        meta[vid] = {'name': item.get('name', '')[:160],
                                     'employer': ((item.get('employer') or {}).get('name') or '')[:120],
                                     'area': (area_info.get('name') or '')[:80],
                                     'area_id': str(area_info.get('id', ''))}
                        order[group].append(vid)
                        found_counts[group] += 1
    print('Search results (unique, management titles):', dict(found_counts))

    # 2. details: regional vacancies first, then the rest in search order, per-group caps
    stats = {g: Stats(cfg['label']) for g, cfg in GROUPS.items()}
    overall = Stats('Все группы')
    regional = Stats('ХМАО, ЯНАО, Тюменская область — все группы')
    regional_list = []
    queue = []
    for group, cfg in GROUPS.items():
        ids = order[group]
        local = [v for v in ids if meta[v]['area_id'] in region_ids]
        rest = [v for v in ids if meta[v]['area_id'] not in region_ids]
        queue += local + rest[:max(0, cfg['detail_cap'] - len(local))]
    statuses = Counter()
    for vid in queue:
        if time.time() - started > DETAIL_BUDGET_SECONDS:
            print('::warning title=HH skills::detail_time_budget_reached')
            break
        status, vacancy = get('/vacancies/' + vid, tok)
        statuses[status] += 1
        if status != 200 or not isinstance(vacancy, dict):
            continue
        group = owner[vid]
        stats[group].add(vacancy)
        overall.add(vacancy)
        if meta[vid]['area_id'] in region_ids:
            regional.add(vacancy)
            sal = monthly_salary(vacancy)
            regional_list.append({**{k: meta[vid][k] for k in ('name', 'employer', 'area')}, 'group': group,
                                  'salary_net_from': sal[0] if sal else None,
                                  'salary_net_to': sal[1] if sal else None,
                                  'experience': (vacancy.get('experience') or {}).get('name'),
                                  'key_skills': [s.get('name') for s in vacancy.get('key_skills') or []][:12]})
        time.sleep(0.25)
    print('Detail statuses:', dict(statuses))

    result = {
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'source': 'hh.ru API (vacancy cards)',
        'period_days': PERIOD_DAYS,
        'search_found': dict(found_counts),
        'groups': {g: s.as_dict() for g, s in stats.items()},
        'all_groups': overall.as_dict(top=250),
        'target_regions': {'regions': sorted(regions), **regional.as_dict(top=100),
                           'vacancies': regional_list[:120]},
    }
    with open(OUTPUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=1)

    # short human-readable summary in the log
    for g, s in list(stats.items()) + [('all', overall), ('regions', regional)]:
        d = s.as_dict(top=30)
        print(f"\n=== {d['label']}: cards={d['details']} with_key_skills={d['with_key_skills']} salary={d['salary_net_month']}")
        print('  skills:', '; '.join(f'{n} ({c})' for n, c in d['top_key_skills']))
    print(f'\nSaved {OUTPUT}')
    return 0 if overall.details else 1


if __name__ == '__main__':
    raise SystemExit(main())
