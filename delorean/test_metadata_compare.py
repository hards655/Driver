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
