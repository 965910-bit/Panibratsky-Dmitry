import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ProcessAuditTests(unittest.TestCase):
    def test_scor_versions_and_raci_limits_are_explicit(self):
        s = (ROOT / 'scm-platform/processes.html').read_text(encoding='utf-8')
        for text in ('прежней версии SCOR', 'SCOR Digital Standard 14.0', 'Orchestrate на уровне 0',
                     'Order, Source, Transform, Fulfill, Return', 'В некоторых строках A не указан',
                     'https://www.ascm.org/corporate-solutions/standards-tools/scor-ds/',
                     'https://www.atlassian.com/work-management/project-management/raci-chart'):
            self.assertIn(text, s)
        self.assertEqual(len(re.findall(r'<table[^>]*tabindex="0"', s)), 4)

    def test_automation_claims_and_digital_twin_limits(self):
        s = (ROOT / 'scm-platform/processes.html').read_text(encoding='utf-8')
        automation = s.split('8. Рекомендации по автоматизации процессов', 1)[1].split('9. Связанные разделы', 1)[0]
        for claim in ('Снижение ошибок на 60%', 'рост скорости на 50%', '150 строк/час', 'ошибки &lt;0,3%', 'Снижение неликвидов на 30%', 'экономия топлива 10%', '5–15%', 'на 80%'):
            self.assertNotIn(claim, automation)
        self.assertIn('не обещанные результаты', automation)
        self.assertIn('сервис и безопасность', automation)
        self.assertIn('не обязателен для каждой цепи поставок', s)
        self.assertIn('не заменяет проверку безопасности', s)
        self.assertIn('проверка фактов и договора', s)


if __name__ == '__main__':
    unittest.main()
