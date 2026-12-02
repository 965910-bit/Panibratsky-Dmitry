"""Check that every sitemap page is reachable from the home page.

A page listed in the sitemap but linked only from an internal cabinet, or only
from another equally unreachable page, is an orphan: readers never see it in
navigation and crawlers reach it solely through the sitemap.

Reachability is a graph walk from ``index.html`` across pages that are
themselves in the sitemap, so a noindex cabinet cannot keep a public page alive
and two pages cannot vouch for each other without a path from the entry point.
"""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path
from urllib.parse import urlparse

LINK_RE = re.compile(r'(?:href|src)\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE)


def sitemap_paths(sitemap: Path) -> list[str]:
    text = sitemap.read_text(encoding='utf-8')
    paths = []
    for loc in re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', text):
        path = urlparse(loc).path.lstrip('/')
        paths.append(path or 'index.html')
    return paths


def _link_target(src: str, link: str) -> str | None:
    """Return the local page path a link points at, or None for external links."""
    link = link.strip()
    if not link or link.startswith(('#', 'mailto:', 'tel:', 'data:', 'javascript:')):
        return None
    parsed = urlparse(link)
    if parsed.scheme or link.startswith('//'):
        if parsed.netloc not in ('', 'scm-news.ru', 'www.scm-news.ru'):
            return None
    target = parsed.path
    if not target:
        return None
    if target.startswith('/'):
        return target.lstrip('/') or 'index.html'
    return str((Path(src).parent / target).as_posix())


def check(root: Path, pages: list[str] | None = None) -> list[tuple[str, str]]:
    """Return (page, reason) for sitemap pages unreachable from index.html."""
    root = Path(root)
    raw = pages if pages is not None else sitemap_paths(root / 'sitemap.xml')
    public = {(page or 'index.html') for page in raw}
    public.add('index.html')
    edges: dict[str, set[str]] = {}
    for src in public:
        source = root / src
        if not source.is_file():
            continue
        targets = set()
        for link in LINK_RE.findall(source.read_text(encoding='utf-8')):
            target = _link_target(src, link)
            if target and target != src and target in public:
                targets.add(target)
        edges[src] = targets

    seen = {'index.html'}
    queue = deque(['index.html'])
    while queue:
        for target in edges.get(queue.popleft(), ()):
            if target not in seen:
                seen.add(target)
                queue.append(target)

    return [(page, 'unreachable from index.html through public links')
            for page in sorted(public - seen)]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    problems = check(root)
    if problems:
        for page, reason in problems:
            print(f'{page}: {reason}')
        return 1
    print('Sitemap inlinks OK: every public page is reachable from the home page.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
