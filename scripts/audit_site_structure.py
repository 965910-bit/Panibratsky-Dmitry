#!/usr/bin/env python3
"""Offline site audit: static links, fragments, duplicate IDs and search metadata.

This cannot establish live HTTP status, indexing, ranking, visual quality or dynamic routes.
Only repository HTML and same-site explicit links are inspected. Verification files are
not UI pages, and local tools are intentionally excluded from the search sitemap.
"""
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
import re

from generate_sitemap import BASE, PAGES, ROOT

VERIFY = {
    'google4d160d44d70a9cf5.html',
    'yandex_108fc8ce05da4c6d.html',
    'zen_MNiDdBNXIptyIgdiMUGpPllPrq6w2a5X6ozr40KhalgMLb7DuMS4HyEsizxcwlQU.html',
}
LOCAL_TOOLS = {
    'audit-registry.html', 'branches.html', 'dashboard.html', 'kpi-center.html',
    'meeting-protocol.htm', 'meetings-list.html', 'planner.html', 'tasks-registry.html',
}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.links = []
        self.titles = []
        self.descriptions = []
        self.robots = []
        self.viewports = []
        self.h1 = 0
        self.lang = ''
        self.missing_alt = 0
        self.in_title = False
        self.title_text = []

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == 'html':
            self.lang = attrs.get('lang', '')
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        if tag == 'a' and attrs.get('name'):
            self.ids.append(attrs['name'])
        if tag in ('a', 'link', 'img', 'script'):
            target = attrs.get('href') or attrs.get('src')
            if target:
                self.links.append(target)
        if tag == 'img' and 'alt' not in attrs:
            self.missing_alt += 1
        if tag == 'h1':
            self.h1 += 1
        if tag == 'title':
            self.in_title = True
            self.title_text = []
        if tag == 'meta':
            name = attrs.get('name', '').lower()
            if name == 'description':
                self.descriptions.append(attrs.get('content', '').strip())
            elif name == 'robots':
                self.robots.append(attrs.get('content', ''))
            elif name == 'viewport':
                self.viewports.append(attrs.get('content', ''))

    def handle_data(self, data):
        if self.in_title:
            self.title_text.append(data)

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
            self.titles.append(''.join(self.title_text).strip())


def audit(root=ROOT):
    root = Path(root).resolve()
    files = sorted(path for directory in (root, root / 'scm-platform')
                   for pattern in ('*.html', '*.htm') for path in directory.glob(pattern))
    parsed = {}
    failures = []
    for path in files:
        page = Page()
        page.feed(path.read_text(encoding='utf-8'))
        parsed[path.resolve()] = page
        if path.name in VERIFY and path.parent == root:
            continue
        rel = path.relative_to(root).as_posix()
        for ident, count in Counter(page.ids).items():
            if count > 1:
                failures.append(f'{rel}: duplicate id {ident}')
        if not page.lang or not page.viewports:
            failures.append(f'{rel}: missing language or viewport')
        if path.parent.name == 'scm-platform' and path.name in LOCAL_TOOLS:
            if not re.search(r'\bnoindex\b', ' '.join(page.robots), re.I):
                failures.append(f'{rel}: local tool missing noindex')

    titles, descriptions = {}, {}
    for name in PAGES:
        path = (root / (name or 'index.html')).resolve()
        page = parsed.get(path)
        if page is None:
            failures.append(f'{name or "index.html"}: sitemap page is missing')
            continue
        rel = path.relative_to(root).as_posix()
        if len(page.titles) != 1 or not page.titles[0]:
            failures.append(f'{rel}: expected one nonempty title')
        elif page.titles[0] in titles:
            failures.append(f'{rel}: duplicate title with {titles[page.titles[0]]}')
        else:
            titles[page.titles[0]] = rel
        if len(page.descriptions) != 1 or not page.descriptions[0]:
            failures.append(f'{rel}: expected one nonempty description')
        elif page.descriptions[0] in descriptions:
            failures.append(f'{rel}: duplicate description with {descriptions[page.descriptions[0]]}')
        else:
            descriptions[page.descriptions[0]] = rel
        if page.h1 != 1 or page.missing_alt:
            failures.append(f'{rel}: h1={page.h1}, images without alt={page.missing_alt}')

    for path, page in parsed.items():
        for link in page.links:
            if link.startswith(('mailto:', 'tel:', 'data:', 'javascript:', '//')):
                continue
            url = urlsplit(link)
            if url.netloc and url.netloc not in ('scm-news.ru', 'www.scm-news.ru'):
                continue
            if url.scheme and url.scheme not in ('http', 'https'):
                continue
            part = unquote(url.path)
            target = ((root / part.lstrip('/')) if part.startswith('/') else (path.parent / part)) if part else path
            if target.is_dir():
                target /= 'index.html'
            target = target.resolve()
            if not target.is_relative_to(root):
                continue
            rel = path.relative_to(root).as_posix()
            if not target.is_file():
                failures.append(f'{rel}: missing local resource {link}')
            elif url.fragment and target in parsed and unquote(url.fragment) not in parsed[target].ids:
                failures.append(f'{rel}: missing static fragment {link}')
    return len(files), failures


if __name__ == '__main__':
    count, problems = audit()
    if problems:
        print('\n'.join(problems))
        raise SystemExit(1)
    print(f'{count} HTML files checked: metadata, static links and fragments OK; {len(PAGES)} sitemap pages.')
