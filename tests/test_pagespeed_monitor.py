import json
import re
import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import pagespeed_monitor as p


def affected_by_minimatch_cache_advisory(version):
    # This is a narrow check of a single published range, not a general audit.
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Expected a stable pinned version')
    major, minor, patch_version = map(int, version.split('.'))
    return (major, minor) == (11, 0) and 6 <= patch_version <= 9


class Tests(unittest.TestCase):
    def data(self):return {'lighthouseResult':{'requestedUrl':p.SITE,'finalDisplayedUrl':p.SITE,'categories':{'performance':{'score':.87}},'audits':{'largest-contentful-paint':{'numericValue':2200},'cumulative-layout-shift':{'numericValue':.052},'total-blocking-time':{'numericValue':140}}},'loadingExperience':{'metrics':{'LARGEST_CONTENTFUL_PAINT_MS':{'category':'FAST'},'INTERACTION_TO_NEXT_PAINT':{'category':'SLOW'}}}}
    def test_lab_and_field_remain_separate(self):
        result=p.parse(self.data());self.assertEqual(result,{'score':87,'lcp_ms':2200,'cls':.052,'tbt_ms':140,'field_lcp':'good','field_cls':'unknown','field_inp':'poor'})
    def test_missing_field_is_unknown_not_zero(self):
        data=self.data();data.pop('loadingExperience');data['lighthouseResult']['audits'].pop('total-blocking-time')
        r=p.parse(data);self.assertIsNone(r['tbt_ms']);self.assertEqual(r['field_lcp'],'unknown')
    def test_invalid_or_unrelated_results_rejected(self):
        for field,value in [('requestedUrl','https://other.test/'),('finalDisplayedUrl','https://other.test/'),('runtimeError',{'code':'bad'})]:
            d=self.data();d['lighthouseResult'][field]=value
            with self.assertRaises(p.PageSpeedError):p.parse(d)
        d=self.data();d['lighthouseResult']['categories']['performance']['score']=float('nan')
        with self.assertRaises(p.PageSpeedError):p.parse(d)
    def test_quota_falls_back_to_local_lab_without_field(self):
        def quota():raise p.PageSpeedError('http_429')
        local=self.data();local.pop('loadingExperience')
        result,source=p.measure(remote=quota,local=lambda:local)
        self.assertEqual(source,'local_lighthouse');self.assertEqual(result['field_lcp'],'unknown')
        def failure():raise p.PageSpeedError('network_or_response')
        with self.assertRaises(p.PageSpeedError):p.measure(remote=failure,local=lambda:self.fail('unexpected fallback'))
    def test_failure_keeps_lighthouses_reason(self):
        import subprocess
        err=subprocess.CalledProcessError(1,['lighthouse'],stderr=b'\nERROR: Chrome not found\n::group::noise\n')
        def boom(*a,**k):raise err
        with self.assertRaises(p.PageSpeedError) as ctx:p.local_lighthouse(run=boom)
        self.assertIn('Chrome not found',str(ctx.exception))
        self.assertNotIn('::group',str(ctx.exception))
    def test_reason_handles_missing_stderr(self):
        self.assertEqual(p.reason(None),'no_stderr')
        self.assertEqual(p.reason(b''),'no_stderr')
        self.assertLessEqual(len(p.reason(b'x'*500)),200)
    def test_guard_before_network(self):
        with patch.dict('os.environ',{'GITHUB_EVENT_NAME':'pull_request'},clear=True),patch.object(p,'request') as req:
            self.assertEqual(p.main(),1);req.assert_not_called()

    def test_lighthouse_lock_avoids_known_minimatch_cache_key_range(self):
        # GHSA-3924-r96c-gp9w applies to stable minimatch 11.0.6 through 11.0.9.
        lock_path = Path(__file__).resolve().parents[1] / 'tools/pagespeed/package-lock.json'
        packages = json.loads(lock_path.read_text(encoding='utf-8'))['packages']
        for path, metadata in packages.items():
            if path == 'node_modules/minimatch' or path.endswith('/node_modules/minimatch'):
                version = metadata['version']
                with self.subTest(path=path, version=version):
                    self.assertFalse(affected_by_minimatch_cache_advisory(version),
                                     'Pinned minimatch falls in GHSA-3924-r96c-gp9w')

    def test_minimatch_advisory_range_boundaries(self):
        for version, affected in [('11.0.5', False), ('11.0.6', True),
                                  ('11.0.9', True), ('11.0.10', False), ('11.1.0', False)]:
            with self.subTest(version=version):
                self.assertEqual(affected_by_minimatch_cache_advisory(version), affected)
        with self.assertRaises(ValueError):
            affected_by_minimatch_cache_advisory('11.0.10-rc.1')

if __name__=='__main__':unittest.main()
