#!/usr/bin/env python3
"""Check that nothing on the site tells Google and Yandex opposite things.

Both engines must be able to index the same page. A page may be closed to both,
but never open to one and closed to the other by accident. This guard only
reads files and never contacts either engine.
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Directives each engine documents. Anything outside both lists is either a
# typo or a directive no engine honours.
GOOGLE = {'all', 'none', 'index', 'noindex', 'follow', 'nofollow',
          'noarchive', 'nosnippet', 'max-snippet', 'max-image-preview',
          'max-video-preview', 'notranslate', 'nositelinkssearchbox'}
YANDEX = {'all', 'none', 'index', 'noindex', 'follow', 'nofollow',
          'noarchive', 'archive'}

ROBOTS = re.compile(r'<meta[^>]+name="robots"[^>]+content="([^"]*)"', re.I)
CANONICAL = re.compile(r'<link[^>]+rel="canonical"[^>]+href="([^"]*)"', re.I)
LOC = re.compile(r'<loc>([^<]+)</loc>')


def sitemap_paths(root=ROOT):
    """Sitemap entries as site-relative file names, matching the real files."""
    text = (root / 'sitemap.xml').read_text(encoding='utf-8')
    names = set()
    for url in LOC.findall(text):
        tail = url.rstrip('/').split('/')[-1]
        # A bare domain has no file part; it serves index.html.
        names.add('index.html' if tail == '' or tail == 'scm-news.ru' else tail)
    return names


def directives(html):
    found = []
    for content in ROBOTS.findall(html):
        found += [part.strip().lower() for part in content.split(',') if part.strip()]
    return found


def check(root=ROOT):
    problems = []
    listed = sitemap_paths(root)
    for name in sorted(listed):
        page = root / name
        if not page.exists():
            problems.append(f'{name}: in sitemap but file is missing')
            continue
        html = page.read_text(encoding='utf-8')
        found = directives(html)
        unknown = [d for d in found if d.split(':')[0] not in GOOGLE | YANDEX]
        if unknown:
            problems.append(f'{name}: robots directive no engine documents: {unknown}')
        if any(d.startswith('noindex') for d in found):
            problems.append(f'{name}: in sitemap but noindex — Google and Yandex '
                            'both read this as "do not index"')
        if not any(d.startswith('index') for d in found):
            problems.append(f'{name}: no explicit index directive')
        canonical = CANONICAL.findall(html)
        if len(canonical) != 1:
            problems.append(f'{name}: {len(canonical)} canonical links, both engines need one')
        elif not canonical[0].startswith('https://scm-news.ru/'):
            problems.append(f'{name}: canonical points off-site: {canonical[0]}')
    for name in ('index.html',):
        if name not in listed:
            problems.append(f'{name}: not in sitemap')
    return problems


def main():
    problems = check()
    print(json.dumps({'engine_conflicts': problems}, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == '__main__':
    raise SystemExit(main())
