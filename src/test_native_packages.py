import unittest, tempfile,os,subprocess
from pathlib import Path
import winmatch,cabpackage

class NativePackageTests(unittest.TestCase):
    def test_comparison(self):
        self.assertEqual(winmatch.compare(10,200,(2,0,0,0),10,100,(1,0,0,0)),'outdated')
        self.assertEqual(winmatch.compare(11,200,(2,0,0,0),10,100,(1,0,0,0)),'unknown')
        self.assertEqual(winmatch.compare(10,50,(2,0,0,0),10,100,(1,0,0,0)),'unknown')
        self.assertEqual(winmatch.compare(10,200,(1,0,0,0),10,100,(2,0,0,0)),'current')
        self.assertEqual(winmatch.compare(10,200,(2,0,0,0),None,100,(1,0,0,0)),'unknown')
    def test_links_and_paths(self):
        u='https://catalog.s.download.windowsupdate.com/d/msdownload/update/driver/a.cab'
        self.assertEqual(cabpackage.links("downloadInformation[0].files[0].url = '"+u+"';"),[u])
        self.assertFalse(cabpackage.allowed(u.replace('windowsupdate.com','windowsupdate.com.evil')))
        self.assertEqual(cabpackage.member_path(r'folder\a.inf'),['folder','a.inf'])
        for s in ('../a.inf','C:/a.inf','CON.txt','a:stream','/x.inf'):
            with self.assertRaises(ValueError):cabpackage.member_path(s)
    @unittest.skipUnless(os.name=='nt','Windows CAB integration')
    def test_windows_cab_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);f=p/'sample.inf';f.write_text('[Version]')
            exe=Path(os.environ['SystemRoot'])/'System32/makecab.exe'
            cab=p/'sample.cab'
            subprocess.run([str(exe),str(f),str(cab)],check=True,capture_output=True)
            cabpackage.extract(cab,p/'extracted')
            self.assertEqual((p/'extracted/sample.inf').read_text(),'[Version]')
