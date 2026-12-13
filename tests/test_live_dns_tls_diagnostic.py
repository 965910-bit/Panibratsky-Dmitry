import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import live_dns_tls_diagnostic as d


class DnsTests(unittest.TestCase):
    def test_only_fixed_hosts_and_types(self):
        with self.assertRaises(ValueError): d.dig('evil.test', 'A')
        with self.assertRaises(ValueError): d.dig(d.WWW, 'TXT')

    def test_cname_and_github_addresses_are_classified(self):
        def query(host, kind):
            return {('scm-news.ru','A'): ['185.199.108.153'],
                    ('www.scm-news.ru','A'): ['965910-bit.github.io','185.199.109.153'],
                    ('www.scm-news.ru','CNAME'): ['965910-bit.github.io']}.get((host,kind), [])
        result=d.dns_probe(query)
        self.assertEqual(result['www']['cname'],'owner_github_io')
        self.assertTrue(result['www']['a_only_github_pages'])
        self.assertTrue(result['apex']['a_only_github_pages'])
        self.assertFalse(result['apex']['caa_present'])

    def test_unknown_dns_not_misclassified(self):
        def query(host, kind): raise OSError('private details')
        result=d.dns_probe(query)
        self.assertEqual(result['www']['cname'],'unknown')
        self.assertIsNone(result['www']['a_present'])
        self.assertNotIn('private details',str(result))

if __name__ == '__main__': unittest.main()
