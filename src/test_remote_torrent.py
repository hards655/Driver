import hashlib,json,struct,zlib,unittest,tempfile
from pathlib import Path
import remote_index,torrentpack
from unittest.mock import patch

class RemoteTests(unittest.TestCase):
    def test_ram_lookup(self):
        hwid=r'PCI\VEN_1234&DEV_5678'
        blocks=[];manifest=[];off=0
        for i in range(1024):
            obj={hwid:[['Vendor','2.0','DP_Test_26082','Vendor/10x64','test.inf',3,0,'2026-01-01'],
                       ['Vendor','9.0','DP_Test_26082','Vendor/10x64','test.inf',99,99999,'2026-01-01']]} if i==remote_index.shard_number(hwid) else {}
            b=zlib.compress(json.dumps(obj).encode());blocks.append(b)
            manifest.append([off,len(b),hashlib.sha256(b).hexdigest()]);off+=len(b)
        h=json.dumps({'format':1,'shards':manifest}).encode();data=b'DFI1'+struct.pack('>I',len(h))+h+b''.join(blocks)
        idx=remote_index.Index(data,hashlib.sha256(h).hexdigest())
        self.assertEqual(idx.rows(hwid,26100)[0][1],'2.0')
        self.assertEqual(idx.rows(hwid,100000)[0][1],'9.0')
        with self.assertRaises(ValueError):remote_index.Index(data,'0'*64)

class TorrentTests(unittest.TestCase):
    def fixture(self,path=b'DP_Test_26082.7z'):
        return torrentpack.encode({b'info':{b'name':b'DriverPack',b'piece length':16,b'pieces':b'x'*20,
            b'files':[{b'path':[b'drivers',path],b'length':10},{b'path':[b'other.txt'],b'length':1}]}})
    def test_select_exact_archive(self):
        idx,path,n,raw=torrentpack.select(self.fixture(),'DP_Test_26082.7z')
        self.assertEqual((idx,path,n),(1,('DriverPack','drivers','DP_Test_26082.7z'),10))
        with self.assertRaises(ValueError):torrentpack.select(self.fixture(),'DP_Other_26082.7z')
    def test_reject_unsafe_path(self):
        with self.assertRaises(ValueError):torrentpack.select(self.fixture(b'..'),'DP_Test_26082.7z')
    def test_extract_only_driver_directory(self):
        import py7zr
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);p=base/'test.inf';p.write_text('fixture')
            cat=base/'test.cat';cat.write_text('fixture')
            other=base/'other.exe';other.write_text('not executed')
            archive=base/'pack.7z'
            with py7zr.SevenZipFile(archive,'w') as z:
                z.write(p,'Vendor/10x64/test.inf');z.write(cat,'Vendor/10x64/test.cat');z.write(other,'Other/other.exe')
            dest=base/'out'
            inf=torrentpack.extract(archive,dest,{'directory':'Vendor/10x64','inf':'test.inf'})
            self.assertTrue(inf.is_file());self.assertTrue((inf.parent/'test.cat').is_file())
            self.assertFalse((dest/'Other/other.exe').exists())

if __name__=='__main__':unittest.main()
