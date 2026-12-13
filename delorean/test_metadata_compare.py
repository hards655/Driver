import unittest
from unittest.mock import patch
import catalog,server,metadata_compare

ID=r'PCI\VEN_10EC&DEV_8168'
OS='windows-10-x64'
URL='https://dl.driverpack.io/driverpacks/repack/LAN/10x64/realtek.zip'
D={'Name':'NIC','Instance':'nic','Code':0,'Class':'Net','Ids':[ID],'Version':'10.9.0.1','Provider':'Realtek','Inf':'oem3.inf'}
META={'version':'10.10.0.1','provider':'Realtek Semiconductor Corp.','zip':URL}

class MetadataTests(unittest.TestCase):
    def test_numeric_comparison_and_missing(self):
        self.assertEqual(metadata_compare.verdict(D,META)[0],'newer')
        self.assertEqual(metadata_compare.verdict(dict(D,Version='10.10.0.1'),META)[0],'not_newer')
        self.assertEqual(metadata_compare.verdict(dict(D,Version='11.0'),META)[0],'not_newer')
        self.assertEqual(metadata_compare.verdict(dict(D,Code=28,Version=None),META)[0],'missing')
        self.assertEqual(metadata_compare.verdict(D,dict(META,version='unknown'))[0],'unknown')
        self.assertEqual(metadata_compare.verdict(D,dict(META,provider='Intel'))[0],'unknown')
        self.assertEqual(metadata_compare.verdict(dict(D,Provider='Microsoft',Inf='netrtx64.inf'),META)[0],'vendor')
    def scan(self,device,meta):
        server.STOP.clear()
        server.change(error='')
        def fetch(ids,target,cache,**kw):
            kw['on_metadata'](ID,meta)
            return [(ID,catalog.catalog_url(ID,OS),URL)],''
        with patch.object(catalog,'scan_devices',return_value=[dict(device)]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(server.drp_api,'lookup',return_value={}),patch.object(catalog,'fetch_candidates',side_effect=fetch),patch.object(server.engine,'ps',return_value={'rows':[]}),patch.object(server.driver_status.Probe,'files',side_effect=AssertionError('scan must not download')),patch.object(server,'auto_verify',side_effect=AssertionError('scan must not auto verify')),patch.object(catalog,'download_zip',side_effect=AssertionError('scan must not download')):
            server.scan(True)
        return server.STATE['rows'][0],server.STATE['devices'][0]
    def test_scan_offers_newer_without_download(self):
        row,device=self.scan(D,META)
        self.assertEqual(device['AvailableVersion'],'10.10.0.1')
        self.assertEqual(device['DriverStatus'],'offered')
        self.assertEqual(row['metadataVerdict'],'newer')
        self.assertTrue(row['canCheck'])
        self.assertFalse(row['allowed'])
    def test_scan_skips_equal_or_older_without_download(self):
        row,device=self.scan(dict(D,Version='11.0'),META)
        self.assertEqual(device['DriverStatus'],'catalog_current')
        self.assertEqual(row['status'],'current')
        self.assertFalse(row['canCheck'])
        self.assertFalse(row['allowed'])


class RestrictedSourceTests(unittest.TestCase):
    def test_real_seed_versions_and_no_new_remote_requests_after_403(self):
        from urllib.error import HTTPError
        gpu_id=r'PCI\VEN_8086&DEV_0412'
        audio_id=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
        gpu=dict(D,Name='Intel HD Graphics 4600',Instance='gpu',Class='Display',Ids=[gpu_id],Version='20.19.15.4352',Provider='Intel Corporation')
        audio=dict(D,Name='High Definition Audio Device',Instance='audio',Class='Media',Ids=[audio_id],Version='10.0.19041.1',Provider='Microsoft',Inf='hdaudio.inf')
        devices=[gpu,audio]+[dict(D,Instance='nic'+str(i)) for i in range(107)]
        server.STOP.clear()
        server.change(error='')
        with patch.object(catalog,'scan_devices',return_value=devices),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(server.drp_api,'lookup',side_effect=HTTPError('api',403,'Forbidden',{},None)),patch.object(catalog,'request',side_effect=AssertionError('must not request blocked DriverPack')),patch.object(server.engine,'ps',return_value={'rows':[]}),patch.object(server.driver_status.Probe,'files',side_effect=AssertionError('no download')),patch.object(server,'scan_microsoft_catalog') as ms:
            server.scan(True,True,True)
            ms.assert_called_once()
        self.assertEqual(server.STATE['scanStatus'],'partial')
        self.assertEqual(server.STATE['scanSkipped'],107)
        self.assertEqual(server.STATE['scanDone'],2)
        self.assertEqual(server.STATE['scanMatches'],2)
        self.assertEqual(gpu['AvailableVersion'],'20.19.15.5171')
        self.assertEqual(audio['AvailableVersion'],'6.0.9273.1')
        self.assertEqual(gpu['DriverStatus'],'offered')
        self.assertEqual(audio['DriverStatus'],'offered')
        self.assertTrue(all(not r['allowed'] and r['canCheck'] for r in server.STATE['rows']))
    def test_seed_metadata_is_bound_to_exact_zip(self):
        cache=catalog.public_index(OS)
        for (hwid,target),entry in catalog.PUBLIC_ZIPS.items():
            if target!=OS:continue
            page=catalog.catalog_url(hwid,target)
            self.assertEqual(cache[('meta',page)]['zip'],entry['url'])
            self.assertEqual(cache[page],[entry['url']])
