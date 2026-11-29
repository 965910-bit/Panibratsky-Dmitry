#!/usr/bin/env python3
"""Inventory requested catalog entries without claiming content completeness."""
import csv
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CatalogParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.in_title = False
        self.entries = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'li' and attrs.get('id', '').startswith('book-'):
            if self.current is not None:
                raise ValueError('nested catalog item')
            self.current = {'id': int(attrs['id'][5:]), 'title': [], 'links': []}
        elif self.current is not None and tag == 'h3':
            self.in_title = True
        elif self.current is not None and tag == 'a':
            self.current['links'].append(attrs.get('href', ''))

    def handle_data(self, data):
        if self.current is not None and self.in_title:
            self.current['title'].append(data)

    def handle_endtag(self, tag):
        if tag == 'h3':
            self.in_title = False
        elif tag == 'li' and self.current is not None:
            self.current['title'] = ' '.join(''.join(self.current['title']).split())
            self.entries.append(self.current)
            self.current = None


def main():
    parser = CatalogParser()
    parser.feed((ROOT / 'scm-reading-practice.html').read_text(encoding='utf-8'))
    entries = parser.entries
    if [item['id'] for item in entries] != list(range(1, 145)):
        raise ValueError('Expected catalog entries 1–144 once and in order')
    output = ROOT / 'audit' / 'КНИГИ-ОЧЕРЕДЬ-РАЗРАБОТКИ.csv'
    with output.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['номер', 'идентификация_по_каталогу', 'карточка_на_сайте', 'ссылки_из_карточки', 'проверка_полного_содержания', 'следующее_действие'])
        for item in entries:
            writer.writerow([item['id'], item['title'], f'scm-reading-practice.html#book-{item["id"]}',
                             ' | '.join(item['links']), 'не подтверждена',
                             'проверить доступный текст, оглавление и связь с материалами; зафиксировать пробелы'])


if __name__ == '__main__':
    main()
