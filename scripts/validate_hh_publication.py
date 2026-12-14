#!/usr/bin/env python3
"""Validate a freshly collected HH snapshot before creating a publication PR.

Offline consistency and safety bounds only: this does not independently prove
source authenticity, consent, complete market coverage, or statistical quality.
"""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

QUERIES = {'warehouse': ['склад', 'кладовщик'],
           'transport': ['доставка', 'перевозка грузов']}
NAMES = {'warehouse': 'data/hh_warehouse.json',
         'transport': 'data/hh_transport.json', 'history': 'data/hh_history.json'}
DATA_KEYS = {'schema_version', 'source', 'queries', 'date_from', 'total_vacancies',
             'salary_sample_size', 'salary_stats', 'top_skills', 'experience_distribution',
             'avg_salary_by_region', 'timeline', 'updated_at'}
HISTORY_KEYS = {'updated_at', 'date_from', 'queries', 'total_vacancies',
                'salary_sample_size', 'salary_avg'}
EXPERIENCE_KEYS = {'no_experience', 'between_1_and_3', 'between_3_and_6', 'more_than_6'}
MAX_BYTES = 1_000_000


class ValidationError(ValueError):
    pass


def require(condition):
    if not condition:
        raise ValidationError('invalid_or_unconfirmed')


def number(value):
    return (type(value) in (int, float) and 0 < value < 10_000_000_000
            and (type(value) is int or math.isfinite(value)))


def safe_label(value):
    return (isinstance(value, str) and 0 < len(value) <= 250 and bool(value.strip())
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
            and not re.search(r'<|>|https?://|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', value, re.I)
            and value.casefold() not in ('__proto__', 'prototype', 'constructor'))


def timestamp(value):
    require(isinstance(value, str) and len(value) <= 40)
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        require(parsed.tzinfo is not None and parsed.utcoffset() is not None)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValidationError('invalid_or_unconfirmed') from None


def calendar_date(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is not None)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError('invalid_or_unconfirmed') from None


def summary(data):
    result = {key: data[key] for key in ('updated_at', 'date_from', 'queries',
                                         'total_vacancies', 'salary_sample_size')}
    result['salary_avg'] = data['salary_stats']['avg']
    return result


def same_json(left, right):
    # Python considers True == 1; serialized comparison keeps JSON types distinct.
    try:
        options = {'ensure_ascii': False, 'allow_nan': False, 'sort_keys': True, 'separators': (',', ':')}
        return json.dumps(left, **options) == json.dumps(right, **options)
    except (TypeError, ValueError, OverflowError):
        return False


def validate_snapshot(data, kind, now):
    require(isinstance(data, dict) and set(data) == DATA_KEYS)
    require(type(data['schema_version']) is int and data['schema_version'] == 1
            and data['source'] == 'hh.ru API' and data['queries'] == QUERIES[kind])
    updated = timestamp(data['updated_at'])
    require(now - timedelta(minutes=45) <= updated <= now + timedelta(minutes=5))
    start = calendar_date(data['date_from'])
    # DATE_FROM is set once at process start. The first collection may cross UTC midnight.
    require((updated.date() - start).days in (30, 31))
    total, samples = data['total_vacancies'], data['salary_sample_size']
    # Two searches, each at most 20 pages of 100 results before deduplication.
    require(type(total) is int and 1 <= total <= 4000)
    require(type(samples) is int and 0 <= samples <= total)
    salary = data['salary_stats']
    require(isinstance(salary, dict) and set(salary) == {'avg', 'min', 'max'})
    if samples:
        require(all(number(salary[key]) for key in ('avg', 'min', 'max'))
                and salary['min'] <= salary['avg'] <= salary['max'])
    else:
        require(all(salary[key] is None for key in ('avg', 'min', 'max')))

    regions = data['avg_salary_by_region']
    require(isinstance(regions, dict) and len(regions) <= samples
            and bool(regions) == bool(samples))
    require(all(safe_label(name) and number(value) for name, value in regions.items()))
    skills = data['top_skills']
    require(isinstance(skills, list) and len(skills) <= 20)
    skill_names = []
    for item in skills:
        require(isinstance(item, dict) and set(item) == {'skill', 'count'}
                and safe_label(item['skill']) and type(item['count']) is int
                and 0 < item['count'] <= total)
        skill_names.append(item['skill'])
    require(len(skill_names) == len(set(skill_names)))
    exp = data['experience_distribution']
    require(isinstance(exp, dict) and set(exp) == EXPERIENCE_KEYS
            and all(type(value) is int and value >= 0 for value in exp.values())
            and sum(exp.values()) <= total)
    timeline = data['timeline']
    require(isinstance(timeline, list) and 0 < len(timeline) <= 60)
    dates, counts = [], []
    for item in timeline:
        require(isinstance(item, dict) and set(item) == {'date', 'count'}
                and type(item['count']) is int and item['count'] > 0)
        day = calendar_date(item['date'])
        # HH timestamps may use an offset ahead of UTC near midnight.
        require(start <= day <= updated.date() + timedelta(days=1))
        dates.append(day)
        counts.append(item['count'])
    require(dates == sorted(set(dates)) and sum(counts) == total)
    return updated


def validate_history(baseline, new, snapshots):
    for data in (baseline, new):
        require(isinstance(data, dict) and set(data) == {'schema_version', 'source', 'series'}
                and type(data['schema_version']) is int and data['schema_version'] == 1
                and data['source'] == 'hh.ru API' and isinstance(data['series'], dict)
                and set(data['series']) == set(QUERIES))
    for kind in QUERIES:
        before, after = baseline['series'][kind], new['series'][kind]
        require(isinstance(before, list) and 1 <= len(before) <= 156 and isinstance(after, list))
        times = []
        for entry in before:
            require(isinstance(entry, dict) and set(entry) == HISTORY_KEYS
                    and entry['queries'] == QUERIES[kind])
            current = timestamp(entry['updated_at'])
            calendar_date(entry['date_from'])
            total, samples = entry['total_vacancies'], entry['salary_sample_size']
            require(type(total) is int and 1 <= total <= 4000
                    and type(samples) is int and 0 <= samples <= total)
            require(number(entry['salary_avg']) if samples else entry['salary_avg'] is None)
            times.append(current)
        require(times == sorted(set(times)))
        require(same_json(before[-1], summary(snapshots['baseline'][kind])))
        latest = summary(snapshots['new'][kind])
        require(timestamp(latest['updated_at']) > times[-1])
        require(same_json(after, (before + [latest])[-156:]))


def validate(baseline, new, *, now=None):
    require(isinstance(baseline, dict) and isinstance(new, dict)
            and set(baseline) == set(NAMES) and set(new) == set(NAMES))
    now = now or datetime.now(timezone.utc)
    require(isinstance(now, datetime) and now.tzinfo is not None and now.utcoffset() is not None)
    now = now.astimezone(timezone.utc)
    for kind in QUERIES:
        validate_snapshot(new[kind], kind, now)
    validate_history(baseline['history'], new['history'], {'baseline': baseline, 'new': new})


def parse_json(raw):
    require(isinstance(raw, bytes) and len(raw) <= MAX_BYTES)
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result)
            result[key] = value
        return result
    def invalid_constant(_):
        raise ValidationError('invalid_or_unconfirmed')
    return json.loads(raw.decode('utf-8'), object_pairs_hook=object_pairs,
                      parse_constant=invalid_constant)


def git_read(root, *args):
    # This validator can also run inside the publisher after an app token exists.
    # Local git reads do not need to inherit provider or publication credentials.
    env = os.environ.copy()
    for name in ('GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'HH_APP_ACCESS_TOKEN'):
        env.pop(name, None)
    return subprocess.run(['git', *args], cwd=root, env=env, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=20).stdout


def load_files(root, base):
    require(isinstance(base, str) and re.fullmatch(r'[0-9a-f]{40}', base) is not None)
    require(git_read(root, 'rev-parse', 'HEAD').decode('ascii').strip() == base)
    data_dir = root / 'data'
    require(not data_dir.is_symlink() and data_dir.is_dir())
    baseline, new = {}, {}
    for kind, name in NAMES.items():
        obj = base + ':' + name
        size = git_read(root, 'cat-file', '-s', obj).decode('ascii').strip()
        require(re.fullmatch(r'[0-9]{1,7}', size) is not None and int(size) <= MAX_BYTES)
        baseline[kind] = parse_json(git_read(root, 'show', obj))
        path = root / name
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= MAX_BYTES)
        with path.open('rb') as handle:
            new[kind] = parse_json(handle.read(MAX_BYTES + 1))
    return baseline, new


def main():
    try:
        root = Path(__file__).resolve().parents[1]
        baseline, new = load_files(root, os.environ.get('HH_BASE_SHA', ''))
        validate(baseline, new)
        print('::notice title=HH publication validation::schema_bounds_freshness_history=passed; '
              'network_requests=0; source_authenticity_and_market_coverage_not_proven')
        return 0
    except Exception:
        # Never log arbitrary input, provider data, file contents or exception text.
        print('::error title=HH publication validation::invalid_or_unconfirmed; '
              'no_network_requests_by_validator', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
