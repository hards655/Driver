"""v0.7.22: version comparison, vendor matching, Windows Update and auto-verification."""
import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import catalog,driver_status,engine,mscatalog,server,winmatch
from test_engine import INF

class VendorTests(unittest.TestCase):
    def test_same_vendor_normalization(self):
        same=driver_status.same_vendor
        self.assertTrue(same('Realtek','Realtek Semiconductor Corp.'))
        self.assertTrue(same('Intel','Intel(R) Corporation'))
        self.assertTrue(same('Advanced Micro Devices, Inc.','AMD'))
        self.assertTrue(same('ATI Technologies Inc.','Advanced Micro Devices'))
        self.assertTrue(same('Qualcomm Atheros','Atheros Communications'))
        self.assertFalse(same('Intel','Realtek'))
        self.assertFalse(same('','Realtek'))
    def test_generic_driver(self):
        self.assertTrue(driver_status.generic_driver({'Provider':'Microsoft','Inf':'hdaudio.inf'}))
        self.assertFalse(driver_status.generic_driver({'Provider':'Microsoft','Inf':'oem42.inf'}))
        self.assertFalse(driver_status.generic_driver({'Provider':'Realtek','Inf':'hdaudio.inf'}))

class CompareTests(unittest.TestCase):
    V=(31,0,101,5186)
    def test_same_vendor(self):
        c=winmatch.compare
        self.assertEqual(c(0xFF0000,200,self.V,0xFF0000,100,(31,0,101,4502)),'outdated')
        self.assertEqual(c(0xFF0000,200,self.V,0xFF0000,100,self.V),'current')
        self.assertEqual(c(0xFF0000,200,(30,0,1,1),0xFF0000,100,self.V),'current')
        # Newer number but older date at the same rank: Windows keeps the current one.
        self.assertEqual(c(0xFF0000,50,self.V,0xFF0000,100,(31,0,101,4502)),'unknown')
        # Worse rank: not installable as an upgrade.
        self.assertEqual(c(0xFF2000,200,self.V,0xFF0000,100,(31,0,101,4502)),'unknown')
    def test_generic_microsoft_replaced_by_vendor(self):
        c=winmatch.compare
        # Realtek 6.0.9273.1 vs Microsoft 10.0.22621.1: lower number, better rank.
        self.assertEqual(c(0xFF0000,100,(6,0,9273,1),0xFF2001,200,(10,0,22621,1),False,True),'outdated')
        self.assertEqual(c(0xFF2001,100,(6,0,9273,1),0xFF0000,200,(10,0,22621,1),False,True),'current')
        # Different OEM vendors are never switched automatically.
        self.assertEqual(c(0xFF0000,300,(6,0,9273,1),0xFF2001,200,(10,0,22621,1),False,False),'unknown')
    def test_windows_order(self):
        p=winmatch.windows_prefers
        self.assertTrue(p(1,1,(1,0,0,0),2,9,(9,0,0,0)))
        self.assertTrue(p(1,5,(1,0,0,0),1,4,(9,0,0,0)))
        self.assertTrue(p(1,5,(2,0,0,0),1,5,(1,0,0,0)))
        self.assertIsNone(p(1,5,(2,0,0,0),None,5,(1,0,0,0)))

class InfTests(unittest.TestCase):
    def test_driverver_with_strings_and_spaces(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.inf'
            p.write_text('[Version]\nDriverVer = 05/02/2024, %DrvVer%\n[Strings]\nDrvVer="31.0.101.5186"\n')
            self.assertEqual(engine.inf_version(p),(31,0,101,5186))
            p.write_text('[Version]\nDriverVer=05/02/2024,6.0.9273.1 ; comment\n')
            self.assertEqual(engine.inf_version(p),(6,0,9273,1))
            p.write_text('[Version]\nDriverVer=05/02/2024,10.0\n')
            self.assertEqual(engine.inf_version(p),(10,0,0,0))
    def test_device_filters_allowed_class_filters_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'net.inf';(p.parent/'driver.cat').touch()
            hw=[r'PCI\VEN_10EC&DEV_8168']
            p.write_text(INF+'\n[Dev.AddReg]\nHKR,,UpperFilters,0x00010000,"ksthunk"\n')
            self.assertIsNotNone(engine.inf_match(p,hw))
            p.write_text(INF+'\n[Cls.AddReg]\nHKLM,"SYSTEM\\CurrentControlSet\\Control\\Class\\{x}",UpperFilters,0x00010000,"bad"\n')
            self.assertIsNone(engine.inf_match(p,hw))

class ScanTests(unittest.TestCase):
    def test_broken_device_without_driver_is_missing(self):
        rows=catalog.normalize_devices({'Name':'x','Code':1,'Ids':'PCI\\VEN_1&DEV_2','Version':None})
        self.assertEqual(rows[0]['Code'],28);self.assertEqual(rows[0]['RawCode'],1)
        self.assertEqual(rows[0]['Ids'],['PCI\\VEN_1&DEV_2'])
        rows=catalog.normalize_devices([{'Code':31,'Version':'1.0.0.0','Ids':[]}])
        self.assertEqual(rows[0]['Code'],31)

class WindowsUpdateTests(unittest.TestCase):
    D={'Code':0,'Version':'10.0.22621.1','Provider':'Microsoft','Inf':'hdaudio.inf'}
    def test_vendor_offer_replaces_generic(self):
        u={'provider':'Realtek Semiconductor Corp.'}
        self.assertEqual(server.wu_verdict(self.D,u,(6,0,9273,1)),'outdated')
    def test_same_vendor_downgrade_rejected(self):
        d=dict(self.D,Provider='Realtek',Version='6.0.9600.1',Inf='oem3.inf')
        self.assertEqual(server.wu_verdict(d,{'provider':'Realtek Semiconductor'},(6,0,9273,1)),'current')
        self.assertEqual(server.wu_verdict(d,{'provider':'Realtek'},(6,0,9700,1)),'outdated')
        self.assertEqual(server.wu_verdict(dict(d,Code=28),{'provider':'Realtek'},None),'missing')
    def test_os_products(self):
        ok=mscatalog.os_supported
        self.assertTrue(ok('Windows 10 and later drivers','windows-11-x64'))
        self.assertTrue(ok('Windows 11 Client, version 22H2 and later, Servicing Drivers','windows-11-x64'))
        self.assertTrue(ok('Windows 10 and later drivers','windows-10-x64'))
        self.assertFalse(ok('Windows 7,Windows 8.1','windows-11-x64'))

class AutoVerifyTests(unittest.TestCase):
    def test_found_packages_are_checked_after_scan(self):
        with server.LOCK:
            server.STATE['rows']=[{'key':'a','status':'review','canCheck':True,'name':'GPU','source':'DriverFinder'},
                                  {'key':'b','status':'review','canCheck':False,'name':'X','source':'DriverFinder'}]
            server.STATE['devices']=[{'Instance':'gpu','Code':0}]
            server.PRIVATE.clear();server.PRIVATE.update({'a':{'source':'dp','instance':'gpu','url':'u'},'b':{'source':'catalog-only'}})
        server.STOP.clear()
        with patch.object(server,'verify_batch') as vb:
            server.auto_verify()
        vb.assert_called_once()
        self.assertEqual(vb.call_args[0][0],['a'])

if __name__=='__main__':unittest.main()

class NativeTests(unittest.TestCase):
    def test_vendor_inf_replaces_generic_driver(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'net.inf';(p.parent/'driver.cat').touch()
            p.write_text(INF.replace('[Version]','[Version]\nProvider=Realtek\nDriverVer=01/01/2025,10.70.0.1'))
            d={'Instance':'nic','Code':0,'Class':'Net','Version':'10.0.22621.1','Provider':'Microsoft','Inf':'netrtx64.inf',
               'NativeMatch':True,'Ids':[r'PCI\VEN_10EC&DEV_8168']}
            rows=[(0xFF0000,200,(10,70,0,1),p,'Realtek')]
            with patch.object(winmatch,'query',return_value=(0xFF2001,100,rows)),patch.object(engine,'ps',return_value={'ok':True}):
                r,note=driver_status.choose(d,[p])
                self.assertEqual(r['status'],'outdated',note)
                # Windows ranks the installed driver better: nothing to offer.
                with patch.object(winmatch,'query',return_value=(0xFF0000,300,rows)):
                    self.assertEqual(driver_status.choose(d,[p])[0]['status'],'current')
                # Same vendor, same version: current.
                same=dict(d,Provider='Realtek Semiconductor Corp.',Inf='oem7.inf',Version='10.70.0.1')
                with patch.object(winmatch,'query',return_value=(0xFF0000,200,rows)):
                    self.assertEqual(driver_status.choose(same,[p])[0]['status'],'current')
                # Same vendor, older installed: outdated.
                with patch.object(winmatch,'query',return_value=(0xFF0000,100,rows)):
                    self.assertEqual(driver_status.choose(dict(same,Version='10.60.0.1'),[p])[0]['status'],'outdated')
