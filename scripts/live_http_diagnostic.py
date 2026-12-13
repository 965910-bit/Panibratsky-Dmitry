#!/usr/bin/env python3
"""Read-only fixed-origin HTTP probe. Does not follow redirects or enumerate hosts."""
import json
import re
import socket
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from live_seo_check import has_noindex

URLS = {
    'http_apex': 'http://scm-news.ru/',
    'https_apex': 'https://scm-news.ru/',
    'http_www': 'http://www.scm-news.ru/',
    'https_www': 'https://www.scm-news.ru/',
    'missing': 'https://scm-news.ru/diagnostic-nonexistent-fb8e0f63.html',
    'index_alias': 'https://scm-news.ru/index.html',
}
# Fixed examples only: two pending public pages, the HTTP URL reported in
# Search Console, and a local-only page expected to remain noindex in HTML.
PAGE_URLS = {
    'http_business_plan': 'http://scm-news.ru/business-plan.html',
    'https_business_plan': 'https://scm-news.ru/business-plan.html',
    'https_prompts': 'https://scm-news.ru/prompts.html',
    'https_academy': 'https://scm-news.ru/scm-internal-academy.html',
    'https_cabinet': 'https://scm-news.ru/cabinet.html',
}
GOOGLEBOT_UA = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, *, method='GET', googlebot=False):
    if method not in ('GET', 'HEAD'):
        raise ValueError('Unsupported method')
    ua = GOOGLEBOT_UA if googlebot else 'SCM-News-HTTP-Diagnostic/1.0'
    req = urllib.request.Request(url, method=method, headers={'User-Agent': ua})
    try:
        response = urllib.request.build_opener(NoRedirect).open(req, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return response.status, response.headers


def safe_location(value):
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        return 'redacted redirect with parameters or credentials'
    if not parsed.netloc:
        return parsed.path if parsed.path.startswith('/') else 'relative redirect'
    if parsed.scheme in ('http', 'https') and parsed.netloc.lower() in ('scm-news.ru', 'www.scm-news.ru'):
        return parsed.scheme + '://' + parsed.netloc.lower() + parsed.path
    return 'other origin'


def probe(fetcher=fetch):
    output = {}
    for label, url in URLS.items():
        try:
            status, headers = fetcher(url)
            hsts = headers.get('Strict-Transport-Security', '')
            output[label] = {'status': status, 'location': safe_location(headers.get('Location', '')),
                             'hsts': hsts[:160] if hsts else None,
                             'csp': bool(headers.get('Content-Security-Policy')),
                             'csp_report_only': bool(headers.get('Content-Security-Policy-Report-Only')),
                             'x_frame_options': (headers.get('X-Frame-Options') or '')[:80] or None,
                             'x_content_type_options': (headers.get('X-Content-Type-Options') or '')[:80] or None}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            output[label] = {'error': error_kind(exc)}

    return output


def error_kind(exc):
    reason = getattr(exc, 'reason', exc)
    return ('tls' if isinstance(reason, ssl.SSLError) else
            'dns' if isinstance(reason, socket.gaierror) else
            'timeout' if isinstance(reason, (TimeoutError, socket.timeout)) else 'network')


def page_probe(fetcher=fetch):
    """Inspect fixed GET/HEAD headers using a simulated Googlebot user agent.

    This does not verify the real Googlebot's IP or fetch a live URL Inspection.
    Never print raw headers; robots and canonical link values are reduced to flags.
    """
    output = {}
    for label, url in PAGE_URLS.items():
        for method in ('GET', 'HEAD'):
            try:
                status, headers = fetcher(url, method=method, googlebot=True)
                def values(name):
                    entries = headers.get_all(name, []) if hasattr(headers, 'get_all') else [headers.get(name, '')]
                    return [value for value in entries if isinstance(value, str)]
                robots = values('X-Robots-Tag')
                links = values('Link')
                output[label + '_' + method.lower()] = {
                    'status': status,
                    'location': safe_location(headers.get('Location', '')),
                    'x_robots_noindex': any(has_noindex(value) for value in robots),
                    'http_canonical_present': any(re.search(r'(?i)\brel\s*=\s*(?:"[^"]*\bcanonical\b|canonical\b)', value) for value in links),
                }
            except (urllib.error.URLError, OSError, ValueError) as exc:
                output[label + '_' + method.lower()] = {'error': error_kind(exc)}
    return output


def main():
    result = probe()
    for label, row in result.items():
        # Fixed labels, status, host-only redirects and response headers; no cookies.
        print('::notice title=HTTP ' + label + '::' + json.dumps(row, ensure_ascii=True).replace('%', '%25'))
    # Actions retains at most ten annotations per step. Keep all ten page
    # results together so the final three fixed URLs are not silently dropped.
    pages = json.dumps(page_probe(), ensure_ascii=True).replace('%', '%25')
    print('::notice title=HTTP pages with simulated Googlebot::' + pages)
    print('Read-only fixed URLs only; simulated Googlebot UA is not verified Googlebot or live URL Inspection.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
