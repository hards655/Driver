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

class ZipTorrentTests(unittest.TestCase):
    URL='https://dl.driverpack.io/driverpacks/repack/Test/Vendor/10x64/Vendor-10x64-drp.zip'
    META={'zip':URL,'inf':'test.inf','pack':'DP_Test_26082.7z','directory':'Vendor/10x64'}

    def single(self,name=b'Vendor-10x64-drp.zip'):
        return torrentpack.encode({b'info':{b'name':name,b'length':10,b'piece length':16,b'pieces':b'x'*20}})

    def test_zip_url_and_exact_selection(self):
        self.assertEqual(torrentpack.zip_torrent_url(self.URL),(self.URL+'.torrent','Vendor-10x64-drp.zip'))
        with patch.object(torrentpack,'get',return_value=self.single()) as get:
            idx,path,n,_=torrentpack.zip_metadata(self.URL,lambda:False)
            self.assertEqual((idx,path,n),(1,('Vendor-10x64-drp.zip',),10))
            self.assertEqual(get.call_args.args[0],self.URL+'.torrent')
        with self.assertRaises(ValueError):torrentpack.select(self.single(b'other.zip'),'Vendor-10x64-drp.zip',zip_only=True)
        for url in (self.URL+'?x=1',self.URL.replace('/Vendor/','/%2e%2e/'),self.URL.replace('dl.driverpack.io','example.com')):
            with self.assertRaises(ValueError):torrentpack.zip_torrent_url(url)

    def test_zip_torrent_first(self):
        with patch.object(torrentpack,'zip_metadata',return_value='selection'), \
             patch.object(torrentpack,'download_selection',return_value=Path('driver.zip')) as bt, \
             patch.object(torrentpack,'direct_zip') as https, \
             patch.object(torrentpack,'download') as pack, \
             patch.object(torrentpack,'extract_zip',return_value=Path('test.inf')):
            temp,_,_=torrentpack.prepare(self.META,lambda:False,lambda n:None,lambda m:None)
            temp.cleanup()
            bt.assert_called_once();https.assert_not_called();pack.assert_not_called()

    def test_https_then_pack_fallback(self):
        with patch.object(torrentpack,'zip_metadata',side_effect=RuntimeError('no peers')), \
             patch.object(torrentpack,'direct_zip',return_value=Path('driver.zip')) as https, \
             patch.object(torrentpack,'download') as pack, \
             patch.object(torrentpack,'extract_zip',return_value=Path('test.inf')):
            temp,_,_=torrentpack.prepare(self.META,lambda:False,lambda n:None,lambda m:None)
            temp.cleanup();https.assert_called_once();pack.assert_not_called()
        with patch.object(torrentpack,'zip_metadata',side_effect=RuntimeError('no peers')), \
             patch.object(torrentpack,'direct_zip',side_effect=RuntimeError('not found')), \
             patch.object(torrentpack,'download',return_value=Path('pack.7z')) as pack, \
             patch.object(torrentpack,'extract',return_value=Path('test.inf')):
            temp,_,_=torrentpack.prepare(self.META,lambda:False,lambda n:None,lambda m:None)
            temp.cleanup();pack.assert_called_once()

    def test_blocked_or_invalid_no_fallback(self):
        from urllib.error import HTTPError
        for exc in (HTTPError(self.URL,429,'restricted',{},None),torrentpack.BudgetExceeded('budget')):
            with patch.object(torrentpack,'zip_metadata',side_effect=exc), \
                 patch.object(torrentpack,'direct_zip') as https,patch.object(torrentpack,'download') as pack:
                with self.assertRaises(type(exc)):torrentpack.prepare(self.META,lambda:False,lambda n:None,lambda m:None)
                https.assert_not_called();pack.assert_not_called()
        with patch.object(torrentpack,'zip_metadata',return_value='selection'), \
             patch.object(torrentpack,'download_selection',return_value=Path('driver.zip')), \
             patch.object(torrentpack,'extract_zip',side_effect=ValueError('bad INF')), \
             patch.object(torrentpack,'direct_zip') as https,patch.object(torrentpack,'download') as pack:
            with self.assertRaises(ValueError):torrentpack.prepare(self.META,lambda:False,lambda n:None,lambda m:None)
            https.assert_not_called();pack.assert_not_called()

    def test_zip_extract_exact_inf(self):
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);archive=root/'driver.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('Vendor/test.inf','fixture');z.writestr('Vendor/test.cat','fixture')
            inf=torrentpack.extract_zip(archive,root/'unpacked',self.META)
            self.assertEqual(inf.name,'test.inf')
            self.assertTrue((inf.parent/'test.cat').is_file())

if __name__=='__main__':unittest.main()
