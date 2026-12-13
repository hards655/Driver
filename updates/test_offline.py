import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import offline,engine,server,catalog
from test_engine import INF
ID=r'PCI\VEN_10EC&DEV_8168'
def device(i=0,version='1.2.3.4'):
    return {'Name':'NIC','Instance':str(i),'Code':0,'Version':version,'Provider':'Realtek','Class':'Net','Ids':[ID]}
class OfflineTests(unittest.TestCase):
    def fixture(self,root,ver='2.0.0.0',name='net'):
        p=root/(name+'.inf');p.write_text(INF.replace('Class=Net','Provider=Realtek\nDriverVer=12/01/2025,'+ver+'\nClass=Net'));(root/'driver.cat').touch();return p
    def test_index_and_versions(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=self.fixture(root);idx,count,issues=offline.build([device()],lambda:False,lambda n:None,root)
            self.assertEqual((count,issues),(1,0));self.assertEqual(offline.candidate(device(),idx)[0][0],p)
            self.assertIsNone(offline.candidate(device(version='3.0.0.0'),idx)[0])
    def test_full_scan_local_without_http(self):
        with tempfile.TemporaryDirectory() as td:
            self.fixture(Path(td));devices=[device(i) for i in range(109)];server.STOP.clear();server.change(error='')
            with patch.object(offline,'ROOT',Path(td)),patch.object(catalog,'scan_devices',return_value=devices),patch.object(catalog,'fetch_candidates') as remote,patch.object(engine,'ps',return_value={'rows':[]}):server.scan(True,allow_pages=True)
            remote.assert_not_called();self.assertEqual(server.STATE['scanDone'],109);self.assertEqual(server.STATE['scanMatches'],109);self.assertEqual(server.STATE['finderMode'],'offline');self.assertEqual(server.STATE['scanStatus'],'complete')
    def test_403_does_not_claim_complete(self):
        with tempfile.TemporaryDirectory() as td:
            server.STOP.clear();server.change(error='')
            with patch.object(offline,'ROOT',Path(td)),patch.object(catalog,'scan_devices',return_value=[device(i) for i in range(109)]),patch.object(catalog,'fetch_candidates',return_value=([],'Каталог недоступний; HTTP 403')) as remote,patch.object(engine,'ps',return_value={'rows':[]}):server.scan(True,allow_pages=True)
            self.assertEqual(remote.call_count,1);self.assertEqual(server.STATE['scanDone'],1);self.assertEqual(server.STATE['finderMode'],'blocked');self.assertEqual(server.STATE['scanStatus'],'partial')
    def test_ambiguous(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);self.fixture(root,name='other');idx,_,_=offline.build([device()],lambda:False,lambda n:None,root);self.assertIsNone(offline.candidate(device(),idx)[0])
    def test_invalid_signature_no_install(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p=self.fixture(root)
            with patch.object(offline,'ROOT',root),patch.object(catalog,'scan_devices',return_value=[device()]),patch.object(engine,'ps',return_value={'ok':False}),patch.object(engine.subprocess,'run') as run:
                result=engine.install_dp({'source':'local','instance':'0','path':str(p)},lambda *a:None)
            run.assert_not_called();self.assertEqual(result['outcome'],'skip')
if __name__=='__main__':unittest.main()
