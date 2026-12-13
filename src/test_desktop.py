import tempfile, threading, unittest, os
from unittest.mock import patch
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import desktop, server

class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='driverfinder-')
        self.ready = Path(self.temp.name)/'ready.json'
        server.change(busy=False)
        self.worker=threading.Thread(target=desktop.backend,args=(self.ready,),daemon=True)
        self.worker.start()
        self.url=desktop.read_ready(self.ready)
    def tearDown(self):
        server.change(busy=False)
        try: desktop.api(self.url,'shutdown')
        except OSError: pass
        self.worker.join(3)
        self.temp.cleanup()
    def test_exact_ui(self):
        with urlopen(self.url,timeout=3) as r:
            self.assertEqual(r.read(), (desktop.ROOT/'DriverFinderByFilonenko.html').read_bytes())
        self.assertIn('busy',desktop.api(self.url,'state'))
    def test_browser_heartbeat(self):
        count=desktop.api(self.url,'state').get('uiTicks',0)
        origin=self.url.split('/',3)[0]+'//'+self.url.split('/',3)[2]
        req=Request(self.url+'state',b'{}',{'Origin':origin,'X-DriverFinder':'1','Content-Type':'application/json','User-Agent':'Mozilla/5.0 test'},method='POST')
        with urlopen(req,timeout=3) as response:
            self.assertEqual(response.status,200)
        self.assertEqual(desktop.api(self.url,'state').get('uiTicks',0),count+1)

    def test_busy_shutdown_guard(self):
        server.change(busy=True)
        with self.assertRaises(HTTPError) as cm:
            desktop.api(self.url,'shutdown')
        self.assertEqual(cm.exception.code,409)
        self.assertTrue(desktop.api(self.url,'state')['busy'])
        server.change(busy=False)
        self.assertTrue(desktop.api(self.url,'shutdown')['ok'])
        self.worker.join(3)
        self.assertFalse(self.worker.is_alive())
    def test_unauthorized_shutdown(self):
        with self.assertRaises(HTTPError) as cm:
            urlopen(Request(self.url+'shutdown',b'{}',method='POST'),timeout=3)
        self.assertEqual(cm.exception.code,403)
        self.assertFalse(desktop.api(self.url,'state')['busy'])

class StartupTests(unittest.TestCase):
    def test_backend_exit_is_reported(self):
        class FailedProcess:
            def poll(self): return 17
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(RuntimeError, '17'):
                desktop.read_ready(Path(td)/'missing.json', FailedProcess(), timeout=5)
    def test_loopback_handshake(self):
        class Running:
            def poll(self): return None
        with desktop.StartupReceiver() as receiver:
            worker = threading.Thread(target=desktop.backend, kwargs={'callback':receiver.url}, daemon=True)
            worker.start()
            url = receiver.wait(Running(), timeout=3)
            self.assertIn('busy',desktop.api(url,'state'))
            self.assertTrue(desktop.api(url,'shutdown')['ok'])
            worker.join(3)
            self.assertFalse(worker.is_alive())

    def test_backend_error_report(self):
        class Running:
            def poll(self): return None
        with desktop.StartupReceiver() as receiver:
            desktop.report_startup(receiver.url,'error',message='backend failure')
            with self.assertRaisesRegex(RuntimeError,'backend failure'):
                receiver.wait(Running(), timeout=2)

    def test_uac_timeout_fallback(self):
        with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
            with patch.object(desktop,'spawn_backend',return_value=None), patch.object(desktop.engine,'is_admin',return_value=False):
                url = desktop.connect_backend(Path(td)/'ready.json')
                self.assertFalse(desktop.api(url,'state')['admin'])
                self.assertTrue(desktop.api(url,'shutdown')['ok'])

    def test_window_requires_both_marker_and_visible_hwnd(self):
        from unittest.mock import Mock
        child=Mock(pid=123)
        child.poll.return_value=None
        with tempfile.TemporaryDirectory() as td:
            marker=Path(td)/'window.ready'
            with patch.object(desktop,'visible_window',return_value=456), patch.object(desktop,'hwnd_state',return_value='visible'), patch.object(desktop,'reveal_hidden'):
                with self.assertRaises(TimeoutError):
                    desktop.wait_window(child,marker,timeout=.01)
                marker.write_text('ready')
                self.assertEqual(desktop.wait_window(child,marker,timeout=1),456)

    def test_stability_rejects_early_exit(self):
        from unittest.mock import Mock
        child=Mock(pid=123)
        child.poll.return_value=0
        with patch.object(desktop,'api',return_value={'uiTicks':1}):
            with self.assertRaisesRegex(RuntimeError,'код 0'):
                desktop.stable_window(child,'unused',seconds=1)

    def test_window_exit_is_not_success(self):
        from unittest.mock import Mock
        child=Mock(pid=123,returncode=1)
        child.poll.return_value=1
        with self.assertRaisesRegex(RuntimeError,'код 1'):
            desktop.wait_window(child,timeout=1)

    def test_timeout_is_reported(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(RuntimeError):
                desktop.read_ready(Path(td)/'missing.json', timeout=0)
    def test_startup_log_and_status(self):
        with tempfile.TemporaryDirectory() as td:
            status, log = Path(td)/'status', Path(td)/'log'
            with patch.dict(os.environ, {'DRIVERFINDER_STARTUP_STATUS':str(status), 'DRIVERFINDER_STARTUP_LOG':str(log)}), patch.object(desktop.sys,'argv',['desktop.py']):
                desktop.startup_status(82, 'Локальний модуль готовий')
            self.assertEqual(status.read_text(encoding='utf-8'), '82|Локальний модуль готовий')
            self.assertIn('Локальний модуль готовий', log.read_text(encoding='utf-8'))

if __name__=='__main__':unittest.main()
