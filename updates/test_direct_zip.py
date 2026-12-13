import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog,server,turbo

ID=r'PCI\VEN_8086&DEV_0412'
FULL=ID+r'&SUBSYS_04121849&REV_06'
OS='windows-10-x64'
URL=catalog.catalog_url(ID,OS)
ZIP=catalog.PUBLIC_ZIPS[(ID,OS)]['url']

class DirectZipTests(unittest.TestCase):
    def test_actual_published_link_from_text_and_anchor(self):
        raw='<h1>'+ID+'&nbsp;</h1><p>Version: 20.19.15.5171</p><p>Operating Systems: Windows 10 x64</p><p>'+ZIP+'</p><a href="https://driverpack.io/installer.exe">Download driver</a>'
        self.assertEqual(catalog.parse_page(raw,ID)[0],[ZIP])
        raw='<h1>'+ID+'</h1><a href="'+ZIP.replace('https:','')+'">Download ZIP</a>'
        self.assertEqual(catalog.parse_page(raw,ID)[0],[ZIP])
        self.assertEqual(catalog.parse_page(raw,ID.replace('0412','0416'))[0],[])
    def test_seed_is_local_and_os_specific(self):
        events=[]
        with patch.object(catalog,'request',side_effect=AssertionError('network is unnecessary')):
            rows,note=catalog.fetch_candidates([FULL],OS,catalog.public_index(OS),on_metadata=lambda *x:events.append(x))
        self.assertEqual(rows,[(ID,URL,ZIP)])
        self.assertEqual(note,'')
        self.assertIn('Збережене',events[0][1]['origin'])
        self.assertFalse(catalog.public_index('windows-10-x86'))
    def test_scan_never_opens_catalog_on_403(self):
        d={'Name':'NIC','Instance':'nic','Code':28,'Class':'Net','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(server,'BROWSER_ENABLED',True),patch.object(catalog,'scan_devices',return_value=[d]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(catalog,'request',side_effect=HTTPError(URL,403,'Forbidden',{},None)),patch.object(server,'browser_page') as popup,patch.object(server.engine,'ps',return_value={'rows':[]}):
            server.scan(True,False,allow_pages=True)
            popup.assert_not_called()
        self.assertEqual(server.STATE['scanStatus'],'partial')
        self.assertEqual(server.STATE['wuCount'],0)
    def test_seed_visible_in_turbo_before_forbidden(self):
        gpu={'Name':'Intel HD Graphics 4600','Instance':'gpu','Code':0,'Class':'Display','Version':'20.19.15.4352','Provider':'Intel Corporation','Ids':[FULL,ID]}
        nic={'Name':'NIC','Instance':'nic','Code':28,'Class':'Net','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(server,'BROWSER_ENABLED',True),patch.object(catalog,'scan_devices',return_value=[nic,gpu]),patch.object(catalog,'default_os',return_value=OS),patch.object(server.offline,'build',return_value=({},0,0)),patch.object(catalog,'request',side_effect=HTTPError(URL,403,'Forbidden',{},None)),patch.object(server,'browser_page') as popup,patch.object(server.engine,'ps',return_value={'rows':[]}),patch.object(server,'auto_verify'):
            server.scan(True,True,allow_pages=True)
            popup.assert_not_called()
        row=next(r for r in server.STATE['rows'] if r['name']==gpu['Name'])
        self.assertEqual(row['directZip'],ZIP)
        self.assertTrue(row['canCheck'])
        self.assertFalse(row['allowed'])
        self.assertEqual(server.STATE['scanStatus'],'partial')
