#!/usr/bin/env python3
"""Bounded one-shot read-only diagnostic. Never output account data."""
import http.client
import json
import os
import re
import sys
from urllib.parse import urlencode
from hh_applicant_probe import probe

UA = 'DmitryGerasimovBot/1.0 (dmitry.gerasimov.2026@yandex.ru)'

def get(path, token, factory=http.client.HTTPSConnection):
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{1,2048}={0,2}', token):
        return None, None
    connection = None
    try:
        connection = factory('api.hh.ru', timeout=25)
        connection.request('GET', path, headers={'Authorization': 'Bearer '+token, 'User-Agent': UA, 'Accept':'application/json'})
        response = connection.getresponse()
        raw = response.read(2097153)
        status = response.status if type(response.status) is int and 100 <= response.status <= 599 else None
        if status != 200 or len(raw) > 2097152: return status, None
        try: return status, json.loads(raw)
        except (ValueError, UnicodeError): return status, None
    except Exception: return None, None
    finally:
        if connection:
            try: connection.close()
            except Exception: pass


def public_item(x):
    if not isinstance(x, dict) or not re.fullmatch(r'\d{1,20}', str(x.get('id', ''))): return None
    def text(v): return v[:160] if isinstance(v,str) else ''
    employer = x.get('employer') if isinstance(x.get('employer'), dict) else {}
    area = x.get('area') if isinstance(x.get('area'), dict) else {}
    salary = x.get('salary') if isinstance(x.get('salary'), dict) else {}
    def number(v): return v if type(v) is int and 0 <= v <= 100000000 else None
    return {'id':str(x['id']), 'name':text(x.get('name')), 'employer':text(employer.get('name')),
            'area':text(area.get('name')), 'salary_from':number(salary.get('from')),
            'salary_to':number(salary.get('to')), 'currency':text(salary.get('currency')),
            'gross':salary.get('gross') if type(salary.get('gross')) is bool else None,
            'published_at':text(x.get('published_at'))}


def main():
    if os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch' or os.environ.get('GITHUB_REPOSITORY_ID') != '1102759388' or not os.environ.get('GITHUB_REF','').startswith('refs/heads/'):
        print('Manual diagnostic blocked.'); return 1
    applicant = os.environ.pop('HH_APPLICANT_ACCESS_TOKEN', '')
    app = os.environ.pop('HH_APP_ACCESS_TOKEN', '')
    verified = probe(applicant)
    print('::notice title=HH applicant::result=' + verified)
    if verified == 'applicant_confirmed':
        for label,path in [('resumes','/resumes/mine'),('negotiations','/negotiations?per_page=1'),('saved_searches','/saved_searches/vacancies?per_page=1'),('favorites','/vacancies/favorited?per_page=1')]:
            status, _ = get(path, applicant)
            print('::notice title=HH read access::method=' + label + '; status=' + str(status or 'unavailable'))
    status, areas = get('/areas/113', app)
    def find_area(node, name):
        if not isinstance(node, dict): return None
        if node.get('name') == name and str(node.get('id', '')).isdigit(): return str(node['id'])
        for child in node.get('areas', []):
            result = find_area(child, name)
            if result: return result
        return None
    region = find_area(areas, 'Ханты-Мансийский автономный округ - Югра') or find_area(areas, 'Сургут')
    print('::notice title=HH region lookup::result=' + ('ok' if region else 'not_found'))
    for query, area in [('логистика',region),('склад',region),('директор по логистике','113'),('операционный директор','113')]:
        if not area: continue
        status, data = get('/vacancies?' + urlencode({'text':query,'search_field':'name','area':area,'per_page':50,'order_by':'publication_time','period':30}), app)
        items = data.get('items') if isinstance(data,dict) else None
        candidates = [p for x in (items if isinstance(items,list) else [])[:50] if (p:=public_item(x)) and re.search(r'директор|начальник|руководитель|управляющий', p['name'], re.I)]
        out = {'query':query, 'area_scope':'region' if area==region else 'russia', 'status':status, 'items':candidates[:5]}
        print('::notice title=HH public search::' + json.dumps(out, ensure_ascii=True))
    return 0 if verified == 'applicant_confirmed' else 1

if __name__ == '__main__': raise SystemExit(main())
