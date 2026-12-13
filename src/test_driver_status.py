import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import driver_status,engine,server,catalog
from test_engine import INF

class StatusTests(unittest.TestCase):
    def test_numeric_comparison_and_provider(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'net.inf'
            (p.parent/'driver.cat').touch()
            p.write_text(INF.replace('[Version]','[Version]\nProvider=Realtek\nDriverVer=01/01/2025,10.10.0.1'))
            d={'Instance':'nic','Code':0,'Class':'Net','Version':'10.9.0.9','Provider':'Realtek','Ids':[r'PCI\VEN_10EC&DEV_8168']}
            self.assertEqual(driver_status.choose(d,[p])[0]['status'],'outdated')
            self.assertEqual(driver_status.choose(dict(d,Version='10.10.0.1'),[p])[0]['status'],'current')
            self.assertEqual(driver_status.choose(dict(d,Version='11.0.0.0'),[p])[0]['status'],'current')
            # Generic Microsoft driver: the vendor INF is an upgrade even with a lower number.
            self.assertEqual(driver_status.choose(dict(d,Provider='Microsoft',Inf='netrtl64.inf',Version='10.0.22621.1'),[p])[0]['status'],'outdated')
            # Another vendor's OEM driver: never auto-replaced.
            self.assertEqual(driver_status.choose(dict(d,Provider='Intel',Inf='oem12.inf'),[p])[0]['status'],'unknown')
            # Provider strings that differ only in legal suffixes are the same vendor.
            self.assertEqual(driver_status.choose(dict(d,Provider='Realtek Semiconductor Corp.'),[p])[0]['status'],'outdated')
            self.assertEqual(driver_status.choose(dict(d,Code=28),[p])[0]['status'],'missing')
            self.assertIsNone(driver_status.choose(dict(d,Ids=[r'PCI\VEN_10EC&DEV_8169']),[p])[0])
    def test_unverified_is_not_current(self):
        d={'Instance':'nic','Code':0,'Class':'Net','Version':'1.2.3.4','Provider':'Realtek','Ids':[r'PCI\VEN_10EC&DEV_8168']}
        self.assertEqual(server.initial_status(d),'unknown')
        self.assertIsNone(driver_status.choose(d,[])[0])
    def test_windows_update_version(self):
        self.assertEqual(driver_status.wu_version('Realtek - Net - 10.10.0.1'),'10.10.0.1')
        self.assertEqual(driver_status.wu_version('Realtek - Net - 12/12/2026'),'')
    def test_scan_budget(self):
        with tempfile.TemporaryDirectory() as td:
            probe=driver_status.Probe(td,lambda:False,lambda n:None)
            def download(url,dest,progress):progress(4,driver_status.MAX_ARCHIVE+1)
            with patch.object(catalog,'download_zip',side_effect=download) as mock:
                self.assertIn('завеликий',probe.files('example')[1])
                self.assertEqual(probe.files('example')[0],[])
                self.assertEqual(mock.call_count,1)
