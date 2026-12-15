#!/usr/bin/env python3
"""Build the catalog queue from site entries and the separately recorded card reviews.

The ledger records only what was inspected, not ownership, reproduction rights or
full-text coverage. Missing reviews remain unrecorded; they are never inferred
from the presence of a publisher URL in the HTML.
"""
import argparse
import csv
from html.parser import HTMLParser
import io
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / 'audit' / 'КНИГИ-ПРОВЕРКА-КАРТОЧЕК.csv'
EXCERPT_LEDGER = ROOT / 'audit' / 'КНИГИ-ПРОВЕРКА-ФРАГМЕНТОВ.csv'
OUTPUT = ROOT / 'audit' / 'КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv'
LEDGER_FIELDS = ['номер', 'просмотренная_карточка_издателя', 'объём_проверки', 'примечание']
EXCERPT_FIELDS = ['номер', 'источники', 'объём_просмотра', 'границы_проверки']
QUEUE_FIELDS = [
    'номер', 'идентификация_по_каталогу', 'карточка_на_сайте', 'ссылки_из_карточки',
    'проверка_полного_содержания', 'следующее_действие', 'объём_проверки_карточки',
    'просмотренная_карточка_издателя', 'примечание_к_проверке_карточки',
    'объём_просмотренного_оглавления_или_фрагмента', 'источники_просмотренного_текста',
    'границы_проверки_текста', 'самостоятельные_материалы_по_подписи_карточки',
]

# The last queue field is deliberately labelled as an extraction from the card,
# not an assertion that a link proves coverage or full understanding of a book.
INDEPENDENT_MATERIAL = re.compile(
    r'самостоятельн\w*\s+(?:пример|разбор|материал|сценари|модел)', re.IGNORECASE)


class CatalogParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.in_title = False
        self.paragraph = None
        self.entries = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'li' and attrs.get('id', '').startswith('book-'):
            if self.current is not None:
                raise ValueError('nested catalog item')
            self.current = {'id': int(attrs['id'][5:]), 'title': [], 'links': [],
                            'independent_links': []}
        elif self.current is not None and tag == 'h3':
            self.in_title = True
        elif self.current is not None and tag == 'p':
            self.paragraph = {'text': [], 'links': []}
        elif self.current is not None and tag == 'a':
            href = attrs.get('href', '')
            self.current['links'].append(href)
            if self.paragraph is not None:
                self.paragraph['links'].append(href)

    def handle_data(self, data):
        if self.current is not None and self.in_title:
            self.current['title'].append(data)
        if self.paragraph is not None:
            self.paragraph['text'].append(data)

    def handle_endtag(self, tag):
        if tag == 'h3':
            self.in_title = False
        elif tag == 'p' and self.current is not None and self.paragraph is not None:
            text = ' '.join(''.join(self.paragraph['text']).split())
            if INDEPENDENT_MATERIAL.search(text):
                for href in self.paragraph['links']:
                    url = urlsplit(href)
                    # Only local page fragments, not publisher URLs, are listed.
                    if (not url.scheme and not url.netloc and not url.query and url.fragment
                            and (not url.path or ('/' not in url.path and url.path.endswith('.html')))):
                        if href not in self.current['independent_links']:
                            self.current['independent_links'].append(href)
            self.paragraph = None
        elif tag == 'li' and self.current is not None:
            self.current['title'] = ' '.join(''.join(self.current['title']).split())
            self.entries.append(self.current)
            self.current = None
            self.paragraph = None


def read_review_ledger(path):
    """Load manually recorded reviews. A link alone is not evidence of review."""
    reviews = {}
    with Path(path).open(encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != LEDGER_FIELDS:
            raise ValueError('Unexpected publisher-card ledger columns')
        for row in reader:
            raw_id = row.get('номер', '')
            if None in row or not raw_id.isdecimal() or not 1 <= int(raw_id) <= 144:
                raise ValueError(f'Invalid publisher-card review number: {raw_id!r}')
            number = int(raw_id)
            if number in reviews:
                raise ValueError(f'Duplicate publisher-card review: {number}')
            url = row.get('просмотренная_карточка_издателя') or ''
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or parsed.netloc != 'www.koganpage.com' or not parsed.path or parsed.query or parsed.fragment:
                raise ValueError(f'Invalid publisher-card URL for {number}')
            if row.get('объём_проверки') != 'метаданные карточки' or row.get('примечание') is None:
                raise ValueError(f'Invalid review scope for {number}')
            reviews[number] = row
    return reviews


def read_excerpt_ledger(path):
    """Load explicitly inspected tables of contents/fragments, never infer them from a link."""
    excerpts = {}
    with Path(path).open(encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != EXCERPT_FIELDS:
            raise ValueError('Unexpected excerpt ledger columns')
        for row in reader:
            raw_id = row.get('номер', '')
            if None in row or not raw_id.isdecimal() or not 1 <= int(raw_id) <= 144:
                raise ValueError(f'Invalid excerpt review number: {raw_id!r}')
            number = int(raw_id)
            if number in excerpts:
                raise ValueError(f'Duplicate excerpt review: {number}')
            urls = (row.get('источники') or '').split(' | ')
            for url in urls:
                parsed = urlsplit(url)
                if (parsed.scheme != 'https' or parsed.netloc not in {'www.koganpage.com', 'cdn.koganpage.com'}
                        or not parsed.path or parsed.query or parsed.fragment):
                    raise ValueError(f'Invalid excerpt source for {number}')
            if not (row.get('объём_просмотра') or '').strip() or not (row.get('границы_проверки') or '').strip():
                raise ValueError(f'Missing excerpt scope or limitations for {number}')
            excerpts[number] = row
    return excerpts


def identify_reviewed_card_url(url, reviews):
    """Map an observed publisher URL to exactly one ledger entry, without guessing.

    This only matches the already-recorded URL; it does not fetch the page or
    verify that the description of an excerpt is accurate.
    """
    matches = [number for number, review in reviews.items()
               if review['просмотренная_карточка_издателя'] == url]
    if len(matches) != 1:
        raise ValueError('Observed publisher URL must match exactly one recorded card')
    return matches[0]


def queue_rows(entries, reviews, excerpts):
    if [item['id'] for item in entries] != list(range(1, 145)):
        raise ValueError('Expected catalog entries 1–144 once and in order')
    unknown = (set(reviews) | set(excerpts)) - {item['id'] for item in entries}
    if unknown:
        raise ValueError(f'Reviews for unknown catalog entries: {sorted(unknown)}')
    rows = []
    for item in entries:
        review = reviews.get(item['id'])
        excerpt = excerpts.get(item['id'])
        if review and review['просмотренная_карточка_издателя'] not in item['links']:
            raise ValueError(f'Reviewed publisher card is missing from book-{item["id"]}')
        if review and excerpt:
            scope = excerpt['объём_просмотра'].lower()
            is_web_contents = 'веб-оглавлен' in scope or 'веб- и pdf-оглавлен' in scope
            if (is_web_contents and review['просмотренная_карточка_издателя']
                    not in excerpt['источники'].split(' | ')):
                raise ValueError(f'Web contents source does not match reviewed card for book-{item["id"]}')
        rows.append({
            'номер': item['id'],
            'идентификация_по_каталогу': item['title'],
            'карточка_на_сайте': f'scm-reading-practice.html#book-{item["id"]}',
            'ссылки_из_карточки': ' | '.join(item['links']),
            'проверка_полного_содержания': 'не подтверждена',
            'следующее_действие': 'проверить доступный текст, оглавление и связь с материалами; зафиксировать пробелы',
            'объём_проверки_карточки': review['объём_проверки'] if review else 'не зафиксирован',
            'просмотренная_карточка_издателя': review['просмотренная_карточка_издателя'] if review else '',
            'примечание_к_проверке_карточки': review['примечание'] if review else '',
            'объём_просмотренного_оглавления_или_фрагмента': excerpt['объём_просмотра'] if excerpt else 'не зафиксирован',
            'источники_просмотренного_текста': excerpt['источники'] if excerpt else '',
            'границы_проверки_текста': excerpt['границы_проверки'] if excerpt else '',
            'самостоятельные_материалы_по_подписи_карточки': ' | '.join(item['independent_links']) or 'не зафиксированы',
        })
    return rows


def render_queue(entries, reviews, excerpts):
    # Validate everything before touching the existing output.
    rows = queue_rows(entries, reviews, excerpts)
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=QUEUE_FIELDS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def summarize_queue(rows):
    """Count recorded evidence, not book comprehension or coverage of topics."""
    targets = set()
    missing_excerpt_numbers = []
    for row in rows:
        if row['объём_просмотренного_оглавления_или_фрагмента'] == 'не зафиксирован':
            missing_excerpt_numbers.append(int(row['номер']))
        links = row['самостоятельные_материалы_по_подписи_карточки']
        if links != 'не зафиксированы':
            targets.update(links.split(' | '))
    return {
        'catalog_positions': len(rows),
        'publisher_card_reviews_recorded': sum(
            row['объём_проверки_карточки'] != 'не зафиксирован' for row in rows),
        'contents_or_excerpt_reviews_recorded': len(rows) - len(missing_excerpt_numbers),
        'contents_or_excerpt_reviews_unrecorded': len(missing_excerpt_numbers),
        'unrecorded_contents_or_excerpt_numbers': missing_excerpt_numbers,
        'cards_with_labeled_independent_links': sum(
            row['самостоятельные_материалы_по_подписи_карточки'] != 'не зафиксированы'
            for row in rows),
        'distinct_labeled_independent_targets': len(targets),
        'full_text_review_unconfirmed': sum(
            row['проверка_полного_содержания'] == 'не подтверждена' for row in rows),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--check', action='store_true', help='verify the queue without rewriting it')
    cli.add_argument('--summary', action='store_true',
                     help='print recorded evidence counts as JSON without rewriting the queue')
    cli.add_argument('--identify-url', metavar='URL',
                     help='match an observed publisher card URL to its catalog number without writing')
    args = cli.parse_args()
    if args.identify_url and (args.check or args.summary):
        cli.error('--identify-url cannot be combined with --check or --summary')
    parser = CatalogParser()
    parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
    reviews, excerpts = read_review_ledger(LEDGER), read_excerpt_ledger(EXCERPT_LEDGER)
    result = render_queue(parser.entries, reviews, excerpts)
    if args.identify_url:
        number = identify_reviewed_card_url(args.identify_url, reviews)
        print(json.dumps({'number': number, 'catalog_title': parser.entries[number - 1]['title'],
                          'recorded_publisher_url': args.identify_url}, ensure_ascii=False, indent=2))
        return
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_bytes() != result.encode('utf-8'):
            raise SystemExit('Book coverage queue is stale; run python3 scripts/book_coverage_queue.py')
        if not args.summary:
            print('Book coverage queue is up to date.')
    elif not args.summary:
        OUTPUT.write_bytes(result.encode('utf-8'))
    if args.summary:
        print(json.dumps(summarize_queue(queue_rows(parser.entries, reviews, excerpts)),
                         ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
