#!/usr/bin/env python3
"""Генерация главного меню (executive-nav) на страницах сайта.

Использование из корня репозитория:  python3 scripts/build_menu.py .
Меняет только блоки <nav class="executive-nav">…</nav> в *.html.
Структура меню задана в списке MENU ниже. Главная (index.html) использует
свой блок <nav class="site-nav"> и этим скриптом НЕ обновляется: её нужно
менять вручную по той же структуре (см. docs/SITE-GUIDE.md, раздел «Меню»).
Ссылки «/#…» на главной заменяются на «#…» (см. build_home_nav).
"""
import re, pathlib, sys

# (название группы, адрес группы, [(подзаголовок или None, [(адрес, подпись), ...]), ...])
MENU = [
 ("Обо мне", "about.html", [
   (None, [("experience.html","Опыт"),("career.html","Карьера"),("reviews.html","Отзывы")]),
   ("О проекте", [("business-plan.html","Концепция платформы"),("privacy.html","Политика конфиденциальности"),("scm-search-console-privacy.html","Конфиденциальность Search Console"),("scm-search-console-terms.html","Условия Search Console")]),
 ]),
 ("Экспертиза", "expertise.html", [
   ("Работы", [("/#cases","Результаты"),("projects.html","Проекты"),("certificates.html","Сертификаты")]),
   ("Кейсы", [("scm-case-studies.html","Кейсы SCM"),("scm-case-lab.html","Лаборатория кейсов"),("scm-sector-cases.html","Отраслевые кейсы"),("scm-advanced-practice.html","Дополнительные разборы"),("scm-architect.html","Архитектор цепи поставок")]),
   ("Практика", [("scm-flow-practice.html","Стратегия SCM"),("scm-procurement-practice.html","Закупки"),("scm-improvement-practice.html","Улучшение процессов"),("scm-network-operations.html","Проектирование сетей"),("scm-problems.html","Проблемы логистики")]),
   ("Развитие", [("scm-academy.html","Академия SCM"),("scm-internal-academy.html","Внутренняя академия"),("scm-leader-map.html","Карта лидера"),("scm-future-practice.html","AI и прогнозирование"),("scm-data-practice.html","Данные и BI"),("scm-sustainable-practice.html","Устойчивая цепь")]),
 ]),
 ("База знаний", "wiki.html", [
   ("Новости и блог", [("trends-logistics.html","Тренды логистики"),("trends.html","Новости логистики"),("digest.html","Дайджест"),("blog.html","Блог"),("kontur-360.html","Контур 360°")]),
   ("Инструменты", [("tools.html","Инструменты"),("scm-toolkit-guide.html","Справочник инструментов"),("checklist.html","Чек-лист"),("auditor.html","Аудитор"),("scm-diagnostic.html","Самопроверка запасов"),("scm-review-questions.html","Диагностика цепи"),("prompts.html","Промпты"),("kpi-center.html","KPI-центр"),("scm-metrics.html","Формулы KPI"),("scm-book-worksheet.html","Рабочий лист"),("inventory-methodology.html","Методика запасов"),("analytics.html","Рынок вакансий"),("scm-search-console.html","SCM Search Console")]),
   ("Калькуляторы", [("calculators.html","Все калькуляторы"),("reorder-point-calculator.html","Точка заказа"),("safety-stock-calculator.html","Страховой запас"),("rop-calculator.html","ROP и страховой запас"),("inventory-turnover-calculator.html","Оборачиваемость"),("demurrage-calculator.html","Простой транспорта")]),
   ("Энциклопедия", [("wiki.html","База знаний"),("scm-encyclopedia.html","SCM Wiki"),("scm-knowledge.html","Карта SCM"),("scm-navigator.html","Структура знаний"),("scm-topic-catalog.html","Каталог тем"),("tags.html","Теги и темы"),("library.html","Библиотека методологий"),("scm-reading-practice.html","Книги и практика"),("scm-practical-guides.html","Руководства SCM"),("scm-warehouse-equipment.html","Складская техника"),("/#resources","Материалы")]),
 ]),
]

def link(href, label, page):
    cur = ' aria-current="page"' if href == page else ''
    return f'<a href="{href}"{cur}>{label}</a>'

def build_nav(page):
    """Блок executive-nav для страницы page (имя файла)."""
    out = ['<nav class="executive-nav" id="executive-nav" aria-label="Основная навигация"><a href="/">Главная</a>']
    for title, ghref, sections in MENU:
        out.append(f'<div class="ex-group"><a href="{ghref}">{title}</a><details class="ex-dd"><summary aria-label="Подразделы: {title}">▾</summary><div class="ex-sub">')
        for label, items in sections:
            if label:
                out.append(f'<span class="ex-h">{label}</span>')
            out.extend(link(h, l, page) for h, l in items)
        out.append('</div></details></div>')
    out.append('<a class="executive-contact" href="contact.html">Связаться <span>↗</span></a></nav>')
    return ''.join(out)

def build_home_nav():
    """Блок site-nav для главной (index.html). Подставьте в index.html вручную или этой функцией."""
    out = ['<nav class="site-nav" id="site-nav" aria-label="Основная навигация"><a href="/" aria-current="page">Главная</a>']
    for title, gh, sections in MENU:
        out.append(f'<div class="sn-group"><a href="{gh}">{title}</a><details class="sn-dd"><summary aria-label="Подразделы: {title}">▾</summary><div class="sn-sub">')
        for label, items in sections:
            if label:
                out.append(f'<span class="sn-h">{label}</span>')
            for h, l in items:
                out.append(f'<a href="{h.replace("/#", "#")}">{l}</a>')
        out.append('</div></details></div>')
    out.append('<a class="nav-contact" href="contact.html">Связаться <span>↗</span></a></nav>')
    return ''.join(out)

NAV = re.compile(r'<nav class="executive-nav".*?</nav>', re.S)

def main(root):
    changed = 0
    for p in sorted(pathlib.Path(root).glob('*.html')):
        s = p.read_text(encoding='utf-8')
        if not NAV.search(s):
            continue
        new, n = NAV.subn(lambda m: build_nav(p.name), s)
        assert n == 1, p.name
        if new != s:
            p.write_text(new, encoding='utf-8')
            changed += 1
    print('changed', changed)

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '.')
