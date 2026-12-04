#!/usr/bin/env python3
"""Report unresolved literal local links and unsafe new-tab links in tracked HTML.

Also flags `target="_blank"` links without `noopener`: the opened page then gets
a `window.opener` handle back, which is a real security defect, not a style nit.
Not a browser audit.
"""
import json
import posixpath
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from knowledge_inventory import ROOT, files, tracked_files


class References(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references = []
        self.skipped_dynamic = 0
        self.unsafe_blank = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        selected = []
        if tag == 'a':
            selected.append('href')
            if a.get('target') == '_blank' and 'noopener' not in (a.get('rel') or ''):
                self.unsafe_blank += 1
        if tag == 'link' and set(a.get('rel', '').lower().split()) & {'stylesheet', 'icon', 'manifest', 'apple-touch-icon'}:
            selected.append('href')
        if tag in {'script', 'img', 'iframe', 'source', 'audio', 'video', 'embed', 'input'}:
            selected.append('src')
        for attr in selected:
            value = a.get(attr, '')
            if not value:
                continue
            if any(c in value for c in '{}<>'):
                self.skipped_dynamic += 1
                continue
            try:
                url = urlsplit(value)
            except ValueError:
                self.references.append((self.getpos()[0], tag, attr, value, None))
                continue
            if url.scheme or url.netloc or not url.path:
                continue
            self.references.append((self.getpos()[0], tag, attr, value, unquote(url.path)))


def check_reference(page, path, known):
    if path is None:
        return None
    target = posixpath.normpath(path.lstrip('/') if path.startswith('/') else posixpath.join(posixpath.dirname(page), path))
    if target == '..' or target.startswith('../'):
        return None
    if path.endswith('/'):
        target = posixpath.join(target, 'index.html') if target != '.' else 'index.html'
    return target if target in known else None


def scan():
    known = set(tracked_files())
    issues, references, skipped, unsafe = [], 0, 0, 0
    for page in files():
        parser = References()
        parser.feed((ROOT / page).read_text(encoding='utf-8'))
        skipped += parser.skipped_dynamic
        unsafe += parser.unsafe_blank
        for line, tag, attr, value, path in parser.references:
            references += 1
            if check_reference(page, path, known) is None:
                issues.append({'page': page, 'line': line, 'tag': tag, 'attribute': attr, 'value': value})
    return {'pages': len(files()), 'local_references': references, 'dynamic_skipped': skipped,
            'unsafe_target_blank': unsafe, 'unresolved': issues}


def main():
    print(json.dumps(scan(), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
