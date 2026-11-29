#!/usr/bin/env python3
"""Deterministic structural inventory of every git-tracked .html and .htm page, not a semantic audit."""
import argparse
import csv
import hashlib
import json
import posixpath
import re
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'audit' / 'knowledge-inventory'

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.headings = []
        self.links = []
        self.title = ''
        self._heading = None
        self._title = False
        self._skip = 0
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id'):
            self.ids.append(a['id'])
        if tag in ('script', 'style'):
            self._skip += 1
        if self._skip:
            return
        if tag in ('h1', 'h2', 'h3', 'h4'):
            self._heading = [tag, a.get('id', ''), self.getpos()[0], []]
        if tag == 'title':
            self._title = True
        if tag == 'a' and a.get('href'):
            self.links.append((a['href'], self.getpos()[0]))
    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self._skip:
            self._skip -= 1
            return
        if not self._skip and self._heading and tag == self._heading[0]:
            level, ident, line, chunks = self._heading
            self.headings.append((level, ident, line, ' '.join(''.join(chunks).split())))
            self._heading = None
        if tag == 'title':
            self._title = False
    def handle_data(self, data):
        if self._skip:
            return
        if self._heading:
            self._heading[3].append(data)
        if self._title:
            self.title += data

def tracked_files(pattern=None):
    cmd = ['git', 'ls-files', '-z']
    if pattern:
        cmd += ['--', pattern]
    raw = subprocess.check_output(cmd, cwd=ROOT)
    return sorted(x.decode() for x in raw.split(b'\0') if x)

def files():
    return sorted(set(tracked_files('*.html')) | set(tracked_files('*.htm')))

def build():
    paths = files()
    parsed = {}
    for name in paths:
        data = (ROOT / name).read_bytes()
        obj = Page()
        obj.feed(data.decode('utf-8'))
        parsed[name] = (data, obj)
    ns = {'s': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
    sitemap = {unquote(urlsplit(e.text).path).lstrip('/') or 'index.html'
               for e in ET.parse(ROOT / 'sitemap.xml').findall('.//s:loc', ns) if e.text}
    inventory, headings, issues = [], [], []
    for name, (data, obj) in parsed.items():
        counts = Counter(obj.ids)
        for ident, count in sorted(counts.items()):
            if count > 1:
                issues.append((name, 'duplicate-id', ident, '', str(count)))
        h1 = [h for h in obj.headings if h[0] == 'h1']
        if len(h1) != 1:
            issues.append((name, 'h1-count', '', '', str(len(h1))))
        if not obj.title.strip():
            issues.append((name, 'missing-title', '', '', ''))
        external = sum(1 for href, _ in obj.links if urlsplit(href).scheme in ('https', 'http') and urlsplit(href).netloc.lower() not in ('scm-news.ru', 'www.scm-news.ru'))
        for level, ident, line, text in obj.headings:
            headings.append((name, line, level, ident, text))
        for href, line in obj.links:
            u = urlsplit(href)
            if u.scheme not in ('', 'http', 'https') or (u.netloc and u.netloc.lower() not in ('scm-news.ru', 'www.scm-news.ru')):
                continue
            target = unquote(u.path)
            if not target:
                dest = name
            elif target.startswith('/'):
                dest = posixpath.normpath(target).lstrip('/') or 'index.html'
            else:
                dest = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
            if target.endswith('/') and target != '/':
                dest = posixpath.join(dest, 'index.html')
            if dest in parsed and u.fragment and unquote(u.fragment) not in parsed[dest][1].ids:
                issues.append((name, 'missing-fragment', href, str(line), dest))
            elif dest not in parsed and dest.lower().endswith(('.html', '.htm')):
                issues.append((name, 'untracked-html-target', href, str(line), dest))
        inventory.append((name, hashlib.sha256(data).hexdigest(), 'yes' if name in sitemap else 'no', ' '.join(obj.title.split()), len(h1), len(obj.headings), len(obj.ids), external))
    return inventory, headings, sorted(issues)

def output(path, headers, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(headers)
        writer.writerows(rows)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--output', type=Path, default=OUT)
    args = ap.parse_args()
    inv, heads, issues = build()
    # Exclude generated reports to avoid a self-referential hash; describe the exclusion in the report.
    all_files = []
    for name in tracked_files():
        if name.startswith('audit/knowledge-inventory/'):
            continue
        data = (ROOT / name).read_bytes()
        all_files.append((name, len(data), hashlib.sha256(data).hexdigest()))
    output(args.output / 'tracked-files.csv', ['path','bytes','sha256'], all_files)
    output(args.output / 'pages.csv', ['path','sha256','in_sitemap','title','h1_count','headings_h1_h4','ids','external_links'], inv)
    output(args.output / 'headings.csv', ['path','line','level','id','text'], heads)
    output(args.output / 'structural_flags.csv', ['path','kind','value','line','detail'], issues)
    print(json.dumps({'tracked_files':len(all_files),'pages':len(inv),'headings':len(heads),'flags':len(issues),'kinds':dict(sorted(Counter(x[1] for x in issues).items()))}, ensure_ascii=False))
if __name__ == '__main__':
    main()
