#!/usr/bin/env python3
"""Read-only HH snapshot: key skills, duties, requirements and conditions in
management-level logistics vacancies, plus a Markdown report for the resume.

Why a separate script: vacancy *search* results never contain ``key_skills`` (that is why
``top_skills`` in data/hh_*.json stays empty), so this script opens vacancy cards
(/vacancies/{id}) for head-of-logistics, warehouse, transport and supply-chain roles.

HH search is "smart": a phrase query can return unrelated management vacancies, so every
candidate must pass a strict title rule (a management word AND a logistics root) before its
card is opened. For each opened card the script stores a compact public record: title,
employer, city, experience, monthly salary, key skills, matched requirement labels, the
duty and requirement bullets parsed from the description ("Обязанности", "Требования"),
duty themes, condition flags (relocation, housing, rotation work, ...) and a few structured
fields (cover letter required, work format). Statistics can be recomputed offline.

Writes hh_skills_snapshot.json and hh_skills_report.md (Russian); prints a short summary.
``--report-only PATH`` rebuilds the report from an existing snapshot without calling HH.
Never prints credentials, response bodies or request URLs with tokens.
"""
import html
import http.client
import json
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlencode

UA = 'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'
RUSSIA = '113'
PERIOD_DAYS = 30
OUTPUT = 'hh_skills_snapshot.json'
REPORT = 'hh_skills_report.md'
PROFILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, 'research', 'hh_skills_profile.json')
TOTAL_BUDGET_SECONDS = 19 * 60
TARGET_REGION_KEYS = ('Ханты-Мансийский', 'Ямало-Ненецкий', 'Тюменская')
DEFAULT_WEIGHTS = {'logistics_head': 0.5, 'warehouse_head': 0.2, 'transport_head': 0.15, 'scm_head': 0.15}
MAX_BULLETS = 25
MAX_BULLET_CHARS = 240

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
GROUP_SHORT = {'logistics_head': 'Логистика', 'warehouse_head': 'Склад', 'transport_head': 'Транспорт',
               'scm_head': 'Снабжение / SCM'}
BOSS_RE = re.compile(BOSS, re.I)
GROUP_RE = [(g, label, re.compile(rx, re.I), cap) for g, label, rx, cap, _ in GROUPS]
# utility networks ("снабжение" of water/power) and non-logistics roles are not our market
EXCLUDE_RE = re.compile(r'продаж|sales|по работе с клиент|аккаунт|account|развити[ея] бизнеса|business development'
                        r'|маркетолог|рекрут|бухгалтер|юрист|программист|разработчик|преподавател|учител'
                        r'|(водо|электро|тепло|газо|энерго)снабж|сетей', re.I)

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

# Duty themes: what the employer asks the manager to do (regex over the duties section).
DUTY_THEMES = [
    ('Доставка и перевозки', r'доставк|перевоз|транспортировк|экспедирован|рейс'),
    ('Работа с перевозчиками и ТК', r'перевозчик|транспортн\w* компани|\bтк\b(?! рф)|экспедитор|логистическ\w* (оператор|партнер|компани)|подрядчик'),
    ('Тендеры, поиск и выбор подрядчиков', r'тендер|конкурс|котировк|(выбор|поиск|подбор|отбор)\w* (новых )?(перевозчик|подрядчик|поставщик|контрагент|транспортн)'),
    ('Маршрутизация и загрузка транспорта', r'маршрут|загрузк\w* (транспорт|тс|машин|автомобил)|планировани\w* (рейс|перевоз|доставк|отгрузок)|график\w* (доставк|отгруз|рейс)'),
    ('Склад: приёмка, хранение, отгрузка', r'склад|приемк|отгрузк|хранени|комплектац|сборк\w* заказ|размещени|погрузо|разгруз'),
    ('Учёт, инвентаризация, сохранность ТМЦ', r'инвентаризац|учет|остатк|пересорт|недостач|сохранност|тмц|материальн\w* ответствен'),
    ('Запасы и пополнение', r'запас|пополнени|оборачиваем|неликвид|затоварив|дефицит'),
    ('Закупки, снабжение, поставщики', r'закуп|снабжени|поставщик|потребност\w* в (материал|товар|тмц|ресурс)'),
    ('Планирование поставок, прогноз, S&OP', r'планировани\w* (поставок|закупок|запасов|спроса|продаж|потребност)|прогноз|s&op|(график|план)\w* поставок'),
    ('Бюджет и затраты на логистику', r'бюджет|затрат|(?<!приходно-)расход|издерж|себестоимост|экономи|стоимост\w* (доставк|логист|перевоз|хранен)|тариф'),
    ('KPI и показатели эффективности', r'\bkpi\b|кпэ|показател|метрик|эффективност|производительност|продуктивност|\bsla\b|otif'),
    ('Отчётность и аналитика', r'отчет|аналитик|анализ|мониторинг|дашборд|power bi'),
    ('Регламенты, процессы, стандарты', r'регламент|бизнес-процесс|(описани|выстраивани|построени|разработк|настройк|организаци)\w* (\w+ )?процесс|стандарт|инструкц|\bsop\b|политик|положени|методолог'),
    ('Оптимизация и повышение эффективности', r'оптимиз|улучшени|повышени\w* (эффективност|производительност|качеств)|(сниж|сокра[тщ])\w* (\w+ )?(затрат|расход|издерж|потер|сроков|стоимост|себестоимост)|бережлив|\blean\b'),
    ('Системы: WMS, TMS, 1С, ERP, автоматизация', r'\bwms\b|\btms\b|\berp\b|(?<![\w])1\s?[сc](?![а-яa-z])|автоматизац|цифровиз|информационн\w* систем|внедрени\w* (систем|программ)'),
    ('Руководство подразделением и персоналом', r'(руковод|возглав)\w* (\w+ )?(отдел|подразделен|служб|персонал|сотрудник|коллектив|команд|склад|направлен|работ|логистик)|управлени\w* (персонал|сотрудник|коллектив|команд|отдел|подразделен|служб)|подчиненн|организаци\w* работы'),
    ('Подбор, обучение, адаптация, мотивация', r'подбор\w* (персонал|сотрудник|кадр|кандидат|водител)|найм|обучени|адаптац|наставни|мотивац|аттестац|кадров\w* резерв|развити\w* (персонал|сотрудник|команд)'),
    ('Взаимодействие с подразделениями и клиентами', r'взаимодейств|коммуникац|координ|кросс-функциональн|смежн\w* (подразделен|отдел|служб)|(работ|общени|переговор)\w* с (клиент|покупател|контрагент)|обращени\w* (клиент|покупател)'),
    ('Договоры и документооборот', r'договор|контракт|документ|\bупд\b|\bттн\b|первичн|доверенност'),
    ('Претензии, возвраты, рекламации', r'претензи|возврат|рекламаци|брак|штраф|урегулировани\w* (спор|разноглас)'),
    ('Автопарк: ТО, ремонт, ГСМ, водители', r'автопарк|парк\w* (тс|автомобил|техник|транспорт)|техническ\w* (обслуживан|состояни)|ремонт|гсм|топлив|водител|путев\w* лист|тахограф|глонасс'),
    ('Охрана труда и техника безопасности', r'охран\w* труда|техник\w* безопасност|пожарн\w* безопасност|промышленн\w* безопасност|\bот и тб\b|\bтб\b'),
    ('ВЭД, таможня, международные перевозки', r'\bвэд\b|внешнеэкономич|таможен|импорт|экспорт|incoterms|инкотермс|международн'),
    ('ЖД, контейнеры, мультимодальные', r'железнодорож|\bжд\b|ж/д|\bржд\b|контейнер|мультимодал|морск|авиаперевоз|вагон'),
    ('Маркетплейсы и e-commerce', r'маркетплейс|wildberries|\bozon\b|озон|вайлдберриз|фулфилмент|fulfil|e-commerce|интернет-магазин|последн\w* мил'),
    ('Стратегия, развитие, проекты', r'стратеги|развити\w* (логистик|склад|сети|направлен|инфраструктур|транспорт)|концепци|масштабирован|(открыт|открыл|запуск|запуст)\w* (\w+ ){0,2}(нов\w+ )?(склад|филиал|рц|распределительн|проект|направлен|сет)|проект'),
    ('Сроки и качество сервиса', r'срок|своевременн|уровн\w* сервиса|качеств\w* (сервис|обслуживан|доставк|логист)|точно в срок'),
    ('Нефтегаз: МТР, месторождения, северный завоз', r'месторожден|северн\w* завоз|зимник|\bмтр\b|материально-техническ|буров|нефт'),
    ('Аренда и содержание складов, помещений', r'аренд\w* (\w+ )?(склад|помещен|площад|офис|территор|здан)|содержани\w* (склад|помещен|территор)|эксплуатаци\w* (склад|здан|помещен)'),
    ('3PL и аутсорсинг логистики', r'\b3pl\b|аутсорс|логистическ\w* оператор'),
]
DUTY_THEMES = [(label, re.compile(rx, re.I)) for label, rx in DUTY_THEMES]

# How duties are phrased: canonical action from the first word of a duty bullet.
ACTIONS = [
    ('Организация', r'организ'), ('Контроль', r'контрол|проверк|проверя'), ('Управление', r'управл'),
    ('Руководство', r'руковод'), ('Планирование', r'планир|спланир'), ('Оптимизация', r'оптимиз'),
    ('Взаимодействие', r'взаимодейств'), ('Разработка', r'разраб'), ('Ведение', r'ведени|вести\b|ведет'),
    ('Обеспечение', r'обеспеч'), ('Анализ', r'анализ|проанализ|аналитик'), ('Участие', r'участ'),
    ('Координация', r'координ'), ('Формирование', r'формир|сформир'),
    ('Подбор и обучение', r'подбор|подбир|найм|обуч|адапт|наставн'), ('Внедрение', r'внедр'),
    ('Мониторинг', r'монитор|отслежив'), ('Согласование', r'соглас'),
    ('Построение и развитие', r'постро|строит|развит|развива|создан|созда'),
    ('Поиск и выбор', r'поиск|искать|выбор|выбира|отбор'), ('Заключение договоров', r'заключ'),
    ('Проведение', r'провед|провод'), ('Подготовка и составление', r'подготов|готов|составл|состав'),
    ('Расчёт и оценка', r'расч|рассчит|оценк|оценив'), ('Снижение затрат и сроков', r'сниж|сократ|сокращ|минимиз'),
    ('Повышение и улучшение', r'повыш|повыс|улучш'), ('Отчётность', r'отчет|отчит'),
    ('Работа с …', r'работ'), ('Обработка', r'обработ'), ('Распределение', r'распредел'),
]
ACTIONS = [(label, re.compile('^(?:' + rx + ')', re.I)) for label, rx in ACTIONS]

# Conditions offered (regex over the whole description).
CONDITIONS = [
    ('Помощь с переездом / релокационный пакет', r'релокац|(компенсац|оплат|помощ|содейств|возмещ)\w* (\w+ )?(переезд|аренд|жиль|проживан)|переезд\w* за счет|подъемн'),
    ('Рассматривают кандидатов из других регионов', r'готов\w* (к )?переезд|кандидат\w* из других (регион|город)|рассмотр\w* (\w+ )?кандидат\w* из|из других регионов'),
    ('Жильё от компании', r'служебн\w* (жиль|квартир)|предоставл\w* (жиль|общежит|квартир)|проживани\w* за счет|общежити'),
    ('Вахта', r'вахт'),
    ('Служебный авто / компенсация ГСМ', r'служебн\w* (автомобил|транспорт|авто\b)|компенсац\w* (гсм|топлив|бензин|использован\w* личн)'),
    ('ДМС', r'\bдмс\b|добровольн\w* медицинск'),
    ('Северные надбавки / районный коэффициент', r'северн\w* (надбав|коэффиц)|районн\w* коэфф|\bрксв?\b|приравненн'),
    ('Премии и бонусы', r'преми|бонус'),
    ('Оформление по ТК РФ', r'тк рф|трудов\w* кодекс|официальн\w* (оформлен|трудоустр)'),
    ('Обучение за счёт компании', r'обучени\w* за счет|корпоративн\w* (обучени|университет)|оплачиваем\w* обучени'),
    ('Гибрид / удалёнка', r'гибридн|удаленн|удаленк'),
]
CONDITIONS = [(label, re.compile(rx, re.I)) for label, rx in CONDITIONS]

# Section headings inside descriptions (matched at the start of a short heading line).
SECTIONS = [
    ('duties', r'(?:(?:ваши|ваша|основн\w*|ключев\w*|главн\w*|должностн\w*|ежедневн\w*|рабоч\w*|ваш)\s+)*'
               r'(?:обязанност|задач|функци|зон\w* ответствен|круг обязанност|ответственност|функционал'
               r'|чем (?:предстоит|нужно|надо|будете|вы будете|тебе предстоит|вам предстоит|предстоит|ты будешь)'
               r'|что (?:нужно|предстоит|надо|будет нужно|вы будете|будете|ты будешь|придется) (?:делать|сделать)'
               r'|что (?:нужно|надо|предстоит) будет (?:делать|сделать)|круг задач|что делать|вам предстоит|тебе предстоит'
               r'|предстоит|ваша роль|чем заниматься|фронт работ|описание работы)'),
    ('requirements', r'(?:(?:наши|основн\w*|ключев\w*|обязательн\w*|минимальн\w*)\s+)*'
                     r'(?:требовани|ожидаем|ожидани|мы ожидаем|что мы ожидаем|что мы ждем|мы ждем|ждем от|кого мы ищем'
                     r'|мы ищем|вы нам подходите|вы подходите|нам важно|для нас важно|что для нас важно|что важно'
                     r'|необходим|квалификаци|кандидат|будет плюсом|будет преимуществом|преимуществом будет|желательн'
                     r'|приветствуется|наш идеальн|идеальн\w* кандидат|о вас|что нужно|навыки|опыт и навыки|профиль кандидата'
                     r'|кого ищем|от вас потребуется|что потребуется|вам потребуется|требуется от вас|мы хотим|хотим видеть'
                     r'|ждем от вас|что ожидаем|ваш опыт|ваши навыки|ваши знания|если у вас|подходите, если|вам подойдет'
                     r'|личные качества|обязательно)'),
    ('conditions', r'(?:(?:наши|основн\w*)\s+)*(?:услови|мы предлагаем|что мы предлагаем|предлагаем|компания предлагает|что предлагаем|что мы даем'
                   r'|мы даем|мы гарантируем|гарантируем|почему мы|почему стоит|что вы получите|вы получите|что получишь'
                   r'|бонусы|льготы|социальн\w* пакет|соцпакет|график|оплата|зарплата|заработная плата|доход|мотивация'
                   r'|компенсаци|преимущества работы|плюсы работы|что ждет|что вас ждет|вас ждет|у нас|бонусы и льготы)'),
    ('about', r'(?:о компании|о нас|кто мы|компания|наша компания|о проекте|о команде)'),
]
SECTIONS = [(kind, re.compile(rx)) for kind, rx in SECTIONS]
BLOCK_TAGS = {'p', 'div', 'li', 'ul', 'ol', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'tr', 'table', 'section',
              'article', 'blockquote'}
MARKER_RE = re.compile(r'^\s*(?:[-–—•·*●▪◦►✓✔☑➤→✅🔹🔸▫]+|\d{1,2}[.)])\s*')
LEAD_RE = re.compile(r'^[^0-9a-zа-яё]+', re.I)
INLINE_SPLIT_RE = re.compile(r'(?:^|\s)[-–—•·●▪]\s')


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


def norm(text):
    return re.sub(r'\s+', ' ', (text or '').strip().lower().replace('ё', 'е'))


def norm_skill(name):
    return norm(name)


def plain_text(description):
    text = re.sub(r'<[^>]+>', ' ', description or '')
    return re.sub(r'\s+', ' ', html.unescape(text)).lower().replace('ё', 'е')


class _Lines(HTMLParser):
    """HTML description -> list of (text, is_list_item, bold_share) lines."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.buf = [], []
        self.in_li = self.bold = 0
        self.li_line = False

    def _flush(self):
        text = re.sub(r'\s+', ' ', ''.join(t for t, _ in self.buf)).strip()
        if text:
            bold = sum(len(t.strip()) for t, b in self.buf if b)
            self.lines.append((text, self.li_line, min(1.0, bold / len(text))))
        self.buf = []
        self.li_line = bool(self.in_li)

    def handle_starttag(self, tag, attrs):
        if tag in ('strong', 'b'):
            self.bold += 1
        elif tag in BLOCK_TAGS:
            self._flush()
            if tag == 'li':
                self.in_li += 1
                self.li_line = True

    def handle_endtag(self, tag):
        if tag in ('strong', 'b'):
            self.bold = max(0, self.bold - 1)
        elif tag in BLOCK_TAGS:
            self._flush()
            if tag == 'li':
                self.in_li = max(0, self.in_li - 1)
                self.li_line = bool(self.in_li)

    def handle_data(self, data):
        self.buf.append((data, self.bold > 0))

    def close(self):
        super().close()
        self._flush()


def heading(text, is_li, bold):
    """(section kind, inline rest) when the line is a section heading, else (None, '')."""
    raw = LEAD_RE.sub('', text).strip()
    match = re.match(r'^([^:]{2,60}):\s*(.*)$', raw)
    head, rest = (match.group(1), match.group(2)) if match else (raw, '')
    head_low = norm(head).strip(' ?!.')
    if not head_low or len(head_low) > 60:
        return None, ''
    shaped = bool(match) or bold >= 0.6 or (not is_li and len(head_low.split()) <= 3 and not raw.endswith('.'))
    if not shaped or (is_li and bold < 0.6 and not match):
        return None, ''
    for kind, rx in SECTIONS:
        if rx.match(head_low):
            return kind, rest.strip()
    return None, ''


def split_items(text):
    parts = [text]
    if len(INLINE_SPLIT_RE.findall(text)) >= 2:
        parts = INLINE_SPLIT_RE.split(text)
    elif text.count(';') >= 2:
        parts = text.split(';')
    items = []
    for part in parts:
        part = MARKER_RE.sub('', part).strip(' \t;,.')
        if len(part) >= 6:
            items.append(part[0].upper() + part[1:])
    return items


def description_sections(description):
    """Bullets of the duties / requirements / conditions sections of an HTML description."""
    parser = _Lines()
    try:
        parser.feed(description or '')
        parser.close()
    except Exception:
        return {'duties': [], 'requirements': [], 'conditions': []}
    sections = {'duties': [], 'requirements': [], 'conditions': []}
    current = None
    for text, is_li, bold in parser.lines:
        kind, rest = heading(text, is_li, bold)
        if kind:
            current = kind
            if rest and kind in sections:
                sections[kind].extend(split_items(rest))
            continue
        if current in sections:
            sections[current].extend(split_items(text))
    return sections


def action_of(item):
    first = norm(LEAD_RE.sub('', item)).split(' ')[0] if item else ''
    for i, (_, rx) in enumerate(ACTIONS):
        if rx.match(first):
            return i
    return None


def clip(items):
    out = []
    for item in items[:MAX_BULLETS]:
        out.append(item if len(item) <= MAX_BULLET_CHARS else item[:MAX_BULLET_CHARS - 1].rstrip() + '…')
    return out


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


def ids_of(value):
    if isinstance(value, dict):
        value = [value]
    return [str(v.get('id')) for v in value or [] if isinstance(v, dict) and v.get('id')][:5]


def record(vid, vacancy, meta, group, regional):
    sal = monthly_salary(vacancy)
    description = vacancy.get('description') or ''
    text = plain_text(description)
    skills, seen = [], set()
    for s in vacancy.get('key_skills') or []:
        name = s.get('name') if isinstance(s, dict) else None
        if isinstance(name, str) and name.strip() and norm_skill(name) not in seen:
            seen.add(norm_skill(name))
            skills.append(name.strip())
    sections = description_sections(description)
    duties = sections['duties']
    duties_source = 'description' if duties else None
    if not duties and meta.get('snippet_duties'):
        sentences = re.split(r'(?<=[.;!?])\s+', meta['snippet_duties'])
        duties, duties_source = [i for s in sentences for i in split_items(s)], 'snippet'
    duty_text = norm(' ; '.join(duties))
    actions = sorted({a for a in (action_of(d) for d in duties) if a is not None})
    languages = []
    for lang in vacancy.get('languages') or []:
        if isinstance(lang, dict) and lang.get('name'):
            level = (lang.get('level') or {}).get('name') or ''
            languages.append((lang['name'] + (' — ' + level if level else ''))[:60])
    return {
        'id': vid, 'group': group, 'regional': regional,
        'name': (vacancy.get('name') or meta['name'])[:160],
        'employer': ((vacancy.get('employer') or {}).get('name') or meta['employer'])[:120],
        'area': ((vacancy.get('area') or {}).get('name') or meta['area'])[:80],
        'published': str(vacancy.get('published_at') or '')[:10] or None,
        'experience': (vacancy.get('experience') or {}).get('id'),
        'salary_net_from': sal[0] if sal else None,
        'salary_net_to': sal[1] if sal else None,
        'key_skills': skills[:40],
        'requirements': [i for i, (_, rx) in enumerate(REQUIREMENTS) if rx.search(text)],
        'roles': [r.get('name') for r in vacancy.get('professional_roles') or [] if isinstance(r, dict)][:3],
        'duties': clip(duties),
        'duties_source': duties_source,
        'duty_themes': [i for i, (_, rx) in enumerate(DUTY_THEMES) if duty_text and rx.search(duty_text)],
        'actions': actions,
        'reqs': clip(sections['requirements']),
        'conditions': [i for i, (_, rx) in enumerate(CONDITIONS) if rx.search(text)],
        'work_format': ids_of(vacancy.get('work_format')),
        'fly_in_fly_out': bool(vacancy.get('fly_in_fly_out_duration')),
        'letter_required': bool(vacancy.get('response_letter_required')),
        'has_test': bool(vacancy.get('has_test')),
        'languages': languages[:4],
        'driver_license': ids_of(vacancy.get('driver_license_types')),
    }


def summarize(records, top=60):
    skills, display, req, exp = Counter(), defaultdict(Counter), Counter(), Counter()
    themes, actions, conditions = Counter(), Counter(), Counter()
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
        for i in r.get('duty_themes') or []:
            themes[DUTY_THEMES[i][0]] += 1
        for i in r.get('actions') or []:
            actions[ACTIONS[i][0]] += 1
        for i in r.get('conditions') or []:
            conditions[CONDITIONS[i][0]] += 1
    med = lambda v: int(statistics.median(v)) if v else None  # noqa: E731
    return {
        'cards': len(records),
        'with_key_skills': sum(1 for r in records if r['key_skills']),
        'with_duties': sum(1 for r in records if r.get('duties')),
        'with_duties_from_description': sum(1 for r in records if r.get('duties_source') == 'description'),
        'with_reqs': sum(1 for r in records if r.get('reqs')),
        'top_key_skills': [[display[k].most_common(1)[0][0], c] for k, c in skills.most_common(top)],
        'requirement_mentions': [[label, req[label]] for label, _ in REQUIREMENTS],
        'duty_themes': [[label, themes[label]] for label, _ in DUTY_THEMES],
        'duty_actions': [[label, c] for label, c in actions.most_common()],
        'conditions': [[label, conditions[label]] for label, _ in CONDITIONS],
        'letter_required': sum(1 for r in records if r.get('letter_required')),
        'has_test': sum(1 for r in records if r.get('has_test')),
        'fly_in_fly_out': sum(1 for r in records if r.get('fly_in_fly_out')),
        'experience': dict(exp),
        'salary_net_month': {'from_sample': len(sal_from), 'from_median': med(sal_from),
                             'to_sample': len(sal_to), 'to_median': med(sal_to)},
    }


# ---------------------------------------------------------------- report (Russian, Markdown)

def load_profile(path=PROFILE):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def pct(part, whole):
    return f'{round(100 * part / whole)}%' if whole else '—'


def cell(text):
    return str(text).replace('|', '/').replace('\n', ' ')


def weighted_ranking(records, weights):
    """Skill -> weighted share of vacancies with key skills across groups, plus raw counts."""
    with_skills = Counter(r['group'] for r in records if r['key_skills'])
    share, count, display = defaultdict(float), Counter(), defaultdict(Counter)
    for r in records:
        if not r['key_skills'] or not with_skills[r['group']]:
            continue
        for s in r['key_skills']:
            k = norm_skill(s)
            share[k] += weights.get(r['group'], 0) / with_skills[r['group']]
            count[k] += 1
            display[k][s] += 1
    ranked = sorted(share, key=lambda k: (-share[k], -count[k], k))
    return [(display[k].most_common(1)[0][0], share[k], count[k]) for k in ranked], sum(with_skills.values())


def duty_theme_shares(records, weights):
    """Theme label -> max(weighted share across groups, regional share) among vacancies with duties."""
    groups = [g for g, _, _, _ in GROUP_RE]
    den = {g: sum(1 for r in records if r['group'] == g and r.get('duties')) for g in groups}
    regional = [r for r in records if r['regional'] and r.get('duties')]
    shares = {}
    for i, (label, _) in enumerate(DUTY_THEMES):
        weighted = sum(weights.get(g, 0) * sum(1 for r in records if r['group'] == g and i in (r.get('duty_themes') or []))
                       / den[g] for g in groups if den[g])
        reg = sum(1 for r in regional if i in (r.get('duty_themes') or [])) / len(regional) if regional else 0
        shares[label] = max(weighted, reg)
    return shares


def examples(records, theme_index, limit=2):
    """Typical duty bullets for a theme: an action word first and the theme early in the phrase."""
    rx, scored = DUTY_THEMES[theme_index][1], []
    for r in records:
        if r['group'] != 'logistics_head' or theme_index not in (r.get('duty_themes') or []):
            continue
        for d in r.get('duties') or []:
            match = rx.search(norm(d))
            if match and 30 <= len(d) <= 110 and action_of(d) is not None and not d.endswith(':'):
                scored.append((match.start() > 40, not r['regional'], match.start(), len(d), r['employer'], d))
    picked, employers = [], set()
    for *_, employer, d in sorted(scored):
        if employer not in employers:
            picked.append(d)
            employers.add(employer)
        if len(picked) >= limit:
            break
    return picked


def build_report(result, profile):
    records = result.get('records') or []
    weights = profile.get('weights') or DEFAULT_WEIGHTS
    groups = [g for g, _, _, _ in GROUP_RE]
    by_group = {g: [r for r in records if r['group'] == g] for g in groups}
    regional = [r for r in records if r['regional']]
    date = str(result.get('generated_at', ''))[:10]
    lines = [f'# Навыки и задачи в вакансиях руководителей логистики — hh.ru, {date}', '']
    total_duties = sum(1 for r in records if r.get('duties'))
    lines += [f"Снимок за {result.get('period_days', PERIOD_DAYS)} дней по России; приоритетные регионы: "
              f"{', '.join(result.get('regions') or []) or '—'}.",
              f'Открыто карточек: {len(records)} — ' + ', '.join(
                  f'{GROUP_SHORT[g].lower()} {len(by_group[g])}' for g in groups)
              + f'; из них в приоритетных регионах {len(regional)}.',
              f"С ключевыми навыками: {sum(1 for r in records if r['key_skills'])}; "
              f"с разобранным разделом «Обязанности»: {total_duties} (из полного описания — "
              f"{sum(1 for r in records if r.get('duties_source') == 'description')}, остальные — "
              "из краткого описания в поиске).", '']

    # 1. key skills
    summary_at = len(lines)
    verdict = ''
    ranking, with_skills = weighted_ranking(records, weights)
    current = [s for s in profile.get('current_skills') or [] if isinstance(s, str)]
    current_norm = {norm_skill(s) for s in current}
    can_claim = {norm_skill(s) for s in profile.get('can_claim') or [] if isinstance(s, str)}
    never = {norm_skill(s) for s in profile.get('never_claim') or [] if isinstance(s, str)}
    position = {norm_skill(name): i + 1 for i, (name, _, _) in enumerate(ranking)}
    counts_by_name = {norm_skill(name): count for name, _, count in ranking}
    wtxt = ', '.join(f"{GROUP_SHORT.get(g, g).lower()} {round(100 * w)}%" for g, w in weights.items())
    lines += ['## 1. Ключевые навыки — взвешенный рейтинг', '',
              f'Вес групп: {wtxt}. Доля — среди вакансий, где работодатель заполнил навыки ({with_skills}).',
              'Отметки: ✓ — уже в резюме; + — подтверждён опытом, можно добавить; ✗ — не заявлять (нет опыта).', '',
              '| # | Навык | Доля (взвеш.) | Вакансий | В резюме |', '|---|---|---|---|---|']
    for i, (name, share, count) in enumerate(ranking[:40], 1):
        k = norm_skill(name)
        mark = '✓' if k in current_norm else '+' if k in can_claim else '✗' if k in never else ''
        lines.append(f'| {i} | {cell(name)} | {round(100 * share)}% | {count} | {mark} |')
    lines.append('')
    if current:
        theme_share = duty_theme_shares(records, weights)
        skill_themes = profile.get('skill_themes') or {}
        top40 = {norm_skill(n) for n, _, _ in ranking[:40]}
        inside = [s for s in current if norm_skill(s) in top40]
        lines += [f'**Текущий список в резюме ({len(current)} навыков):** в топ-40 — {len(inside)}.']
        weak, notes = [], []
        for s in current:
            k = norm_skill(s)
            if k in top40:
                continue
            place = f'{position[k]}-е место, {counts_by_name[k]} вак.' if k in position else 'нет в выборке'
            theme = skill_themes.get(s)
            share = theme_share.get(theme)
            if theme and share is not None:
                notes.append(f'{s} ({place}; в задачах «{theme}» — {round(100 * share)}%)')
            else:
                notes.append(f'{s} ({place})')
            # weak = far down the skill ranking AND rare in duties (weighted or regional share)
            if (position.get(k, 10 ** 6) > 60) and (share is None or share < 0.15):
                weak.append(s)
        lines.append(f"- Ниже топ-40: {'; '.join(notes) if notes else 'нет'}.")
        candidates = [n for n, _, _ in ranking[:40] if norm_skill(n) in can_claim and norm_skill(n) not in current_norm]
        unknown = [f'{n} ({c})' for n, _, c in ranking[:40]
                   if norm_skill(n) not in current_norm | can_claim | never]
        lines.append(f"- Можно добавить (подтверждено опытом, топ-40): {'; '.join(candidates) if candidates else 'нет'}.")
        if unknown:
            lines.append(f"- Частые навыки, по которым опыт не проверен: {'; '.join(unknown)}. "
                         'Добавлять только при реальном опыте (и внести в can_claim профиля).')
        if weak and candidates:
            pairs = [f'{w} → {c}' for w, c in zip(weak, candidates)]
            verdict = f"предлагаемые замены: {'; '.join(pairs)}"
            lines.append(f"- **Предлагаемые замены:** {'; '.join(pairs)}.")
        else:
            verdict = 'замены не нужны'
            lines.append('- **Замены не нужны:** все навыки списка либо в топ-60 рейтинга, '
                         'либо их тема встречается в задачах не реже 15% (взвешенно или в регионе).')
        lines.append('')
        top20 = [n for n, _, _ in ranking[:20]]
        in_top20 = sum(1 for n in top20 if norm_skill(n) in current_norm)
        verdict = f'из 20 самых частых навыков в резюме {in_top20}; ' + verdict

    # 2. duties
    lines += ['## 2. Задачи из описаний вакансий (раздел «Обязанности»)', '',
              'Доля — среди вакансий группы, где удалось выделить обязанности.', '',
              '| Задача | ' + ' | '.join(GROUP_SHORT[g] for g in groups) + ' | Регион | Пример формулировки |',
              '|---|' + '---|' * (len(groups) + 2)]
    denominators = {g: sum(1 for r in by_group[g] if r.get('duties')) for g in groups}
    denominators['regional'] = sum(1 for r in regional if r.get('duties'))
    counts = {g: Counter(i for r in by_group[g] for i in r.get('duty_themes') or []) for g in groups}
    counts['regional'] = Counter(i for r in regional for i in r.get('duty_themes') or [])
    order = sorted(range(len(DUTY_THEMES)), key=lambda i: -(counts['logistics_head'][i] / (denominators['logistics_head'] or 1)))
    for i in order:
        shares = [pct(counts[g][i], denominators[g]) for g in groups + ['regional']]
        sample = ' / '.join(f'«{cell(e)}»' for e in examples(records, i, 1))
        lines.append(f'| {DUTY_THEMES[i][0]} | ' + ' | '.join(shares) + f' | {sample} |')
    lines += ['', 'Вакансий с разобранными обязанностями: ' + ', '.join(
        f'{GROUP_SHORT[g].lower()} {denominators[g]}' for g in groups) + f", регион {denominators['regional']}.", '']

    # 3. phrasing
    logi = by_group['logistics_head']
    base = denominators['logistics_head']
    acts = Counter(i for r in logi for i in r.get('actions') or [])
    if acts:
        lines += ['## 3. Как работодатели формулируют задачи (первое слово пункта, руководитель логистики)', '',
                  ' · '.join(f'{ACTIONS[i][0]} — {pct(c, base)}' for i, c in acts.most_common(15)), '']

    # 4. requirements
    lines += ['## 4. Требования в текстах вакансий', '',
              '| Требование | ' + ' | '.join(GROUP_SHORT[g] for g in groups) + ' | Регион |',
              '|---|' + '---|' * (len(groups) + 1)]
    req_counts = {g: Counter(i for r in by_group[g] for i in r['requirements']) for g in groups}
    req_counts['regional'] = Counter(i for r in regional for i in r['requirements'])
    sizes = {g: len(by_group[g]) for g in groups}
    sizes['regional'] = len(regional)
    for i in sorted(range(len(REQUIREMENTS)), key=lambda i: -req_counts['logistics_head'][i]):
        lines.append(f'| {REQUIREMENTS[i][0]} | ' + ' | '.join(
            pct(req_counts[g][i], sizes[g]) for g in groups + ['regional']) + ' |')
    lines.append('')

    # 5. conditions and response format
    lines += ['## 5. Условия и формат отклика', '', '| Показатель | ' + ' | '.join(GROUP_SHORT[g] for g in groups)
              + ' | Регион |', '|---|' + '---|' * (len(groups) + 1)]
    cond_counts = {g: Counter(i for r in by_group[g] for i in r.get('conditions') or []) for g in groups}
    cond_counts['regional'] = Counter(i for r in regional for i in r.get('conditions') or [])
    for i, (label, _) in enumerate(CONDITIONS):
        lines.append(f'| {label} | ' + ' | '.join(pct(cond_counts[g][i], sizes[g]) for g in groups + ['regional']) + ' |')
    for key, label in (('letter_required', 'Сопроводительное письмо обязательно'), ('has_test', 'Тест при отклике'),
                       ('fly_in_fly_out', 'Вахта (поле hh)')):
        vals = [pct(sum(1 for r in by_group[g] if r.get(key)), sizes[g]) for g in groups]
        vals.append(pct(sum(1 for r in regional if r.get(key)), sizes['regional']))
        lines.append(f'| {label} | ' + ' | '.join(vals) + ' |')
    lines.append('')

    # 6. salaries
    lines += ['## 6. Зарплата на руки, медианы (₽ в месяц)', '', '| Группа | От | До | Вакансий с зарплатой |',
              '|---|---|---|---|']
    for key, rows in [(GROUP_SHORT[g], by_group[g]) for g in groups] + [('Регион', regional)]:
        lo = [r['salary_net_from'] for r in rows if r['salary_net_from']]
        hi = [r['salary_net_to'] for r in rows if r['salary_net_to']]
        fmt = lambda v: f'{int(statistics.median(v)):,}'.replace(',', ' ') if v else '—'  # noqa: E731
        lines.append(f'| {key} | {fmt(lo)} | {fmt(hi)} | {max(len(lo), len(hi))} |')
    logi_duties = [r for r in by_group['logistics_head'] if r.get('duties')]
    top_duties = Counter(i for r in logi_duties for i in r.get('duty_themes') or []).most_common(6)
    summary = ['## Итог месяца', '']
    if verdict:
        summary.append(f'- Навыки: {verdict}.')
    if logi_duties:
        summary.append('- Самые частые задачи руководителя логистики: ' + '; '.join(
            f'{DUTY_THEMES[i][0].lower()} — {pct(c, len(logi_duties))}' for i, c in top_duties) + '.')
    reloc = next((i for i, (label, _) in enumerate(CONDITIONS) if label.startswith('Помощь с переездом')), None)
    if reloc is not None and by_group['logistics_head']:
        share = pct(sum(1 for r in by_group['logistics_head'] if reloc in (r.get('conditions') or [])),
                    len(by_group['logistics_head']))
        summary.append(f'- Помощь с переездом упоминают {share} вакансий руководителя логистики'
                       + (f", в регионе — {pct(sum(1 for r in regional if reloc in (r.get('conditions') or [])), len(regional))}"
                          if regional else '') + '.')
    lines[summary_at:summary_at] = summary + ['']
    lines += ['', 'Метод: строгий отбор по названию (руководящее слово + логистический корень), карточки вакансий '
              'открываются через API hh.ru; брутто переведено в нетто (−13%). Отчёт пересобирается '
              'ежемесячно и при изменении сборщика.', '']
    return '\n'.join(lines)


def write_report(result, path=REPORT, profile=None):
    text = build_report(result, load_profile() if profile is None else profile)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)
    return text


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--report-only':
        with open(sys.argv[2], encoding='utf-8') as f:
            write_report(json.load(f))
        print(f'Saved {REPORT}')
        return 0
    tok = token()
    started = time.time()
    regions = region_area_ids(tok)
    region_ids = set().union(*(r['ids'] for r in regions.values())) if regions else set()
    region_roots = [r['root'] for r in regions.values()]
    print(f'Target regions found: {sorted(regions)}')

    # 1. candidates from Russia-wide and regional searches, filtered by the strict title rule
    meta, group_of = {}, {}
    for _, _, _, _, queries in GROUPS:
        for query in queries:
            for area in [RUSSIA] + region_roots:
                items = search(query, area, tok, max_pages=10 if area == RUSSIA else 3)
                for item in items:
                    vid = str(item.get('id', ''))
                    group = classify(item.get('name'))
                    if not vid.isdigit() or not group or vid in meta:
                        continue
                    area_info = item.get('area') or {}
                    snippet = (item.get('snippet') or {}).get('responsibility') or ''
                    meta[vid] = {'name': (item.get('name') or '')[:160],
                                 'employer': ((item.get('employer') or {}).get('name') or '')[:120],
                                 'area': (area_info.get('name') or '')[:80],
                                 'area_id': str(area_info.get('id', '')),
                                 'snippet_duties': re.sub(r'<[^>]+>', '', html.unescape(snippet))[:400]}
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
        'duty_theme_labels': [label for label, _ in DUTY_THEMES],
        'action_labels': [label for label, _ in ACTIONS],
        'condition_labels': [label for label, _ in CONDITIONS],
        'eligible_found': dict(found),
        'eligible_found_regional': dict(found_regional),
        'groups': {g: {'label': label, **summarize([r for r in records if r['group'] == g])}
                   for g, label, _, _ in GROUP_RE},
        'regional': summarize([r for r in records if r['regional']]),
        'records': records,
    }
    with open(OUTPUT, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=0)
    write_report(result)

    for g, data in list(result['groups'].items()) + [('regional', result['regional'])]:
        print(f"\n=== {g}: cards={data['cards']} with_key_skills={data['with_key_skills']} "
              f"with_duties={data['with_duties']} salary={data['salary_net_month']}")
        print('  skills:', '; '.join(f'{n} ({c})' for n, c in data['top_key_skills'][:20]))
        print('  duties:', '; '.join(f'{n} ({c})' for n, c in sorted(data['duty_themes'], key=lambda x: -x[1])[:12]))
    print(f'\nSaved {OUTPUT} and {REPORT}: {len(records)} cards in {int(time.time() - started)}s')
    return 0 if records else 1


if __name__ == '__main__':
    raise SystemExit(main())
