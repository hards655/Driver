import unittest
from unittest.mock import patch
import server,catalog,engine

class GitHubScanTests(unittest.TestCase):
    def device(self,instance='a'):
        return {'Instance':instance,'Name':'Network adapter','Class':'net','Code':28,
                'Ids':[r'PCI\VEN_1234&DEV_5678'],'Version':'','Provider':''}

    def test_desktop_github_scan_no_driverpack_catalog(self):
        d=self.device()
        meta={'hwid':d['Ids'][0],'provider':'Vendor','version':'2.0','pack':'DP_Test_26082.7z',
              'directory':'Vendor/10x64','inf':'test.inf','rank':3,
              'zip':'https://dl.driverpack.io/driverpacks/repack/Test/Vendor/10x64/Vendor-10x64-drp.zip'}
        server.STOP.clear()
        with patch.object(catalog,'scan_devices',return_value=[d]), \
             patch.object(catalog,'default_os',return_value='windows-11-x64'), \
             patch.object(server.dp_index,'lookup',return_value={'a':meta}) as index, \
             patch.object(server.drp_api,'lookup',side_effect=AssertionError('Delorean must not run')) as api, \
             patch.object(catalog,'fetch_candidates',side_effect=AssertionError('catalog must not run')) as web, \
             patch.object(server.offline,'build',side_effect=AssertionError('local scan must not run')) as offline, \
             patch.object(engine,'ps',return_value={'rows':[]}), \
             patch.object(server,'scan_microsoft_catalog') as microsoft:
            server.scan(True,turbo=False,ms=True,remote_index=True,torrent=True)
            index.assert_called_once();api.assert_not_called();web.assert_not_called();offline.assert_not_called()
            microsoft.assert_called_once()
        self.assertEqual(server.STATE['finderMode'],'github')
        self.assertEqual(server.STATE['scanStatus'],'complete')
        self.assertEqual(server.STATE['scanDone'],1)
        self.assertEqual(server.STATE['rows'][0]['transport'],'torrent')
        self.assertTrue(server.STATE['rows'][0]['canCheck'])
        self.assertFalse(server.STATE['rows'][0]['allowed'])

    def test_github_failure_keeps_microsoft_independent(self):
        server.STOP.clear()
        with patch.object(catalog,'scan_devices',return_value=[self.device()]), \
             patch.object(catalog,'default_os',return_value='windows-11-x64'), \
             patch.object(server.dp_index,'lookup',side_effect=RuntimeError('index missing')), \
             patch.object(server.drp_api,'lookup') as api,patch.object(catalog,'fetch_candidates') as web, \
             patch.object(engine,'ps',return_value={'rows':[]}) as wu, \
             patch.object(server,'scan_microsoft_catalog') as microsoft:
            server.scan(True,turbo=False,ms=True,remote_index=True,torrent=True)
            api.assert_not_called();web.assert_not_called();wu.assert_called_once();microsoft.assert_called_once()
        self.assertEqual(server.STATE['scanStatus'],'partial')
        self.assertEqual(server.STATE['scanErrors'],1)
        self.assertIn('index missing',server.STATE['error'])

if __name__=='__main__':unittest.main()
