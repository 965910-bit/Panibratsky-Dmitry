#!/usr/bin/env python3
"""Check the Yandex-specific rules the site can actually control.

Separate from the Google guard on purpose: Yandex ignores max-image-preview
and max-snippet, has its own favicon sizes, and rejects unknown Sitemap tags.
Report only what a human would have to fix; never change anything.
"""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NS = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
YANDEX_SITEMAP_TAGS = {'loc', 'lastmod', 'changefreq', 'priority'}
# Yandex documents 120x120, 32x32, 16x16. SVG is recommended over all of them.
YANDEX_ICON_SIZES = {120, 32, 16}


def sitemap_findings(root=ROOT):
    """Yandex accepts only four tags and caps a file at 50k URLs / 50 MB."""
    path = root / 'sitemap.xml'
    raw = path.read_bytes()
    findings = []
    if len(raw) > 50 * 1024 * 1024:
        findings.append('sitemap larger than 50 MB')
    try:
        tree = ET.fromstring(raw)
    except ET.ParseError as error:
        return [f'sitemap is not valid XML: {error}']
    urls = tree.findall(f'{NS}url')
    if len(urls) > 50_000:
        findings.append(f'sitemap has {len(urls)} URLs, Yandex caps at 50000')
    allowed_host = 'https://scm-news.ru'
    for position, url in enumerate(urls, 1):
        tags = {child.tag.replace(NS, '') for child in url}
        unknown = tags - YANDEX_SITEMAP_TAGS
        if unknown:
            findings.append(f'url #{position}: tags Yandex ignores: {sorted(unknown)}')
        loc = url.find(f'{NS}loc')
        if loc is None or not (loc.text or '').startswith(allowed_host):
            findings.append(f'url #{position}: not on {allowed_host}')
    return findings


def icon_findings(root=ROOT):
    """Yandex recommends 120x120 and falls back to whatever icons it finds."""
    sizes = set()
    for name in ('favicon.ico',):
        path = root / name
        if not path.exists():
            continue
        data = path.read_bytes()
        if data[:4] == b'\x00\x00\x01\x00':
            count = int.from_bytes(data[4:6], 'little')
            for index in range(count):
                offset = 6 + index * 16
                width = data[offset] or 256
                sizes.add(width)
    for pattern in ('icons/**/*.png',):
        for path in root.glob(pattern):
            data = path.read_bytes()[:24]
            if data[:8] == b'\x89PNG\r\n\x1a\n':
                sizes.add(int.from_bytes(data[16:20], 'big'))
    return sorted(YANDEX_ICON_SIZES - sizes)


def check(root=ROOT):
    return sitemap_findings(root), icon_findings(root)


def main():
    sitemap_issues, missing_sizes = check()
    print(json.dumps({
        'yandex_sitemap_issues': sitemap_issues,
        'yandex_icon_sizes_missing': missing_sizes,
    }, ensure_ascii=False, indent=2))
    return 0 if not sitemap_issues else 1


if __name__ == '__main__':
    raise SystemExit(main())
