import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import online_catalog,mscatalog,catalog,server

ID=r'PCI\VEN_1969&DEV_10A1'
SUB=ID+r'&SUBSYS_10A11849'
D={'Name':'Qualcomm Atheros AR8171/8175','Instance':'nic','Code':0,'Class':'Net',
   'Ids':[SUB,ID],'Version':'2.1.0.21','Provider':'Qualcomm Atheros','Inf':'oem9.inf'}
OS='windows-10-x64'
GUID='001146ec-b9f3-46e8-ae36-28cf3a0392d8'
ROW={'id':GUID,'title':'Qualcomm Atheros - Net - 2.1.0.27','products':'Windows 10 and later drivers',
     'driverVersion':'2.1.0.27','date':'9/18/2017'}
META={'architecture':'AMD64','products':'Windows 10 and later drivers','ids':[ID],
      'version':'2.1.0.27','provider':'Qualcomm Atheros'}

class MicrosoftDiscoveryTests(unittest.TestCase):
    def test_exact_metadata_newer_and_cache(self):
        source=online_catalog.MicrosoftLookup(lambda:False,lambda x:None,interval=0)
        with patch.object(mscatalog,'search',return_value=[ROW]) as search,patch.object(mscatalog,'details',return_value=META) as details:
            result=source.lookup(D,OS)
            self.assertEqual(result['candidate'][2],'newer')
            self.assertEqual(result['candidate'][1]['version'],'2.1.0.27')
            source.lookup(D,OS)
            self.assertEqual(search.call_count,1)
            self.assertEqual(details.call_count,1)
    def test_wrong_arch_and_id_never_offered(self):
        for meta in (dict(META,architecture='X86'),dict(META,ids=[ID+r'&SUBSYS_DEADBEEF'])):
            source=online_catalog.MicrosoftLookup(lambda:False,lambda x:None,interval=0)
            with patch.object(mscatalog,'search',return_value=[ROW]),patch.object(mscatalog,'details',return_value=meta):
                self.assertIsNone(source.lookup(D,OS)['candidate'])
    def test_403_no_more_requests(self):
        source=online_catalog.MicrosoftLookup(lambda:False,lambda x:None,interval=0)
        with patch.object(mscatalog,'search',side_effect=HTTPError('u',403,'denied',{},None)) as search:
            source.lookup(D,OS);source.lookup(D,OS)
            self.assertTrue(source.blocked)
            self.assertEqual(search.call_count,1)
    def test_microsoft_only_scan_previews_version_without_download(self):
        server.STOP.clear()
        server.change(error='')
        d=dict(D)
        with patch.object(catalog,'scan_devices',return_value=[d]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.engine,'ps',return_value={'rows':[]}),patch.object(mscatalog,'search',return_value=[ROW]),patch.object(mscatalog,'details',return_value=META),patch.object(server.drp_api,'lookup',side_effect=AssertionError('disabled')),patch.object(server.driver_status.Probe,'files',side_effect=AssertionError('no download')),patch.object(server.cabpackage,'download',side_effect=AssertionError('no CAB')):
            server.scan(False,False,True)
        self.assertEqual(d['AvailableVersion'],'2.1.0.27')
        self.assertEqual(d['DriverStatus'],'offered')
        self.assertEqual(server.STATE['msMatches'],1)
        self.assertFalse(server.STATE['rows'][0]['allowed'])
        self.assertTrue(server.STATE['rows'][0]['canCheck'])
    def test_equal_version_has_no_download_candidate(self):
        source=online_catalog.MicrosoftLookup(lambda:False,lambda x:None,interval=0)
        with patch.object(mscatalog,'search',return_value=[ROW]),patch.object(mscatalog,'details',return_value=META):
            self.assertEqual(source.lookup(dict(D,Version='2.1.0.27'),OS)['candidate'][2],'not_newer')
