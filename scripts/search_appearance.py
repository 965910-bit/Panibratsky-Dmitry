#!/usr/bin/env python3
"""Normalise search-appearance metadata on public sitemap pages and check it.

Only local HTML is inspected. This cannot prove indexing, ranking, rich results or
how Google renders a page. Behaviour follows Google's published guidance:

* robots meta directives belong in <head>; several may share one tag;
* max-image-preview:large allows larger image previews in Search and Discover;
* the site icon is read from <link rel="icon"> on the home page;
* og:image should be a content image, not a logo; Discover needs a wide image.

Every sitemap page gets one robots meta with max-image-preview:large, an icon and an
apple-touch-icon, plus page-specific 16:9 preview images where they exist.
"""
import argparse
import re
import sys
from pathlib import Path

from generate_sitemap import PAGES, ROOT

DIRECTIVE = 'index, follow, max-image-preview:large, max-snippet:-1'
ICON = 'icons/android/launchericon-192x192.png'
APPLE_ICON = 'icons/ios/icon-180.png'
# Yandex recommends 120x120 or SVG and says that when a page declares several
# icons the robot may pick any of them, apple-touch-icon included. Declaring
# the size we already ship removes that lottery. 192 stays for Android.
APPLE_120 = 'icons/ios/icon-120.png'
CARD_SIZE = (1200, 675)
CAREER_IMAGE = 'images/gerasimov-career-share.jpg'

# Page-specific preview cards (1200x675). Everything else uses the career card.
CARDS = {
    '': 'images/social/scm-news-knowledge.jpg',
    'about.html': 'images/social/scm-news-knowledge.jpg',
    'blog.html': 'images/social/scm-news-knowledge.jpg',
    'career.html': CAREER_IMAGE,
    'contact.html': 'images/social/scm-news-knowledge.jpg',
    'experience.html': 'images/social/scm-news-knowledge.jpg',
    'expertise.html': 'images/social/scm-news-knowledge.jpg',
    'prompts.html': 'images/social/scm-news-knowledge.jpg',
    'scm-architect.html': 'images/social/scm-news-knowledge.jpg',
    'scm-problems.html': 'images/social/scm-news-knowledge.jpg',
    'scm-metrics.html': 'images/social/scm-news-metrics.jpg',
    'scm-network-operations.html': 'images/social/scm-news-network.jpg',
    'scm-topic-catalog.html': 'images/social/scm-news-knowledge.jpg',
    'scm-knowledge.html': 'images/social/scm-news-network.jpg',
    'wiki.html': 'images/social/scm-news-knowledge.jpg',
    'calculators.html': 'images/social/scm-news-metrics.jpg',
    'rop-calculator.html': 'images/social/scm-news-knowledge.jpg',
    'demurrage-calculator.html': 'images/social/scm-news-knowledge.jpg',
    'kontur-360.html': 'images/social/kontur-360.png',
    'scm-review-questions.html': 'images/social/scm-news-knowledge.jpg',
}

STRIP = [
    re.compile(r'[ \t]*<meta[^>]+name="robots"[^>]*>[ \t]*\n?', re.I),
    re.compile(r'[ \t]*<link[^>]+rel="icon"[^>]*>[ \t]*\n?', re.I),
    re.compile(r'[ \t]*<meta[^>]+property="og:(?:image|site_name)(?::[a-z]+)?"[^>]*>[ \t]*\n?', re.I),
    re.compile(r'[ \t]*<meta[^>]+name="twitter:image"[^>]*>[ \t]*\n?', re.I),
    re.compile(r'[ \t]*<meta[^>]+name="twitter:card"[^>]*>[ \t]*\n?', re.I),
    # Social cards: a page without these shows the raw <title> and a scraped
    # sentence in a messenger preview, which is what most shared links look like.
    re.compile(r'[ \t]*<meta[^>]+property="og:(?:title|description|type|url)"[^>]*>[ \t]*\n?', re.I),
]
MANIFEST = re.compile(r'[ \t]*<link[^>]+rel="manifest"[^>]*>[ \t]*\n?', re.I)
APPLE_LINK = re.compile(r'[ \t]*(<link[^>]+rel="apple-touch-icon"[^>]*>)[ \t]*\n?', re.I)
CANONICAL = re.compile(r'([ \t]*<link[^>]+rel="canonical"[^>]*>)(\n?)', re.I)
DESCRIPTION = re.compile(r'<meta[^>]+name="description"[^>]+content="([^"]*)"', re.I)
OG_TITLE = re.compile(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', re.I)
PAGE_TITLE = re.compile(r'<title>(.*?)</title>', re.I | re.S)
OG_URL = re.compile(r'([ \t]*<meta[^>]+property="og:url"[^>]*>)(\n?)', re.I)


def image_size(path):
    """Return (width, height) for a PNG or JPEG file, or None when unknown."""
    data = path.read_bytes()
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    if data[:2] != b'\xff\xd8':
        return None
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            height = int.from_bytes(data[i + 5:i + 7], 'big')
            width = int.from_bytes(data[i + 7:i + 9], 'big')
            return width, height
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        i += 2 + int.from_bytes(data[i + 2:i + 4], 'big')
    return None


def block(pad, newline, tags, trailing=False):
    """Indent tags the way the page already indents its own <head> lines."""
    if not newline:
        return ''.join(tags) + (newline if trailing else '')
    return newline.join(pad + tag for tag in tags) + newline


def render(page, html):
    """Return the page HTML with search-appearance metadata normalised."""
    for pattern in STRIP:
        html = pattern.sub('', html)

    image = CARDS.get(page, CAREER_IMAGE)
    image_url = 'https://scm-news.ru/' + image
    size = image_size(ROOT / image) or CARD_SIZE

    head_end = html.lower().find('</head>')
    if head_end < 0:
        raise ValueError(f'{page or "index.html"}: no closing </head>')
    # Keep every apple-touch-icon the page already declares (e.g. several sizes).
    existing_apple = [m.group(1) for m in APPLE_LINK.finditer(html[:head_end])]
    html = APPLE_LINK.sub('', html)
    html = MANIFEST.sub('', html)

    match = CANONICAL.search(html)
    if not match:
        raise ValueError(f'{page or "index.html"}: no canonical link found')
    pad = match.group(1)[:len(match.group(1)) - len(match.group(1).lstrip())]
    newline = match.group(2)
    tags = [
        f'<meta name="robots" content="{DIRECTIVE}">',
        f'<link rel="icon" href="{ICON}" sizes="192x192" type="image/png">',
    ]
    tags += existing_apple or [f'<link rel="apple-touch-icon" href="{APPLE_ICON}">']
    # Guarantee a 120x120 exists even on pages that already had other sizes.
    if APPLE_120 not in ' '.join(tags):
        tags.append(f'<link rel="apple-touch-icon" href="{APPLE_120}" sizes="120x120">')
    tags.append('<link rel="manifest" href="manifest.json">')
    meta = block(pad, newline, tags, trailing=True)
    html = html[:match.end()] + meta + re.sub(r'^(?:[ \t]*\n)+', '', html[match.end():])

    head_end = html.lower().find('</head>')
    if head_end < 0:
        raise ValueError(f'{page or "index.html"}: no closing </head>')
    head = html[:head_end]
    alt = OG_TITLE.search(head) or PAGE_TITLE.search(head)
    alt_text = re.sub(r'\s+', ' ', alt.group(1)).strip() if alt else 'SCM News'
    alt_text = alt_text.replace('"', '&quot;')
    og = [
        f'<meta property="og:image" content="{image_url}">',
        # Google derives the site name from here; without it the brand is
        # whatever each individual <title> happens to say.
        '<meta property="og:site_name" content="SCM News">',
        f'<meta property="og:image:width" content="{size[0]}">',
        f'<meta property="og:image:height" content="{size[1]}">',
        f'<meta property="og:image:alt" content="{alt_text}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:image" content="{image_url}">',
    ]
    # The card is built from the page's own title and description, so a page that
    # improves its title improves its preview without a second edit.
    og.insert(0, f'<meta property="og:title" content="{alt_text}">')
    desc = DESCRIPTION.search(head)
    if desc:
        og.insert(1, f'<meta property="og:description" content="{desc.group(1).replace(chr(34), "&quot;")}">')
    og.append('<meta property="og:type" content="article">')
    # og:url is what stops a messenger and Google from merging the page with
    # the mirror or with an untagged copy.
    canonical_url = CANONICAL.search(html)
    if canonical_url:
        href = re.search(r'href="([^"]*)"', canonical_url.group(1))
        if href:
            og.append(f'<meta property="og:url" content="{href.group(1)}">')
    # The icon link is rewritten by this same function on every run, so it is a
    # stable anchor; using an existing og:url as the anchor duplicated it.
    anchor = html.find(f'<link rel="icon" href="{ICON}"')
    if anchor < 0:
        raise ValueError(f'{page or "index.html"}: icon anchor missing')
    close = html.index('>', anchor) + 1
    html = html[:close] + block(pad, '\n', og, trailing=True) + html[close:]
    return html


def verify(pages=PAGES, root=ROOT):
    """Return (failures, pages_needing_update)."""
    failures, stale = [], []
    for page in pages:
        name = page or 'index.html'
        path = root / name
        original = path.read_text(encoding='utf-8')
        try:
            updated = render(page, original)
        except ValueError as error:
            failures.append(str(error))
            continue
        if updated != original:
            stale.append(name)
        head = updated[:updated.lower().find('</head>')]
        checks = {
            'robots': head.count(f'content="{DIRECTIVE}"') == 1,
            'max-image-preview': 'max-image-preview:large' in head,
            'icon': head.count('rel="icon"') == 1,
            'apple': head.count('rel="apple-touch-icon"') >= 1,
            'apple_120': APPLE_120 in head,
            'manifest': head.count('rel="manifest"') == 1,
            'og:image': head.count('property="og:image"') == 1,
            'twitter:image': head.count('name="twitter:image"') == 1,
            'logo-not-preview': 'launchericon-512x512' not in head,
        }
        for key, ok in checks.items():
            if not ok:
                failures.append(f'{name}: check failed: {key}')
        image = CARDS.get(page, CAREER_IMAGE)
        if not (root / image).is_file():
            failures.append(f'{name}: preview image missing: {image}')
            continue
        size = image_size(root / image)
        if size is None:
            failures.append(f'{image}: unsupported image format')
        elif image.startswith('images/social/') and tuple(size) != CARD_SIZE:
            failures.append(f'{image}: expected {CARD_SIZE}, got {size}')
        elif image == CAREER_IMAGE and (size[0] < 1200 or size[0] / size[1] < 1.7):
            failures.append(f'{image}: preview too small or too square: {size}')
    return failures, stale


def apply(pages=PAGES, root=ROOT):
    updated = []
    for page in pages:
        path = root / (page or 'index.html')
        original = path.read_text(encoding='utf-8')
        changed = render(page, original)
        if changed != original:
            path.write_text(changed, encoding='utf-8')
            updated.append(page or 'index.html')
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='verify without writing')
    args = parser.parse_args()
    if not args.check:
        print(f'{len(apply())} pages updated.')
    failures, stale = verify()
    if failures:
        print('\n'.join(failures), file=sys.stderr)
        raise SystemExit(1)
    if stale:
        print('Metadata differs from the generator: ' + ', '.join(stale), file=sys.stderr)
        raise SystemExit(1)
    print(f'{len(PAGES)} sitemap pages: search appearance metadata verified.')


if __name__ == '__main__':
    main()
