import sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
import full_index

class FullIndexTests(unittest.TestCase):
    def test_compatible_ids_all_candidates_and_restrictions(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""
            CREATE TABLE Devices(id INTEGER,deviceId TEXT,manufacturer TEXT);
            CREATE TABLE Usable(deviceId INTEGER,sectionId INTEGER,system TEXT,rank REAL);
            CREATE TABLE Sections(id INTEGER,driverId INTEGER,build INTEGER,sign INTEGER);
            CREATE TABLE Drivers(id INTEGER,version TEXT,date TEXT,type TEXT,pack TEXT,directory TEXT,inf TEXT,allow TEXT,disallow TEXT,installationHooks TEXT,dependencies TEXT);
            INSERT INTO Devices VALUES(1,'PCI\VEN_1234&DEV_5678','Vendor'),(2,'PCI\VEN_1234&DEV_5678&SUBSYS_00010001','Vendor');
            INSERT INTO Usable VALUES(1,1,'10.0x64',3),(1,2,'10.0x64',99),(1,3,'10.0x64',100),(2,4,'10.0x64',2),(1,5,'10.0x64',4);
            INSERT INTO Sections VALUES(1,1,0,2),(2,2,0,2),(3,3,99999,2),(4,4,0,2),(5,5,0,0);
            INSERT INTO Drivers VALUES
            (1,'3.0','2026-01-01','default','DP_Test_26082','Vendor/3','test.inf','[]','[]',NULL,NULL),
            (2,'99.0','2026-01-01','default','DP_Test_26082','Vendor/99','test.inf','[]','[]','["hook"]',NULL),
            (3,'100.0','2026-01-01','default','DP_Test_26082','Vendor/100','test.inf','[]','[]',NULL,NULL),
            (4,'1.0','2025-01-01','default','DP_Test_26082','Vendor/1','test.inf','[]','[]',NULL,NULL),
            (5,'98.0','2026-01-01','default','DP_Test_26082','Vendor/98','test.inf','[]','[]',NULL,NULL);
            """)
            device={'Instance':'a','Name':'Network adapter','Class':'net','Code':0,'Version':'2.0','Provider':'Vendor',
              'Ids':[r'PCI\VEN_1234&DEV_5678&SUBSYS_00010001'],'CompatibleIds':[r'PCI\CC_0200',r'PCI\VEN_1234&DEV_5678']}
            self.assertEqual(len(full_index.search_ids(device)),2)
            meta=full_index.lookup_database(db,[device],26100)['a']
            self.assertEqual(meta['version'],'3.0')
            self.assertEqual(meta['candidate_count'],4)
            self.assertEqual(meta['safe_candidate_count'],2)
            self.assertEqual(meta['matched_ids_count'],2)
            self.assertFalse(meta['restricted'])
            db.execute('DELETE FROM Usable WHERE sectionId IN (1,4)')
            meta=full_index.lookup_database(db,[device],26100)['a']
            self.assertTrue(meta['restricted']);self.assertEqual(meta['zip'],'')
    def test_release_path_and_cancellation(self):
        self.assertIn('/releases/download/v3.0.0-alpha.6/',full_index.URL)
        self.assertGreater(full_index.ZIP_SIZE,100*1024**2)
        with self.assertRaises(RuntimeError):full_index.check_stop(lambda:True)
        with patch.object(full_index,'open_database',side_effect=AssertionError('no download')):
            self.assertEqual(full_index.lookup([], 'windows-11-x64',26100),{})

if __name__=='__main__':unittest.main()
