#!/usr/bin/env python3
"""Compare what people search for with what the site actually answers.

Two questions, deliberately kept apart:

  demand    how often a phrase is searched (Yandex Wordstat, brought in by hand)
  coverage  whether every word of that phrase appears in the site's text

Coverage is a word-level check, not a semantic one. A page that uses the
words of a query may still fail to answer it, and a page that answers it may
use different words. The output says which pages carry the phrase and leaves
the judgement to a person.

Wordstat has no public API, so the CSV is exported from wordstat.yandex.ru
and passed in. Nothing here reaches the network.
"""
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Words that carry no topic on their own: matching them would mark every page
# as covering everything.
STOP = {
    'и', 'в', 'во', 'на', 'с', 'со', 'по', 'для', 'что', 'как', 'это', 'не',
    'или', 'а', 'но', 'из', 'от', 'до', 'за', 'при', 'об', 'о', 'же', 'ли',
    'the', 'a', 'of', 'to', 'in', 'and', 'for',
    'это', 'такое', 'такой', 'какой', 'какие', 'чем', 'где', 'когда', 'почему',
    'своими', 'руками', 'нужно', 'можно', 'надо',
}
MIN_WORD = 3

# People search in words the site may not use. Without this a real answer is
# reported as a gap, which is the expensive direction of error: it sends
# someone off to write a page that already exists under another name.
ALIASES = {
    # Only single-word or genuinely distinctive synonyms. 'прямая поставка' was
    # here and had to go: both words occur separately all over the site, so a
    # page mentioning 'прямая' near 'поставка' looked like it covered
    # dropshipping. An alias must be as distinctive as the term it stands for.
    'драй порт': ['дропшиппинг'],
    'дроп порт': ['дропшиппинг'],
    'соп': ['s&op'],
    'сбт': ['s&t'],
    # 'incoterms' was a synonym here and produced false coverage: a query
    # "инкотермс 2020 таблица" matched a page whose only relevant word was
    # "incoterms", with no table anywhere. A synonym must keep every content
    # word of the query or it silently drops half of it.
    'неликвиды': ['неликвид'],
    'кросс докинг': ['cross-docking'],
    'последняя миля': ['last mile'],
}


# 's&op' lost its 'op' to the length filter because the ampersand became a
# space: 's op'. Write such abbreviations the way the site writes them.
ABBREVIATIONS = {'s&op': 'sop', 's&t': 'st', 's&oe': 'soe'}


def normalise(text):
    lowered = text.lower()
    for short, plain in ABBREVIATIONS.items():
        lowered = lowered.replace(short, plain)
    return re.sub(r'[^a-zа-я0-9ё]+', ' ', lowered)


def expand(text):
    """Add known synonyms of a phrase before stemming.

    'драй-порт' is a common misspelling of dropshipping; the site says
    'дропшиппинг', so without the alias a covered topic reads as a gap.
    """
    lowered = normalise(text)
    extra = []
    for alias, synonyms in ALIASES.items():
        if normalise(alias) in lowered:
            extra.extend(synonyms)
    return text + (' ' + ' '.join(extra) if extra else '')


def words(text):
    """Topic-bearing words, reduced to stems so 'запас' matches 'запасами'."""
    out = []
    for w in normalise(expand(text)).split():
        # Two-letter Latin words are abbreviations (S&OP, S&T), not noise, so
        # they clear the filter the length rule would drop them by.
        short_abbreviation = len(w) == 2 and w.isascii() and w.isalpha()
        if (len(w) < MIN_WORD and not short_abbreviation) or w in STOP:
            continue
        # Six characters keeps enough of the stem for Russian inflection without
        # collapsing distinct concepts ('закупка' and 'заказ' stay apart).
        out.append(w[:6])
    return out


BOILERPLATE = re.compile(
    r'<(script|style|nav|header|footer)\b.*?</\1>'
    r'|<!--.*?-->'
    r'|<input[^>]*>'
    r'|<[^>]+(?:placeholder|aria-label|title|alt|content)="[^"]*"[^>]*>',
    re.S | re.I)


def body_text(html):
    """Visible text only.

    Without this a query counts as covered because its word sits in a search
    placeholder or an aria-label -- which is how 'таможня' once looked covered
    on a page whose only mention of it was a hint inside an input box.
    """
    text = BOILERPLATE.sub(' ', html)
    text = re.sub(r'<[^>]+>', ' ', text)
    return text


def load_pages(root=ROOT):
    """Every indexed page, as a bag of stemmed words from its visible text."""
    from xml.etree import ElementTree
    ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
    tree = ElementTree.parse(root / 'sitemap.xml')
    pages = {}
    for node in tree.getroot().findall(ns + 'url'):
        url = node.find(ns + 'loc').text
        rel = url.replace('https://scm-news.ru/', '') or 'index.html'
        path = root / rel
        if not path.exists():
            continue
        text = body_text(path.read_text(encoding='utf-8', errors='replace'))
        pages[rel] = set(words(text))
    return pages


def load_markup(root=ROOT):
    """Raw HTML of each indexed page.

    load_texts() strips the tags by design, which also strips the JSON-LD.
    Reading Person from a stripped text is impossible, so the raw markup is
    kept separately rather than making the text loader do two jobs.
    """
    from xml.etree import ElementTree
    ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
    tree = ElementTree.parse(root / 'sitemap.xml')
    out = {}
    for node in tree.getroot().findall(ns + 'url'):
        rel = node.find(ns + 'loc').text.replace('https://scm-news.ru/', '') or 'index.html'
        path = root / rel
        if path.exists():
            out[rel] = path.read_text(encoding='utf-8', errors='replace')
    return out


def load_texts(root=ROOT):
    from xml.etree import ElementTree
    ns = '{http://www.sitemaps.org/schemas/sitemap/0.9}'
    tree = ElementTree.parse(root / 'sitemap.xml')
    texts = {}
    for node in tree.getroot().findall(ns + 'url'):
        rel = node.find(ns + 'loc').text.replace('https://scm-news.ru/', '') or 'index.html'
        path = root / rel
        if path.exists():
            texts[rel] = body_text(path.read_text(encoding='utf-8', errors='replace'))
    return texts


def read_wordstat(path):
    """Read a Wordstat export.

    Accepts a header row and tolerates either column order, because the export
    is pasted together by hand. Returns [(phrase, count)] with junk dropped.
    """
    rows = []
    with open(path, encoding='utf-8-sig', newline='') as handle:
        for raw_line in handle:
            # Tab first: a comma inside a query ("№4 (13), 2026") would
            # otherwise split the phrase and leave the count in the middle.
            if '\t' in raw_line:
                row = raw_line.rstrip('\r\n').split('\t')
            else:
                row = next(csv.reader([raw_line]))
            cells = [c.strip() for c in row if c and c.strip()]
            if len(cells) < 2:
                continue
            # The count is taken from the end of the row, never by scanning for
            # any number: a real query was "журнал «логистика 360» №4 (13), 2026"
            # and the old scan read 2026 as the impression count.
            tail = cells[-1]
            if not re.fullmatch(r'\d[\d\s\u00a0]*', tail):
                continue
            number = int(re.sub(r'\D', '', tail))
            phrase = ' '.join(cells[:-1]).strip()
            if not phrase or number is None:
                continue
            if phrase.lower() in ('запрос', 'слово', 'поисковый запрос', 'фраза'):
                continue  # header
            if number <= 0:
                continue
            rows.append((phrase, number))
    return rows


def depth(phrase, text):
    """How many times the phrase's rarest topic word occurs.

    It answers a different question from "is the word present": a single
    mention in a passing sentence is not a page about the topic. Counted on the
    rarest word so a common word like 'этапы' cannot inflate the number.
    """
    wanted = words(phrase)
    if not wanted:
        return 0
    flat = normalise(text).split()
    counts = [sum(1 for w in flat if w.startswith(stem)) for stem in wanted]
    return min(counts) if counts else 0


def variants(phrase):
    """The phrase itself plus one variant per known alias.

    A variant is an alternative, not an addition: a query must match all words
    of *some* variant, otherwise 'драй-порт' would require the site to contain
    the misspelling as well as the correct term.

    A variant only counts when it keeps every content word of the query. An
    alias that replaces the whole phrase would match on one distinctive word
    and report a page as answering a question it never addresses.
    """
    base = [w for w in normalise(phrase).split() if len(w) >= MIN_WORD and w not in STOP]
    out = [[b[:6] for b in base]]
    lowered = normalise(phrase)
    for alias, synonyms in ALIASES.items():
        if normalise(alias) in lowered:
            for synonym in synonyms:
                words_ = [w for w in normalise(synonym).split()
                          if len(w) >= MIN_WORD and w not in STOP]
                if words_:
                    out.append([w[:6] for w in words_])
    return [v for v in out if v]


def coverage(phrase, pages, texts=None):
    """Pages that use every topic word of some variant; deepest first.

    Returns [(name, depth)] so the caller can tell a page about the topic from
    a page that merely mentions it.
    """
    wanted = words(phrase)
    if not wanted:
        return []
    alts = variants(phrase)
    hits = []
    for name, bag in pages.items():
        if not any(all(w in bag for w in alt) for alt in alts):
            continue
        if texts is not None and name in texts:
            hits.append((name, depth(phrase, texts[name])))
        else:
            hits.append((name, len(bag)))
    hits.sort(key=lambda x: -x[1])
    return hits


# Below this many mentions the phrase is a passing reference, not a topic.
# A person's full name is the exception: it appears once, in the sentence that
# introduces them, and that once is the answer. Counting it twice would ask a
# page to repeat the name for no reader's benefit.
SHALLOW = 2


def names_the_person(page_text, phrase):
    """True when the page presents the phrase as a person's name.

    Structured data is the machine-readable form of "this page is about this
    person", so it is the honest signal, not a second mention in prose.
    """
    import json

    def people(node):
        """Walk every level: about.html nests Person inside ProfilePage as
        mainEntity, and a top-level-only scan missed it."""
        if isinstance(node, dict):
            if node.get('@type') == 'Person':
                yield node
            for value in node.values():
                yield from people(value)
        elif isinstance(node, list):
            for value in node:
                yield from people(value)

    wanted = [part for part in normalise(phrase).split() if len(part) >= MIN_WORD]
    if not wanted:
        return False
    for match in re.finditer(r'<script type="application/ld\+json">(.*?)</script>',
                             page_text, re.S):
        try:
            data = json.loads(match.group(1))
        except ValueError:
            continue
        for person in people(data):
            name = normalise(str(person.get('name', '')))
            if all(part in name for part in wanted):
                return True
    return False


def analyse(rows, pages, texts=None, markup=None):
    """Status is one of: covered, thin, gap.

    thin exists because the first version reported a page as covering
    'таможенное оформление' when the word appeared once in a hint. A page that
    names a topic twice is not a page about it, and calling it covered would
    hide the gap the report exists to find.
    """
    report = []
    for phrase, count in sorted(rows, key=lambda r: -r[1]):
        hits = coverage(phrase, pages, texts)
        deep = [(n, d) for n, d in hits if d >= SHALLOW]
        if not deep and texts:
            # A profile page that names the person in structured data is a
            # full answer even though the name appears once.
            named = [n for n, _ in hits
                     if markup and n in markup and names_the_person(markup[n], phrase)]
            if named:
                deep = [(named[0], SHALLOW)]
        if deep:
            status = 'covered'
        elif hits:
            status = 'thin'
        else:
            status = 'gap'
        report.append({
            'phrase': phrase,
            'count': count,
            'pages': [n for n, _ in (deep or hits)],
            'depth': (deep or hits)[0][1] if hits else 0,
            'status': status,
        })
    return report


def summary(report):
    total = sum(r['count'] for r in report)
    covered = sum(r['count'] for r in report if r['status'] == 'covered')
    thin = sum(r['count'] for r in report if r['status'] == 'thin')
    gaps = [r for r in report if r['status'] == 'gap']
    return {
        'phrases': len(report),
        'demand_total': total,
        'demand_covered': covered,
        'demand_thin': thin,
        'demand_gap': total - covered - thin,
        'share_covered': round(covered / total, 3) if total else None,
        'share_thin': round(thin / total, 3) if total else None,
        'gap_phrases': len(gaps),
        'gaps': gaps,
        'thin_phrases': [r for r in report if r['status'] == 'thin'],
    }


def main(argv):
    if len(argv) != 1:
        print('usage: demand_coverage.py wordstat.csv [--json out.json]', file=sys.stderr)
        return 2
    source = Path(argv[0])
    if not source.exists():
        print('нет файла: ' + str(source), file=sys.stderr)
        return 2
    report = analyse(read_wordstat(source), load_pages(), load_texts(), load_markup())
    result = summary(report)
    print('фраз: %d, суммарный спрос: %d' % (result['phrases'], result['demand_total']))
    if result['share_covered'] is not None:
        print('покрыто: %d%%, только упомянуто: %d%%, нет совсем: %d%%' % (
            round(result['share_covered'] * 100), round(result['share_thin'] * 100),
            100 - round(result['share_covered'] * 100) - round(result['share_thin'] * 100)))
    print('\n== НЕТ СОВСЕМ (по убыванию спроса) ==')
    for row in result['gaps'][:40]:
        print('%7d  %s' % (row['count'], row['phrase']))
    print('\n== ТОЛЬКО УПОМЯНУТО (тема не раскрыта) ==')
    for row in result['thin_phrases'][:20]:
        print('%7d  %-46s %s' % (row['count'], row['phrase'], ', '.join(row['pages'][:2])))
    print('\n== РАСКРЫТО ==')
    for row in [r for r in report if r['status'] == 'covered'][:20]:
        print('%7d  %-46s %-34s упоминаний: %d' % (
            row['count'], row['phrase'], row['pages'][0] if row['pages'] else '', row['depth']))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
