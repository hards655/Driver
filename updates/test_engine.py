import unittest,tempfile,zipfile,stat
from pathlib import Path
from unittest.mock import patch
import engine,catalog,server

INF=r'''[Version]
Class=Net
ClassGuid={4d36e972-e325-11ce-bfc1-08002be10318}
CatalogFile=driver.cat
[Manufacturer]
%M%=Model,NTamd64.10.0
[Model.NTamd64.10.0]
%NIC%=Install,PCI\VEN_10EC&DEV_8168
'''
class Tests(unittest.TestCase):
    def test_exact(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'net.inf';p.write_text(INF);(p.parent/'driver.cat').touch()
            self.assertEqual(engine.inf_match(p,[r'PCI\VEN_10EC&DEV_8168'])[0],0)
            self.assertIsNone(engine.inf_match(p,[r'PCI\VEN_10EC&DEV_816']))
            p.write_text(INF+'\n[Service]\nStartType=0\n');self.assertIsNone(engine.inf_match(p,[r'PCI\VEN_10EC&DEV_8168']))
    def test_zip_safe(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);z=p/'x.zip'
            with zipfile.ZipFile(z,'w') as f:f.writestr('net/driver.inf',INF)
            engine.safe_extract(z,p/'ok');self.assertTrue((p/'ok/net/driver.inf').exists())
    def test_zip_traversal(self):
        for bad in ('../evil','C:/evil','x/../evil','CON.txt','a/thing:stream','a/thing.'):
            with self.subTest(bad=bad),tempfile.TemporaryDirectory() as td:
                p=Path(td);z=p/'x.zip'
                with zipfile.ZipFile(z,'w') as f:f.writestr(bad,'x')
                with self.assertRaises(ValueError):engine.safe_extract(z,p/'out')
    def test_wu_filter(self):
        self.assertTrue(engine.wu_allowed({'class':'Net','name':'Intel Ethernet','interactive':False}))
        self.assertFalse(engine.wu_allowed({'class':'System','name':'RAID Controller'}))
        self.assertFalse(engine.wu_allowed({'class':'Net','name':'Intel firmware'}))
    def test_catalog(self):
        hwid=r'PCI\VEN_10EC&DEV_8168';url='https://dl.driverpack.io/driverpacks/repack/LAN/10x64/realtek.zip'
        links,_=catalog.parse_page('<p>'+hwid+'</p><a href="'+url+'">Download</a>',hwid);self.assertEqual(links,[url])
        self.assertFalse(catalog.allowed('https://evil.test/driverpacks/repack/a.zip',True))
    def test_lookup_aliases(self):
        self.assertEqual(catalog.lookup_ids([r'ACPI\VEN_INT&DEV_3408',r'ACPI\INT3408']),[r'ACPI\INT3408',r'ACPI\VEN_INT&DEV_3408'])
        self.assertEqual(catalog.lookup_ids([r'PCI\VEN_10EC&DEV_8168']),[r'PCI\VEN_10EC&DEV_8168'])
        d={'Ids':[r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025'],'CompatibleIds':[r'PCI\CC_0200',r'PCI\VEN_10EC&DEV_8168']}
        self.assertEqual(server.device_lookup_ids(d),[r'PCI\VEN_10EC&DEV_8168',r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025'])
    def test_catalog_known_acpi_page(self):
        # Representative markup from public ACPI INT3408 catalog listing.
        hwid=r'ACPI\INT3408'
        link='https://dl.driverpack.io/driverpacks/repack/Chipset/Intel/FORCED/DPTF/10x64/DPTF_8.7.10200.12510/Intel-FORCED-DPTF-10x64-DPTF_8.7.10200.12510-drp.zip'
        raw='<h1>'+hwid+'</h1><p>Operating Systems: Windows 10 x64</p><a href="'+link+'">ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([r'ACPI\VEN_INT&DEV_3408'],'windows-10-x64',page_reader=lambda url:raw)
        self.assertEqual(rows,[(hwid,catalog.catalog_url(hwid,'windows-10-x64'),link)])
        self.assertEqual(note,'')
    def test_timer_skip_but_missing_device_is_searched(self):
        timer={'Name':'System timer','Class':'System','Code':0,'Ids':[r'ACPI\VEN_PNP&DEV_0100'],'Provider':'Microsoft','Inf':'machine.inf'}
        self.assertTrue(server.inbox_device(timer))
        self.assertFalse(server.inbox_device(dict(timer,Code=28)))
        nic={'Name':'NIC','Class':'Net','Code':28,'Ids':[r'PCI\VEN_10EC&DEV_8168']}
        server.STOP.clear();server.change(error='')
        with patch.object(catalog,'scan_devices',return_value=[timer,nic]),patch.object(catalog,'fetch_candidates',return_value=([],'ZIP не знайдено')) as fetch,patch.object(engine,'ps',return_value={'rows':[]}):
            server.scan(True,allow_pages=True)
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(fetch.call_args.args[0],nic['Ids'])
        self.assertEqual(server.STATE['scanDone'],2)
    def test_queue_mock(self):
        with patch.object(engine,'is_admin',return_value=True),patch.object(engine,'ps',return_value={'ok':True,'outcome':'done','message':'OK'}) as command:
            server.PRIVATE.clear();server.STOP.clear();server.change(rows=[{'key':'a','name':'NIC','status':'ready','allowed':True}]);server.PRIVATE['a']={'source':'wu','id':'x','revision':1};server.install(['a'],False)
            self.assertEqual([c.args[0] for c in command.call_args_list], ['apply']);self.assertEqual(server.STATE['rows'][0]['status'],'done');self.assertEqual(server.STATE['percent'],100)
    def test_restore_block(self):
        with patch.object(engine,'is_admin',return_value=True),patch.object(engine,'ps',side_effect=RuntimeError('disabled')) as p:
            with self.assertRaises(RuntimeError):server.install(['a'],True)
            self.assertEqual(p.call_count,1)
    def test_full_scan_109(self):
        devices=[{'Name':f'NIC {i}','Instance':str(i),'Code':0,'Version':'1.2.3.4','Class':'Net','Ids':[r'PCI\VEN_10EC&DEV_8168']} for i in range(109)]
        progress=[]; original=server.change
        def capture(**kwargs):
            original(**kwargs)
            if 'scanDone' in kwargs:progress.append(kwargs['scanDone'])
        server.STOP.clear();server.change(error='')
        with patch.object(catalog,'scan_devices',return_value=devices),patch.object(catalog,'fetch_candidates',return_value=([], 'ZIP не знайдено')) as fetch,patch.object(engine,'ps',return_value={'rows':[]}),patch.object(server,'change',side_effect=capture):
            server.scan(True,allow_pages=True)
        self.assertEqual(fetch.call_count,109);self.assertIn(47,progress)
        self.assertEqual(server.STATE['scanDone'],109);self.assertEqual(server.STATE['scanStatus'],'complete');self.assertEqual(server.STATE['wuCount'],0)
    def test_partial_scan(self):
        devices=[{'Name':str(i),'Instance':str(i),'Code':0,'Ids':[r'PCI\VEN_10EC&DEV_8168']} for i in range(109)]
        server.STOP.clear();server.change(error='')
        with patch.object(catalog,'scan_devices',return_value=devices),patch.object(catalog,'fetch_candidates',return_value=([], 'Каталог недоступний; HTTP 429')),patch.object(engine,'ps',return_value={'rows':[]}):server.scan(True,allow_pages=True)
        self.assertEqual(server.STATE['scanDone'],1);self.assertEqual(server.STATE['scanStatus'],'partial');self.assertEqual(server.STATE['wuCount'],0);self.assertLess(server.STATE['percent'],100)
    def test_versions(self):
        self.assertGreater(engine.version_tuple('10.10.0.1'),engine.version_tuple('10.9.0.9'))
        self.assertIsNone(engine.version_tuple('unknown'))
        self.assertTrue(engine.dp_update_allowed({'Code':0,'Class':'Net','Version':'1.2.3.4'}))
        self.assertFalse(engine.dp_update_allowed({'Code':0,'Class':'System','Version':'1.2.3.4'}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'driver.inf';p.write_text('[Version]\nDriverVer=12/01/2025,10.20.3.4\n');self.assertEqual(engine.inf_version(p),(10,20,3,4))
if __name__=='__main__':unittest.main()
