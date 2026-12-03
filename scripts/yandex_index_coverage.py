#!/usr/bin/env python3
"""Explain why 17 pages are in Yandex search when the sitemap lists 50.

Reads three documented, read-only resources and joins them:

  search-urls/in-search/samples  pages actually in search (with last_access)
  search-urls/events/samples     pages added or removed, each with the reason
                                 it was excluded (excluded_url_status)
  indexing/samples              what the robot crawled, with http_code

The join answers the only question that matters: for each sitemap url, is it
in search, and if not, what does Yandex say the reason is. Guessing at
reasons is what produced the wrong conclusions in the earlier reports.

Read-only. No recrawl requests, no sitemap writes.
"""
import json
import sys
import time
import urllib.parse

from webmaster_actions import ActionError, ApiError, NetworkError, SITE, YANDEX_API, api

PAGE = 50   # well under the documented maximum; smaller answers, fewer timeouts
MAX_PAGES = 120  # bounded: still far past what this site has
PAUSE = 1.5  # a shared call quota exists; do not hammer

# Read by people, so each code gets a plain sentence.
REASONS = {
    'NOTHING_FOUND': 'робот не знает адрес или он был долго недоступен',
    'HOST_ERROR': 'робот не смог подключиться к серверу',
    'REDIRECT_NOTSEARCHABLE': 'адрес перенаправляет на другой',
    'HTTP_ERROR': 'робот получил не-2xx ответ',
    'NOT_CANONICAL': 'страница неканоническая, в поиске её канонический адрес',
    'NOT_MAIN_MIRROR': 'адрес на второстепенном зеркале',
    'PARSER_ERROR': 'робот не смог извлечь содержимое',
    'ROBOTS_HOST_ERROR': 'индексация сайта запрещена в robots.txt',
    'ROBOTS_URL_ERROR': 'индексация адреса запрещена в robots.txt',
    'DUPLICATE': 'дубль страницы, которая уже в поиске',
    'LOW_QUALITY': 'признана малоценной алгоритмом',
    'CLEAN_PARAMS': 'исключён директивой Clean-param',
    'NO_INDEX': 'на странице noindex',
    'OTHER': 'робот не имеет свежих данных',
    # Not API codes: our own labels for the gaps the API leaves.
    'NEVER_SEEN': 'робот ещё не загружал этот адрес',
    'NO_EVENT': 'страница обойдена, но события в поиске нет',
    'APPEARED_NOT_IN_SAMPLE': 'событие «появилась» есть, но в текущей выборке её нет',
}


def _fetch(url, token, request, attempts=3):
    """GET with a real pause between attempts.

    The shared client retries reads three times in about three seconds,
    which is not enough for a rate limit or a cold report. These resources
    are documented read-only, so repeating one cannot change anything.
    """
    last = None
    for attempt in range(attempts):
        try:
            return request(url, token, 'OAuth')
        except (NetworkError, ApiError) as error:
            last = error
            status = getattr(error, 'status', None)
            # Which url and which attempt: a bare 'network error' hides both,
            # and that is what made two runs unexplained.
            resource = url.split('/hosts/')[-1].split('?')[0]
            print(f'::warning title=Read failed::{resource} '
                  f'attempt={attempt + 1} status={status} {type(error).__name__}')
            # Only transient conditions are worth waiting out.
            if isinstance(error, ApiError) and status not in (429, 500, 502, 503, 504):
                raise
            if attempt < attempts - 1:
                time.sleep(4 * (attempt + 1))
    raise last


def _paged(base, token, key, request=api):
    """Fetch one paged sample resource fully, up to a bound."""
    items = []
    offset = 0
    for _ in range(MAX_PAGES):
        page = _fetch(f'{base}?offset={offset}&limit={PAGE}', token, request)
        chunk = page.get(key)
        if not isinstance(chunk, list):
            raise ActionError(f'invalid {key}')
        items.extend(x for x in chunk if isinstance(x, dict))
        total = page.get('count')
        offset += len(chunk)
        if not chunk or len(chunk) < PAGE:
            break
        if type(total) is int and offset >= total:
            break
        time.sleep(PAUSE)
    return items


def host_base(token, request=api):
    uid = request(YANDEX_API + '/user', token, 'OAuth').get('user_id')
    if type(uid) is not int or uid < 1:
        raise ActionError('invalid user')
    root = YANDEX_API + '/user/' + str(uid) + '/hosts'
    hosts = request(root, token, 'OAuth').get('hosts')
    if not isinstance(hosts, list):
        raise ActionError('invalid hosts')
    hosts = [h for h in hosts if isinstance(h, dict)
             and h.get('ascii_host_url') == SITE and h.get('verified') is True
             and isinstance(h.get('host_id'), str) and h['host_id']]
    if len(hosts) != 1:
        raise ActionError('verified exact host unavailable')
    return root + '/' + urllib.parse.quote(hosts[0]['host_id'], safe='')


def collect(token, request=api):
    """Return the three lists, each already reduced to plain fields."""
    base = host_base(token, request)
    summary = _fetch(base + '/summary', token, request)
    in_search = _paged(base + '/search-urls/in-search/samples', token, 'samples', request)
    events = _paged(base + '/search-urls/events/samples', token, 'samples', request)
    indexed = _paged(base + '/indexing/samples', token, 'samples', request)
    return {
        'searchable_pages_count': summary.get('searchable_pages_count'),
        'sqi': summary.get('sqi'),
        'in_search': [{'url': x.get('url'), 'last_access': x.get('last_access')}
                      for x in in_search],
        'events': [{'url': x.get('url'), 'event': x.get('event'),
                    'reason': x.get('excluded_url_status'),
                    'event_date': x.get('event_date'),
                    'target': x.get('target_url')}
                   for x in events],
        'indexed': [{'url': x.get('url'), 'status': x.get('status'),
                     'http_code': x.get('http_code'), 'access_date': x.get('access_date')}
                    for x in indexed],
    }


def report(data, sitemap_urls):
    """Join sitemap against what Yandex says, and bucket the missing by reason."""
    in_search = {x['url'] for x in data.get('in_search') or [] if x.get('url')}
    # Latest event per url wins: a page can be added, removed, added again.
    latest = {}
    for item in data.get('events') or []:
        url = item.get('url')
        if not url:
            continue
        stamp = str(item.get('event_date') or '')
        if url not in latest or stamp >= str(latest[url].get('event_date') or ''):
            latest[url] = item
    indexed = {x['url']: x for x in data.get('indexed') or [] if x.get('url')}

    missing = [u for u in sitemap_urls if u not in in_search]
    buckets = {}
    for url in missing:
        event = latest.get(url) or {}
        if event.get('reason'):
            reason = event['reason']
        elif event.get('event') == 'APPEARED_IN_SEARCH':
            # Said to have appeared, yet absent from the in-search sample:
            # the sample is a slice, or the event is newer than the sample.
            reason = 'APPEARED_NOT_IN_SAMPLE'
        elif url not in indexed:
            reason = 'NEVER_SEEN'
        else:
            reason = 'NO_EVENT'
        buckets.setdefault(reason, []).append({
            'url': url,
            'event': event.get('event'),
            'event_date': event.get('event_date'),
            'target': event.get('target'),
            'indexed_status': (indexed.get(url) or {}).get('status'),
            'http_code': (indexed.get(url) or {}).get('http_code'),
        })
    return {
        'in_sitemap': len(sitemap_urls),
        'in_search': len(in_search & set(sitemap_urls)),
        'in_search_not_in_sitemap': sorted(in_search - set(sitemap_urls))[:10],
        'missing': len(missing),
        'reported_count': data.get('searchable_pages_count'),
        'buckets': buckets,
    }


def lines(result):
    """Short readable lines; annotations are the only text that survives."""
    out = [f"в карте {result['in_sitemap']}, в поиске {result['in_search']}, "
           f"нет в поиске {result['missing']}"]
    for reason in sorted(result['buckets'], key=lambda r: -len(result['buckets'][r])):
        items = result['buckets'][reason]
        text = REASONS.get(reason, 'причина не в словаре — см. код API')
        examples = ', '.join(i['url'].replace('https://scm-news.ru/', '/') for i in items[:3])
        out.append(f'{reason} ({len(items)}) — {text}: {examples}')
    return out


def main():
    import os
    from generate_sitemap import BASE, PAGES
    token = os.environ.pop('SCM_WM_YANDEX_ACCESS_TOKEN', '')
    sitemap_urls = [BASE + name for name in PAGES]
    try:
        data = collect(token)
    except (ActionError, ApiError, NetworkError) as error:
        print('::error title=Index coverage::' + str(error))
        return 1
    result = report(data, sitemap_urls)
    print('INDEX_COVERAGE=' + json.dumps(result, ensure_ascii=False)[:3000])
    for line in lines(result):
        print('::notice title=Index coverage::' + line[:900])
    return 0


if __name__ == '__main__':
    sys.exit(main())
