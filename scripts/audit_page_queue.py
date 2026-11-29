#!/usr/bin/env python3
"""Create an honest page-level work queue from the tracked HTML snapshot."""
import argparse
import csv
from pathlib import Path
from knowledge_inventory import ROOT, build

# Narrow evidence references: partial means selected elements only, not a whole-page audit.
PARTIAL = {
    'scm-platform/tasks-registry.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'cabinet.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/audit-registry.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/meeting-protocol.htm': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/meetings-list.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/inventory-methodology.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/processes.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/planner.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-platform/report-generator.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'scm-metrics.html': 'audit/СОДЕРЖАТЕЛЬНЫЙ-АУДИТ-НАЧАЛО.md',
    'calculators.html': 'audit/FACTCHECK-INVENTORY-MODELS-2026-11-17.md',
    'scm-platform/calculators.html': 'audit/FACTCHECK-INVENTORY-MODELS-2026-11-17.md',
    'library.html': 'audit/FACTCHECK-LIBRARY-2026-11-17.md',
    'scm-platform/library.html': 'audit/FACTCHECK-LIBRARY-2026-11-17.md',
    'scm-platform/auditor.html': 'audit/AUDIT-CHECKLIST-SAFETY-2026-11-17.md',
    'scm-platform/checklists.html': 'audit/AUDIT-CHECKLIST-SAFETY-2026-11-17.md',
    'scm-reading-practice.html': 'audit/FACTCHECK-LIBRARY-2026-11-17.md',
    'scm-network-operations.html': 'audit/FACTCHECK-LIBRARY-2026-11-17.md',
    'scm-practical-guides.html': 'audit/FACTCHECK-LIBRARY-2026-11-17.md',
    'trends.html': 'audit/FACTCHECK-TRENDS-2026-11.md',
    'trends-logistics.html': 'audit/FACTCHECK-TRENDS-2026-11.md',
    'business-plan.html': 'audit/FACTCHECK-TRENDS-2026-11.md',
}
VERIFY = {'google4d160d44d70a9cf5.html', 'yandex_108fc8ce05da4c6d.html'}


def classify(page):
    if page in VERIFY:
        return 'служебное подтверждение', 'P3'
    if page.startswith('scm-platform/'):
        return 'платформа: интерактивные данные и логика', 'P0'
    if page in ('admin.html', 'analytics.html', 'auditor.html', 'cabinet.html', 'checklist.html', 'kpi-center.html', 'login.html', 'promotion.html', 'inventory-methodology.html'):
        return 'приложение: данные, доступ или показатели', 'P0'
    if any(word in page for word in ('calculator', 'metrics', 'diagnostic', 'case-lab')):
        return 'расчёты и показатели', 'P0'
    if page in ('projects.html', 'career.html', 'business-plan.html', 'certificates.html'):
        return 'личные утверждения или бизнес-модель', 'P0'
    if page in ('news.html', 'trends.html', 'trends-logistics.html', 'data-hub.html'):
        return 'новости, прогнозы и данные', 'P1'
    return 'контент, навигация или приложение: уточнить вручную', 'P1'


def rows():
    inventory, _, _ = build()
    for page, digest, sitemap, title, h1, headings, ids, external in inventory:
        category, priority = classify(page)
        evidence = PARTIAL.get(page, '')
        status = 'частично проверены отдельные элементы' if evidence else 'содержательная проверка не подтверждена'
        yield (page, digest, category, priority, status, evidence, sitemap, headings, external)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'audit' / 'knowledge-inventory' / 'page-review-queue.csv')
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(('path', 'sha256', 'preliminary_category', 'priority', 'semantic_status', 'partial_evidence', 'in_sitemap', 'heading_count', 'external_link_count'))
        writer.writerows(rows())


if __name__ == '__main__':
    main()
