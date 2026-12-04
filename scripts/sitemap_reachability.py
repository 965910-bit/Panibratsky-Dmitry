#!/usr/bin/env python3
"""Check that every sitemap url answers 200 to a plain fetch, from CI.

Yandex reports errors_count: 1 on the map and will not say which url. A
plain fetch from outside the host is the one check that can narrow it: a
404, a redirect or a non-html answer would explain the count.

Read-only. It fetches each url once, with no retries, and reports status
codes only. Run from Actions because the working environment cannot reach
the site at all.
"""
import sys
import urllib.error
import urllib.request

from generate_sitemap import BASE, PAGES

TIMEOUT = 20
MAX_BYTES = 200_000


def probe(url, opener=None):
    """Return a small dict: status, final url, content type, and whether it redirected."""
    opener = opener or urllib.request.build_opener()
    request = urllib.request.Request(url, method='GET',
                                     headers={'User-Agent': 'SCM-sitemap-check/1.0'})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            response.read(1024)  # a body that never starts is a finding too
            return {'url': url, 'status': response.status,
                    'final': response.geturl(),
                    'type': response.headers.get_content_type(),
                    'error': None}
    except urllib.error.HTTPError as error:
        return {'url': url, 'status': error.code, 'final': url, 'type': None,
                'error': 'http'}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {'url': url, 'status': None, 'final': url, 'type': None,
                'error': type(error).__name__}


def judge(result):
    """A url Yandex would count as an error in a sitemap."""
    # An HTTP answer is more informative than the exception that carried it:
    # a 403 says which status Yandex would see, 'unreachable' does not.
    if result.get('status') is not None and result['status'] != 200:
        return f"status_{result['status']}"
    if result.get('error'):
        return 'unreachable'
    if result.get('status') != 200:
        return f"status_{result.get('status')}"
    if result.get('final') != result.get('url'):
        return 'redirects'
    if result.get('type') != 'text/html':
        return 'not_html'
    return 'ok'


def main():
    urls = [BASE + name for name in PAGES]
    problems = []
    for url in urls:
        result = probe(url)
        verdict = judge(result)
        if verdict != 'ok':
            problems.append(f'{verdict} {url}')
    print(f'::notice title=Sitemap reachability::checked={len(urls)}; '
          f'problems={len(problems)}')
    # Only the problems are worth reading; 50 lines of ok are noise.
    if problems:
        print('::warning title=Sitemap problems::' + ' | '.join(problems)[:900])
    return 0


if __name__ == '__main__':
    sys.exit(main())
