#!/usr/bin/env python3
"""Non-blocking visual smoke check using Obscura v0.2.8.

Reads all URLs from sitemap.xml, captures screenshots with Obscura
(no stealth, no proxy), flags pages with fewer than 20 words as
potential blank/white screens, and always exits 0.
"""
import os
import re
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

SITEMAP_PATH = Path('sitemap.xml')
OUT_DIR = Path(os.environ.get('OBSCURA_OUT_DIR', 'obscura-smoke-artifacts'))
MIN_WORDS = 20


def load_sitemap_urls(path=SITEMAP_PATH):
    if not path.exists():
        return []
    tree = ET.parse(path)
    root = tree.getroot()
    ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
    urls = [el.text.strip() for el in root.findall('.//sm:loc', ns) if el.text]
    if not urls:
        urls = [el.text.strip() for el in root.findall('.//loc') if el.text]
    return urls


def count_words(html_text):
    text = re.sub(r'<script[^>]*>.*?</script>', ' ', html_text, flags=re.S | re.I)
    text = re.sub(r'<style[^>]*>.*?</style>', ' ', text, flags=re.S | re.I)
    text = re.sub(r'<[^>]+>', ' ', text)
    return len(re.findall(r'\w+', text))


def check_url(url, idx, out_dir, obscura_bin='obscura'):
    slug = re.sub(r'[^a-zA-Z0-9._-]+', '_', url.replace('https://', '').replace('http://', ''))
    shot = out_dir / f'{idx:02d}_{slug[:80]}.png'
    words = None
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            html = resp.read().decode('utf-8', errors='replace')
            words = count_words(html)
    except Exception as exc:
        print(f'[WARN] {url}: fetch failed ({exc})')

    if words is not None and words < MIN_WORDS:
        print(f'[BLANK?] {url}: only {words} words (< {MIN_WORDS})')
        blank_flag = True
    else:
        blank_flag = False

    try:
        subprocess.run(
            [obscura_bin, 'screenshot', url, '-o', str(shot)],
            check=False,
            timeout=30,
        )
    except Exception as exc:
        print(f'[WARN] {url}: obscura failed ({exc})')
    return blank_flag


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    urls = load_sitemap_urls()
    print(f'Obscura visual smoke: {len(urls)} URLs from sitemap.xml')
    obscura_bin = os.environ.get('OBSCURA_BIN', 'obscura')
    blank_urls = []
    for idx, url in enumerate(urls, start=1):
        if check_url(url, idx, OUT_DIR, obscura_bin=obscura_bin):
            blank_urls.append(url)
    report_path = os.environ.get('OBSCURA_REPORT_FILE')
    if report_path:
        lines = [
            f'Obscura визуальный смоук: проверено {len(urls)} URL',
            f'Подозрение на белый экран (<{MIN_WORDS} слов): {len(blank_urls)}',
        ]
        lines.extend(f'- {u}' for u in blank_urls[:10])
        Path(report_path).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
