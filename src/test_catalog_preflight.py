import unittest
from unittest.mock import patch
import mscatalog,driver_status
from pathlib import Path
import tempfile
ID=r'PCI\VEN_8086&DEV_0412'
SUB=ID+r'&SUBSYS_04121849'
OTHER=ID+r'&SUBSYS_2B36103C'
GUID='8fdc8256-e39c-4706-aa14-ca85037e378d'
GUID2='106e7335-92d2-4b1e-9115-99069ca4c9cc'
RAW='<p>Architecture: AMD64</p><p>Supported products: Windows 10 and later drivers</p><p>Supported languages: all</p><p>Driver Provider: Intel Corporation</p><p>Version: 20.19.15.4835</p><h3>Supported Hardware IDs</h3><p>'+ID.replace('&','&amp;')+'</p><h3>Supported Update IDs</h3>'+GUID
class PreflightTests(unittest.TestCase):
    def test_metadata_and_exact_match(self):
        d={'Ids':[SUB,ID]}
        meta=mscatalog.parse_details(RAW)
        self.assertEqual(meta['version'],'20.19.15.4835')
        self.assertEqual(mscatalog.preflight(d,meta,'windows-10-x64'),'')
        self.assertIn('архітектура',mscatalog.preflight(d,dict(meta,architecture='X86'),'windows-10-x64'))
        self.assertIn('немає точного',mscatalog.preflight(d,dict(meta,ids=[OTHER]),'windows-10-x64'))
        # Windows 10 "and later" drivers are valid on Windows 11.
        self.assertEqual(mscatalog.preflight(d,meta,'windows-11-x64'),'')
        self.assertIn('ОС',mscatalog.preflight(d,dict(meta,products='Windows 7'),'windows-11-x64'))
        self.assertIn('ОС',mscatalog.preflight(d,dict(meta,products='Windows 10, version 1809, Servicing Drivers'),'windows-11-x64'))
    def test_skip_wrong_oem_then_match(self):
        meta=mscatalog.parse_details(RAW)
        with tempfile.TemporaryDirectory() as td:
            probe=driver_status.Probe(td,lambda:False,lambda x:None)
            with patch.object(mscatalog,'details',side_effect=[dict(meta,ids=[OTHER]),meta]),patch('time.sleep'):
                rows=list(mscatalog.matching_details({'Ids':[SUB,ID]},[{'id':GUID2},{'id':GUID}],'windows-10-x64',probe,lambda x:None))
            self.assertEqual([r[0]['id'] for r in rows],[GUID])
    def test_missing_details_are_not_compatible(self):
        with self.assertRaises(ValueError):mscatalog.parse_details('<p>Intel driver</p>')
