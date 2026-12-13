import sqlite3
from contextlib import closing
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
import dp_index
import catalog

class IndexAlpha2Tests(unittest.TestCase):
    def test_observed_repack_paths(self):
        self.assertEqual(dp_index.repack_url('DP_Sounds_Realtek_26073','Realtek/FORCED/10x64/9273_Conexant'),
            'https://dl.driverpack.io/driverpacks/repack/Sounds_Realtek/Realtek/FORCED/10x64/9273_Conexant/Realtek-FORCED-10x64-9273_Conexant-drp.zip')
        url=dp_index.repack_url('DP_Video_Intel-NT_26040','Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171')
        self.assertTrue(catalog.allowed(url,True))
        self.assertTrue(url.endswith('/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip'))

    def test_invalid_paths(self):
        for path in ('../bad','/absolute','a/../b','a/%2f','a/CON:','a//b','a/x.','a/x?'):
            self.assertEqual(dp_index.repack_url('DP_Test_26082',path),'',path)
        self.assertEqual(dp_index.repack_url('DP_Test','a/b'),'')

    def test_readonly_lookup(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'db.sqlite'
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                CREATE TABLE Devices(id INTEGER,deviceId TEXT,manufacturer TEXT);
                CREATE TABLE Usable(deviceId INTEGER,sectionId INTEGER,system TEXT,rank REAL);
                CREATE TABLE Sections(id INTEGER,driverId INTEGER,build INTEGER,sign INTEGER);
                CREATE TABLE Drivers(id INTEGER,version TEXT,date TEXT,type TEXT,pack TEXT,directory TEXT,inf TEXT,allow TEXT,disallow TEXT,installationHooks TEXT,dependencies TEXT);
                INSERT INTO Devices VALUES(1,'PCI\\VEN_1234&DEV_5678','Vendor');
                INSERT INTO Usable VALUES(1,1,'10.0x64',3),(1,2,'10.0x64',99);
                INSERT INTO Sections VALUES(1,1,0,2),(2,2,99999,2);
                INSERT INTO Drivers VALUES(1,'2.0','2026-08-15','default','DP_Test_26082','Vendor/10x64/2','driver.inf','[]','[]',NULL,NULL),
                (2,'9.0','2026-08-15','default','DP_Test_26082','Vendor/10x64/9','driver.inf','[]','[]',NULL,NULL);
                """)
                db.commit()
            before=path.read_bytes()
            device={'Instance':'a','Ids':[r'PCI\VEN_1234&DEV_5678']}
            m=dp_index.lookup([device],'windows-11-x64',path=path,build=26100)['a']
            self.assertEqual(m['version'],'2.0')
            self.assertEqual(m['inf'],'driver.inf')
            self.assertTrue(catalog.allowed(m['zip'],True))
            self.assertEqual(before,path.read_bytes())

    def test_local_zip_cache(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);source=root/'Test/Vendor/10x64/Vendor-10x64-drp.zip'
            source.parent.mkdir(parents=True)
            with zipfile.ZipFile(source,'w') as z:z.writestr('driver.inf','fixture only')
            url=dp_index.repack_url('DP_Test_26082','Vendor/10x64')
            with patch.dict('os.environ',{'DF_DRIVERPACK_ZIPS':str(root)}),patch.object(catalog,'request',side_effect=AssertionError('network not allowed')):
                dest=root/'copy.zip';catalog.download_zip(url,dest)
            self.assertEqual(dest.read_bytes(),source.read_bytes())

if __name__=='__main__':unittest.main()
