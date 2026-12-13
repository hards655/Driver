import threading,time,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import browserflow,catalog,server,desktop

ID=r'PCI\VEN_10EC&DEV_8168'
URL=catalog.catalog_url(ID,'windows-11-x64')
RAW='<html><title>Driver catalog</title><p>'+ID+'</p></html>'
class VerifyTests(unittest.TestCase):
    def test_localized_catalog_identity(self):
        hwid=r'PCI\VEN_8086&DEV_0412'
        expected=catalog.catalog_url(hwid,'windows-10-x64')
        actual=expected.replace('/en/','/uk/').replace('%5C','%5c').replace('%26','&')+'&utm_source=test'
        raw='<h1>'+hwid+'</h1><p>Windows 10 x64</p>'
        self.assertTrue(browserflow.same_page(expected,actual))
        self.assertEqual(browserflow.page_status(raw,expected,actual),'catalog')
        self.assertFalse(browserflow.same_page(expected,actual.split('?')[0]))
        self.assertIn('ОС не збігається',browserflow.mismatch_reason(expected,actual.split('?')[0]))
        self.assertFalse(browserflow.same_page(expected,actual.replace('10-x64','10-x86')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('0412','0416')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('driverpack.io','driverpack.io.example.com')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('https://','https://user@')))
        self.assertFalse(browserflow.same_page(expected,actual+'&os=windows-10-x86'))
    def test_real_page_and_challenge(self):
        self.assertEqual(browserflow.page_status(RAW,URL,URL),'catalog')
        self.assertEqual(browserflow.page_status('<title>Just a moment...</title>',URL,URL),'challenge')
        self.assertEqual(browserflow.page_status('<title>403 Forbidden</title>',URL,URL),'denied')
        self.assertEqual(browserflow.page_status(RAW,URL,'https://example.com/'),'wrong')
        self.assertEqual(browserflow.page_status(RAW,URL,URL.replace('11-x64','10-x64')),'wrong')
    def test_normal_no_result_page_is_not_captcha(self):
        hwid=r'ACPI\VEN_PNP&DEV_0100'
        url=catalog.catalog_url(hwid,'windows-10-x64')
        raw='<h1>Drivers for ACPI\\VEN_PNP&amp;DEV_0100 for Windows 10 x64 not found</h1><p>The drivers were not found in the catalog.</p>'
        self.assertEqual(browserflow.page_detail(raw,url,url),'not_found')
        self.assertEqual(browserflow.page_detail('<title>Just a moment...</title>',url,url),'challenge')
        self.assertEqual(browserflow.page_detail(raw,url,'https://example.com/'),'wrong')
        self.assertEqual(browserflow.page_detail(RAW,URL,URL),'catalog')
    def test_403_switches_to_same_browser_reader(self):
        reader=server.browser_reader();server.STOP.clear()
        second=catalog.catalog_url(r'PCI\VEN_8086&DEV_1234','windows-11-x64')
        with patch.object(catalog,'request',side_effect=HTTPError(URL,403,'Forbidden',{},None)) as net,patch.object(server,'browser_page',return_value=RAW) as browse:
            self.assertEqual(reader(URL),RAW);self.assertEqual(reader(second),RAW)
            self.assertEqual(net.call_count,1)
            self.assertEqual(browse.call_args_list[0].args,(URL,True))
            self.assertEqual(browse.call_args_list[1].args,(second,False))
    def test_pause_approval_and_continue(self):
        with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
            ready=Path(td)/'ready.json'; server.STOP.clear();server.change(busy=True)
            backend=threading.Thread(target=desktop.backend,args=(ready,),daemon=True);backend.start();local=desktop.read_ready(ready)
            result=[];worker=threading.Thread(target=lambda:result.append(server.browser_page(URL,True)),daemon=True);worker.start()
            try:
                for _ in range(100):
                    task=desktop.api(local,'state')['browserTask']
                    if task:break
                    time.sleep(.02)
                self.assertTrue(task['verify']);self.assertTrue(worker.is_alive())
                self.assertFalse(task['openRequested'])
                self.assertEqual(task['view'],'permission')
                with self.assertRaises(HTTPError):desktop.api(local,'browser-approve',{'id':task['id']})
                desktop.api(local,'browser-open',{'id':task['id']})
                self.assertTrue(desktop.api(local,'state')['browserTask']['openRequested'])
                payload={'id':task['id'],'status':'catalog','url':URL,'html':RAW}
                desktop.api(local,'browser-view',{'id':task['id'],'view':'catalog'})
                self.assertEqual(desktop.api(local,'state')['browserTask']['view'],'catalog')
                with self.assertRaises(HTTPError):desktop.api(local,'browser-result',payload)
                desktop.api(local,'browser-approve',{'id':task['id']})
                with self.assertRaises(HTTPError):desktop.api(local,'browser-result',dict(payload,html='<title>Just a moment</title>'))
                localized=dict(payload,url=URL.replace('/en/','/uk/'))
                desktop.api(local,'browser-result',localized);worker.join(3)
                self.assertEqual(result,[RAW]);self.assertIsNone(desktop.api(local,'state')['browserTask'])
            finally:
                server.STOP.set();worker.join(3);server.change(busy=False);desktop.api(local,'shutdown');backend.join(3);server.STOP.clear()
    def test_rate_limit_not_retried(self):
        reader=server.browser_reader();server.STOP.clear()
        with patch.object(catalog,'request',side_effect=HTTPError(URL,429,'Rate limited',{},None)),patch.object(server,'browser_page') as browser:
            with self.assertRaises(HTTPError):reader(URL)
            browser.assert_not_called()
if __name__=='__main__':unittest.main()
