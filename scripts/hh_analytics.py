import json
import http.client
import re
import os
import time
from datetime import datetime, timedelta, timezone
from collections import Counter
from urllib.parse import urlencode

# Only standard-library HTTPS is used for authenticated API collection.

# -------------------------------------------------------------------
# 1. НАСТРОЙКИ
# -------------------------------------------------------------------
DATE_FROM = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%d")

# Поисковые фразы: показатели относятся к полученной выборке, а не всему рынку.
WAREHOUSE_QUERIES = ["склад", "кладовщик"]
TRANSPORT_QUERIES = ["доставка", "перевозка грузов"]

class HHCollectionError(RuntimeError):
    """A short, non-sensitive category suitable for a CI annotation."""
    def __init__(self, reason, page=None, status=None, api_error=None):
        super().__init__('HH collection failed')
        self.reason = reason
        self.page = page
        self.status = status
        self.api_error = api_error


def failure_annotation(exc):
    # Never include exception messages, response bodies, URLs, query text or credentials.
    allowed = {'http_error', 'no_response', 'invalid_response', 'incomplete_page',
               'timeout', 'browser_error', 'no_results', 'missing_token', 'too_many_pages'}
    reason = exc.reason if isinstance(exc, HHCollectionError) and exc.reason in allowed else 'other_error'
    parts = [f'reason={reason}']
    if isinstance(exc, HHCollectionError) and type(exc.page) is int and 1 <= exc.page <= 10000:
        parts.append(f'page={exc.page}')
    if isinstance(exc, HHCollectionError) and type(exc.status) is int and 100 <= exc.status <= 599:
        parts.append(f'http={exc.status}')
    if isinstance(exc, HHCollectionError) and isinstance(exc.api_error, str) and exc.api_error in {'captcha_required', 'bad_authorization', 'token_expired', 'token_revoked', 'application_not_found', 'user_auth_expected', 'api_access_payment'}:
        parts.append(f'api_error={exc.api_error}')
    return '::error title=HH analytics::' + ' '.join(parts)


def classify_api_error(response):
    """Return only a documented, allowlisted error category, never response text or URLs."""
    try:
        body = response.body()
        if len(body) > 16384:
            return None
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get('errors'), list):
            return None
        allowed = {'captcha_required', 'bad_authorization', 'token_expired',
                   'token_revoked', 'application_not_found', 'user_auth_expected',
                   'api_access_payment'}
        for item in payload['errors'][:20]:
            if isinstance(item, dict):
                for key in ('value', 'type'):
                    value = item.get(key)
                    if isinstance(value, str) and value in allowed:
                        return value
    except Exception:
        pass
    return None


# -------------------------------------------------------------------
# 2. СБОР ЧЕРЕЗ ОФИЦИАЛЬНЫЙ API
# -------------------------------------------------------------------
def fetch_hh_data(keyword):
    """Read accessible search pages with app auth; the API may cap its result window."""
    token = os.environ.get('HH_APP_ACCESS_TOKEN', '')
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', token):
        raise HHCollectionError('missing_token')
    all_items = []
    for page in range(20):
        connection = None
        try:
            connection = http.client.HTTPSConnection('api.hh.ru', timeout=30)
            path = '/vacancies?' + urlencode({'text': keyword, 'date_from': DATE_FROM, 'page': page, 'per_page': 100})
            connection.request('GET', path, headers={
                'Authorization': 'Bearer ' + token,
                'User-Agent': 'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)',
                'Accept': 'application/json',
            })
            response = connection.getresponse()
            raw = response.read(4 * 1024 * 1024 + 1)
            if response.status != 200:
                error = classify_api_error(type('Response', (), {'body': lambda self: raw})())
                raise HHCollectionError('http_error', page=page + 1, status=response.status, api_error=error)
            if len(raw) > 4 * 1024 * 1024:
                raise HHCollectionError('invalid_response', page=page + 1)
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get('items'), list) or type(data.get('pages')) is not int or data['pages'] < 0:
                raise HHCollectionError('invalid_response', page=page + 1)
            items, pages = data['items'], data['pages']
            if page < pages and not items:
                raise HHCollectionError('incomplete_page', page=page + 1)
            all_items.extend(items)
            if page + 1 >= pages:
                return all_items
            if page == 19:
                raise HHCollectionError('too_many_pages', page=page + 1)
            time.sleep(2)
        except HHCollectionError:
            raise
        except Exception:
            raise HHCollectionError('invalid_response', page=page + 1) from None
        finally:
            if connection:
                try:
                    connection.close()
                except Exception:
                    pass
    raise HHCollectionError('too_many_pages')

# -------------------------------------------------------------------
# 3. ФУНКЦИЯ ОБЪЕДИНЕНИЯ (ОСТАЛАСЬ БЕЗ ИЗМЕНЕНИЙ)
# -------------------------------------------------------------------
def collect_analytics(queries, output_filename):
    print(f"\n🔄 Запуск сбора для файла: {output_filename}")
    mega_list = []
    
    for query in queries:
        items = fetch_hh_data(query)
        mega_list.extend(items)
        
    unique_vacs = {v['id']: v for v in mega_list}.values()
    print(f"✅ Уникальных вакансий: {len(unique_vacs)}")
    
    if not unique_vacs:
        raise HHCollectionError('no_results')

    analytics = {
        "schema_version": 1,
        "source": "hh.ru API",
        "queries": list(queries),
        "date_from": DATE_FROM,
        "total_vacancies": len(unique_vacs),
        "salary_sample_size": 0,
        "salary_stats": {"avg": None, "min": None, "max": None},
        "top_skills": [],
        "experience_distribution": {"no_experience": 0, "between_1_and_3": 0, "between_3_and_6": 0, "more_than_6": 0},
        "avg_salary_by_region": {},
        "timeline": {},
        "updated_at": datetime.now(timezone.utc).isoformat()
    }

    salaries = []
    skills = Counter()
    for vac in unique_vacs:
        if vac.get('key_skills'):
            for skill in vac['key_skills']:
                name = skill.get('name')
                if isinstance(name, str) and name.strip():
                    skills[name.strip().lower()] += 1
        
        # New API ranges can describe pay per hour/shift/project: never mix them
        # with monthly amounts. Legacy salary has no mode and is retained for compatibility.
        salary_range = vac.get('salary_range')
        if isinstance(salary_range, dict):
            sal = salary_range if (salary_range.get('mode') or {}).get('id') == 'MONTH' else None
        else:
            sal = vac.get('salary')
        if sal and isinstance(sal.get('from'), (int, float)) and not isinstance(sal['from'], bool) and 0 < sal['from'] < 1e10 and sal.get('currency') == 'RUR':
            salaries.append(sal['from'])
            
        region = vac.get('area', {}).get('name', 'Не указан')
        if sal and isinstance(sal.get('from'), (int, float)) and not isinstance(sal['from'], bool) and 0 < sal['from'] < 1e10 and sal.get('currency') == 'RUR':
            if region not in analytics['avg_salary_by_region']:
                analytics['avg_salary_by_region'][region] = []
            analytics['avg_salary_by_region'][region].append(sal['from'])
        
        exp = (vac.get('experience') or {}).get('id')
        exp_key = {'noExperience': 'no_experience', 'between1And3': 'between_1_and_3',
                   'between3And6': 'between_3_and_6', 'moreThan6': 'more_than_6'}.get(exp)
        if exp_key:
            analytics['experience_distribution'][exp_key] += 1

        pub_date = vac.get('published_at', '')[:10]
        analytics['timeline'][pub_date] = analytics['timeline'].get(pub_date, 0) + 1

    analytics['top_skills'] = [{"skill": k, "count": v} for k, v in skills.most_common(20)]
    analytics['salary_sample_size'] = len(salaries)

    for reg in analytics['avg_salary_by_region']:
        vals = analytics['avg_salary_by_region'][reg]
        analytics['avg_salary_by_region'][reg] = int(sum(vals) / len(vals))

    analytics['timeline'] = [{"date": k, "count": v} for k, v in sorted(analytics['timeline'].items())]

    if salaries:
        analytics['salary_stats'] = {
            "avg": int(sum(salaries) / len(salaries)),
            "min": min(salaries),
            "max": max(salaries)
        }

    return analytics


def update_history(outputs, path='data/hh_history.json'):
    """Append compact aggregates only after both collections succeeded."""
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            history = json.load(f)
        if not isinstance(history, dict) or history.get('schema_version') != 1 or history.get('source') != 'hh.ru API' or not isinstance(history.get('series'), dict):
            raise HHCollectionError('invalid_response')
    else:
        history = {'schema_version': 1, 'source': 'hh.ru API', 'series': {}}
    for key, filename in [('warehouse', 'hh_warehouse.json'), ('transport', 'hh_transport.json')]:
        d = outputs[filename]
        entry = {k: d[k] for k in ('updated_at', 'date_from', 'queries', 'total_vacancies', 'salary_sample_size')}
        entry['salary_avg'] = d['salary_stats']['avg']
        old = history['series'].get(key, [])
        if not isinstance(old, list) or any(not isinstance(x, dict) or not isinstance(x.get('updated_at'), str) for x in old):
            raise HHCollectionError('invalid_response')
        by_date = {x['updated_at']: x for x in old}
        by_date[entry['updated_at']] = entry
        history['series'][key] = sorted(by_date.values(), key=lambda x: x['updated_at'])[-156:]
    return history


def main():
    # Both collections must succeed before either previously published file is replaced.
    outputs = {
        "hh_warehouse.json": collect_analytics(WAREHOUSE_QUERIES, "hh_warehouse.json"),
        "hh_transport.json": collect_analytics(TRANSPORT_QUERIES, "hh_transport.json"),
    }
    history = update_history(outputs)
    if os.environ.get('HH_DIAGNOSTIC_ONLY') == '1':
        for name, data in outputs.items():
            print(f"::notice title=HH diagnostic::{name}: vacancies={data['total_vacancies']}; salary_sample={data['salary_sample_size']}", flush=True)
        print('Диагностика завершена: файлы не изменялись и публикация не выполнялась.')
        return
    outputs["hh_history.json"] = history
    os.makedirs("data", exist_ok=True)
    for filename, analytics in outputs.items():
        target = os.path.join("data", filename)
        temp = target + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(analytics, f, ensure_ascii=False, indent=2)
            os.replace(temp, target)
        finally:
            if os.path.exists(temp):
                os.unlink(temp)
        print(f"✅ {filename}: файл подготовлен")


def cli():
    try:
        main()
    except Exception as exc:
        print(failure_annotation(exc), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
