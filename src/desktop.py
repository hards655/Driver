"""Native Windows shell for the original 0.4 UI. No exposed Python JS bridge."""
import ctypes
from ctypes import wintypes
import json
import logging
import faulthandler
import secrets
import queue
import socketserver
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import server
import engine
import browserflow

TITLE = 'Driver finder by Filonenko v2'
ROOT = Path(__file__).resolve().parent
IDLE_TIMEOUT = 300


def startup_status(percent, text):
    # Only the unelevated GUI receives these paths from the outer launcher.
    status = os.environ.get('DRIVERFINDER_STARTUP_STATUS')
    log = os.environ.get('DRIVERFINDER_STARTUP_LOG')
    if len(sys.argv) != 1 and sys.argv[1:]!=['--gui-test'] and not (len(sys.argv)==4 and sys.argv[1]=='--window'):
        return
    text = re.sub(r'http://127\.0\.0\.1:[0-9]+/[A-Za-z0-9_-]+/', '[локальний сервер]', str(text)).replace('\n', ' ')
    if log:
        try:
            with open(log, 'a', encoding='utf-8') as f:
                f.write(time.strftime('%H:%M:%S') + '  ' + text + '\n')
        except OSError:
            pass
    if status:
        temp = Path(status).with_suffix('.new')
        try:
            temp.write_text(f'{percent}|{text}', encoding='utf-8')
            for _ in range(5):
                try:
                    os.replace(temp, status)
                    break
                except PermissionError:
                    time.sleep(.05)
        except OSError:
            pass


class ElevatedProcess:
    def __init__(self, handle):
        self.handle = handle
    def poll(self):
        code = wintypes.DWORD()
        fn = ctypes.windll.kernel32.GetExitCodeProcess
        fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        fn.restype = wintypes.BOOL
        if not fn(self.handle, ctypes.byref(code)):
            raise ctypes.WinError()
        return None if code.value == 259 else code.value
    def close(self):
        if self.handle:
            fn = ctypes.windll.kernel32.CloseHandle
            fn.argtypes = [wintypes.HANDLE]
            fn(self.handle)
            self.handle = None


class ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong),
                ('hwnd', wintypes.HWND), ('lpVerb', wintypes.LPCWSTR),
                ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int),
                ('hInstApp', wintypes.HINSTANCE), ('lpIDList', ctypes.c_void_p),
                ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIcon', wintypes.HANDLE),
                ('hProcess', wintypes.HANDLE)]


def message(text, error=False):
    if os.name == 'nt':
        ctypes.windll.user32.MessageBoxW(None, str(text), TITLE, 0x10 if error else 0x40)
    else:
        print(text, file=sys.stderr)


class DesktopHandler(server.Handler):
    def authenticated(self):
        return (self.host() and self.headers.get('Origin') ==
                f'http://127.0.0.1:{self.server.server_port}' and
                self.headers.get('X-DriverFinder') == '1' and
                self.path.startswith(f'/{server.TOKEN}/'))

    def do_POST(self):
        if not self.authenticated():
            return self.send(403, {'error': 'Forbidden'})
        with server.LOCK:
            if self.server.closing:
                return self.send(409, {'error': 'Завершення роботи'})
            self.server.last_seen = time.monotonic()
            if self.path == f'/{server.TOKEN}/shutdown':
                # Do not terminate an installation or scan mid-operation.
                if server.STATE['busy']:
                    return self.send(409, {'error': 'Операція ще триває'})
                self.server.closing = True
                self.send(200, {'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            return super().do_POST()


class LoopbackServer(ThreadingHTTPServer):
    def server_bind(self):
        # Base HTTPServer performs reverse DNS during bind. Avoid it entirely.
        socketserver.TCPServer.server_bind(self)
        self.server_name = '127.0.0.1'
        self.server_port = self.server_address[1]


def valid_loopback(url):
    return isinstance(url, str) and bool(re.fullmatch(
        r'http://127\.0\.0\.1:[0-9]{1,5}/[A-Za-z0-9_-]{43}/', url
    )) and 1 <= urlsplit(url).port <= 65535


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def report_startup(callback, event, **data):
    if not valid_loopback(callback):
        raise ValueError('Invalid local startup endpoint')
    payload = json.dumps(dict(event=event, **data), ensure_ascii=False).encode('utf-8')
    request = Request(callback, payload, {'Content-Type':'application/json'}, method='POST')
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=3) as response:
        if response.status != 200:
            raise RuntimeError('Startup acknowledgement rejected')


class StartupReceiver:
    """Authenticated, local-only handoff; no privileged write into user TEMP."""
    def __enter__(self):
        self.messages = queue.Queue(maxsize=64)
        token = secrets.token_urlsafe(32)
        receiver = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                try:
                    if self.path != '/' + token + '/' or self.headers.get('Host') != f'127.0.0.1:{self.server.server_port}':
                        raise ValueError('Invalid endpoint')
                    n = int(self.headers.get('Content-Length', '0'))
                    if not 0 < n <= 8192 or receiver.messages.full():
                        raise ValueError('Invalid message')
                    self.connection.settimeout(2)
                    data = json.loads(self.rfile.read(n))
                    if not isinstance(data,dict) or data.get('event') not in ('phase','ready','error'):
                        raise ValueError('Invalid event')
                    if data['event']=='ready' and not valid_loopback(data.get('url')):
                        raise ValueError('Invalid backend URL')
                except (OSError, ValueError, TypeError):
                    self.send_error(400)
                    return
                self.send_response(200)
                self.send_header('Content-Length','0')
                self.end_headers()
                receiver.messages.put_nowait(data)
        self.server = LoopbackServer(('127.0.0.1',0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}/{token}/'
        self.thread = threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.1},daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def wait(self, process, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                data = self.messages.get(timeout=min(.15,max(.001,deadline-time.monotonic())))
            except queue.Empty:
                code = process.poll()
                if code is not None:
                    raise RuntimeError(f'Системний модуль завершився (код {code}).')
                continue
            if data['event']=='ready':
                return data['url']
            message = str(data.get('message',''))[:500]
            if data['event']=='error':
                raise RuntimeError(message or 'Помилка системного модуля')
            startup_status(70, 'Модуль: ' + message)
        raise TimeoutError(f'Системний модуль не підтвердив запуск за {timeout} с.')


def backend(ready_path=None, callback=None):
    if callback is not None:
        report_startup(callback, 'phase', message='Python: запуск локального HTTP-модуля')
    else:
        # Retained only for the in-process read-only fallback and local tests.
        ready = Path(ready_path)
        if ready.name != 'ready.json' or not ready.parent.name.startswith('driverfinder-') or not ready.parent.is_dir():
            raise ValueError('Invalid startup session')
    server.BROWSER_ENABLED = True
    with LoopbackServer(('127.0.0.1', 0), DesktopHandler) as httpd:
        httpd.last_seen = time.monotonic()
        httpd.closing = False
        url = f'http://127.0.0.1:{httpd.server_port}/{server.TOKEN}/'
        if callback is not None:
            report_startup(callback, 'ready', url=url)
        else:
            with ready.open('x', encoding='utf-8') as out:
                json.dump({'url': url}, out)
        def watchdog():
            while True:
                time.sleep(5)
                with server.LOCK:
                    if httpd.closing:
                        return
                    if not server.STATE['busy'] and time.monotonic() - httpd.last_seen > IDLE_TIMEOUT:
                        httpd.closing = True
                        break
            httpd.shutdown()
        threading.Thread(target=watchdog, daemon=True).start()
        httpd.serve_forever()


def backend_command(ready):
    exe = Path(sys.executable)
    if getattr(sys, 'frozen', False):
        wrapper = os.environ.get('DRIVERFINDER_WRAPPER')
        if not wrapper or not Path(wrapper).is_file():
            raise RuntimeError('Запустіть зовнішній Driver finder by Filonenko v2.exe.')
        return wrapper, ['--backend', str(ready)]
    # pythonw avoids a flashing console when launching the privileged engine.
    gui = exe.with_name('pythonw.exe')
    return str(gui if gui.exists() else exe), ['-E', '-s', str(Path(__file__).resolve()), '--backend', str(ready)]


def spawn_backend(ready, force_direct=False):
    exe, args = backend_command(ready)
    working = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32')
    # PyInstaller modifies the DLL search path. Restore it around launching an
    # independent native wrapper so it cannot inherit the first extracted bundle.
    setdir = ctypes.windll.kernel32.SetDllDirectoryW
    setdir.argtypes = [wintypes.LPCWSTR]
    setdir(None)
    try:
        if not force_direct and not engine.is_admin():
            startup_status(58, 'Підтвердіть запит Windows (UAC)')
            info = ShellExecuteInfo()
            info.cbSize = ctypes.sizeof(info)
            info.fMask = 0x40 | 0x100 | 0x400 # NOCLOSEPROCESS | NOASYNC | FLAG_NO_UI
            info.lpVerb, info.lpFile = 'runas', exe
            info.lpParameters = subprocess.list2cmdline(args)
            info.lpDirectory, info.nShow = working, 1
            shell = ctypes.WinDLL('shell32', use_last_error=True).ShellExecuteExW
            shell.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
            shell.restype = wintypes.BOOL
            if shell(ctypes.byref(info)) and info.hProcess:
                startup_status(66, 'Системний модуль: розпакування та запуск')
                return ElevatedProcess(wintypes.HANDLE(info.hProcess))
            error = ctypes.get_last_error()
            startup_status(63, f'UAC не підтверджено (код {error}); режим сканування')
            return None
        return subprocess.Popen([exe, *args], cwd=working, creationflags=subprocess.CREATE_NO_WINDOW,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        if getattr(sys, 'frozen', False):
            setdir(str(sys._MEIPASS))


def read_ready(ready, process=None, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            url = json.loads(ready.read_text(encoding='utf-8'))['url']
            if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}/[A-Za-z0-9_-]{43}/', url):
                raise ValueError('Invalid startup URL')
            if not 1 <= urlsplit(url).port <= 65535:
                raise ValueError('Invalid startup port')
            return url
        except (OSError, json.JSONDecodeError, KeyError):
            if process is not None:
                code = process.poll()
                if code is not None:
                    raise RuntimeError(f'Системний модуль завершився до запуску (код {code}).')
            time.sleep(.15)
    raise RuntimeError('Системний модуль не відповів за 90 секунд. Перевірте запит UAC та журнал запуску.')


def connect_backend(ready, force_direct=False):
    process = None
    url = None
    try:
        with StartupReceiver() as receiver:
            process = spawn_backend(receiver.url, force_direct=force_direct)
            if process is None:
                raise RuntimeError('UAC не підтверджено')
            url = receiver.wait(process)
            state = api(url, 'state')
            if 'busy' not in state:
                raise RuntimeError('Некоректна відповідь локального модуля')
            if force_direct:
                return url, process
            startup_status(78, 'Системний модуль готовий' if state.get('admin') else 'Режим сканування: без прав адміністратора')
            return url
    except Exception as exc:
        if url:
            try: api(url, 'shutdown')
            except Exception: pass
        if force_direct:
            if process is not None:
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            raise
        startup_status(73, 'Модуль: ' + str(exc))
        startup_status(75, 'Резервний запуск: локальне сканування без адміністратора')
        # Same process, no second unpacking, no UAC, no cross-user filesystem.
        # Existing server-side privilege checks continue to forbid installation.
        errors = queue.Queue(maxsize=1)
        def run_local():
            try: backend(ready)
            except Exception as error: errors.put(error)
        worker = threading.Thread(target=run_local, daemon=True)
        worker.start()
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline:
            if not errors.empty(): raise errors.get_nowait()
            time.sleep(.05)
        fallback = read_ready(ready, timeout=2)
        state = api(fallback, 'state')
        if 'busy' not in state or state.get('admin'):
            raise RuntimeError('Некоректний резервний режим')
        startup_status(78, 'Сканування доступне. Для встановлення перезапустіть програму і підтвердьте UAC.')
        return fallback
    finally:
        if isinstance(process, ElevatedProcess):
            process.close()


def startup_test():
    with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
        url, process = connect_backend(Path(td) / 'ready.json', force_direct=True)
        try:
            if 'busy' not in api(url, 'state'):
                raise RuntimeError('Invalid backend state')
        finally:
            api(url, 'shutdown')
            try:
                code = process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise
            if code:
                raise RuntimeError(f'Backend smoke test exit code {code}')


def api(url, action, data=None):
    origin = f'http://{urlsplit(url).netloc}'
    req = Request(url + action, json.dumps(data or {}, ensure_ascii=False).encode('utf-8'), {'Origin': origin, 'X-DriverFinder': '1', 'Content-Type': 'application/json'}, method='POST')
    with build_opener(ProxyHandler({})).open(req, timeout=3) as response:
        return json.load(response)


def browser_worker(url, webview, end):
    """Separate, visible browser session. The local UI never navigates away."""
    popup=None; closed=threading.Event(); loaded=threading.Event()
    task_id=None; approved=0; navigated=False; waiting=False; reported=None
    def close_popup():
        nonlocal popup
        if popup is not None and not closed.is_set():
            try: popup.destroy()
            except Exception: pass
        popup=None
    def reply(task, status, **kw):
        api(url,'browser-result',dict(id=task['id'],status=status,**kw))
    try:
        while not end.wait(.7):
            try:
                state=api(url,'state');task=state.get('browserTask')
                if not task:
                    task_id=None
                    if not state.get('busy') or state.get('kind')!='scan':close_popup()
                    continue
                if task['verify'] and not task.get('openRequested',False):
                    # Initial 403: stay in the main UI until the visitor chooses
                    # to open the real site. Do not manufacture a CAPTCHA.
                    continue
                if task['id']!=task_id:
                    task_id=task['id'];approved=0;waiting=task['verify'];navigated=False;reported=None
                    if not catalog_safe(task['url']):
                        reply(task,'error',message='Некоректна адреса');continue
                    if popup is None or closed.is_set():
                        if not task['verify']:
                            reply(task,'error',message='Вікно каталогу закрито');continue
                        closed.clear();loaded.clear()
                        popup=webview.create_window('DriverFinder — каталог driverpack.io',url=task['url'],width=850,height=650,min_size=(560,400),js_api=None)
                        popup.events.closed += lambda:closed.set()
                        popup.events.loaded += lambda:loaded.set()
                    else:
                        if task['verify']:popup.show()
                        loaded.clear();popup.load_url(task['url'])
                    navigated=True
                if not navigated:continue
                if closed.is_set():
                    reply(task,'error',message='Вікно перевірки закрито');navigated=False;continue
                if waiting:
                    if task['approved']<=approved:
                        # Classify only for the explanatory UI; do not accept or
                        # return a page until the visitor explicitly confirms.
                        if loaded.is_set():
                            try:
                                actual=popup.get_current_url()
                                raw=popup.evaluate_js('document.documentElement.outerHTML')
                                detail=browserflow.page_detail(raw,task['url'],actual)
                                if detail!=reported:
                                    api(url,'browser-view',{'id':task['id'],'view':detail,'detail':browserflow.mismatch_reason(task['url'],actual,raw) if detail=='wrong' else ''})
                                    reported=detail
                            except Exception:
                                pass
                        continue
                    approved=task['approved']
                elif not loaded.is_set():continue
                # Only read the document after the visitor confirms a challenge,
                # or when a subsequent ordinary catalog navigation has loaded.
                actual=popup.get_current_url()
                raw=popup.evaluate_js('document.documentElement.outerHTML')
                reason=browserflow.mismatch_reason(task['url'],actual,raw)
                if reason:
                    if waiting:
                        api(url,'browser-view',{'id':task['id'],'view':'wrong','detail':reason})
                        continue
                    reply(task,'error',message=reason);navigated=False;continue
                status=browserflow.page_status(raw,task['url'],actual)
                if status=='catalog':
                    reply(task,'catalog',url=actual,html=raw);navigated=False
                    try:popup.hide()
                    except Exception:pass
                    # Preserve the already-approved browser session without
                    # covering the main UI with ordinary catalog pages.
                elif status=='challenge' or (waiting and status=='unknown'):
                    if not waiting:
                        popup.show()
                        api(url,'browser-wait',{'id':task['id']});waiting=True
                    else:message('Сторінка каталогу ще не підтверджена. Завершіть перевірку у вікні сайту та натисніть «Продовжити» знову.')
                else:
                    reply(task,'error',message='Сайт не повернув підтверджену сторінку каталогу');navigated=False
            except Exception as ex:
                if 'task' in locals() and task and task['id']==task_id:
                    try:reply(task,'error',message='WebView2: '+str(ex)[:180]);navigated=False
                    except Exception:pass
    finally:close_popup()


def catalog_safe(url):
    import catalog
    return catalog.allowed(url)


def native_window(url, marker):
    if not valid_loopback(url):
        raise ValueError('Invalid local UI address')
    marker = Path(marker)
    if marker.name != 'window.ready' or not marker.parent.name.startswith('driverfinder-') or not marker.parent.is_dir():
        raise ValueError('Invalid window session')
    startup_status(83, 'WebView2: імпорт бібліотек')
    diagnostic = marker.parent / 'window-diagnostic.log'
    stream = open(diagnostic,'a',encoding='utf-8',buffering=1)
    sys.stdout = sys.stderr = stream
    faulthandler.enable(file=stream)
    import webview
    class LogHandler(logging.Handler):
        def emit(self, record):
            try: startup_status(87, 'WebView2: ' + self.format(record)[:700])
            except Exception: pass
    logger = logging.getLogger('pywebview')
    logger.addHandler(LogHandler())
    logger.setLevel(logging.INFO)
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
    webview.settings['ALLOW_DOWNLOADS'] = False
    webview.settings['ALLOW_FILE_URLS'] = False
    webview.settings['OPEN_DEVTOOLS_IN_DEBUG'] = False
    startup_status(85, 'WebView2: створення головного вікна')
    window = webview.create_window(TITLE, url=url, width=1280, height=820,
                                   min_size=(880,600), resizable=True, hidden=False,
                                   background_color='#111316', text_select=True)
    end = threading.Event()
    shown = threading.Event()
    loaded = threading.Event()
    def initialized(renderer):
        startup_status(86, 'WebView2: renderer ' + str(renderer))
        return renderer == 'edgechromium'
    def on_shown():
        shown.set()
        startup_status(90, 'Головне вікно створено')
    def on_loaded():
        loaded.set()
        startup_status(94, 'HTML завантажено · перевірка видимості')
    window.events.initialized += initialized
    window.events.shown += on_shown
    window.events.loaded += on_loaded
    def verify():
        if not shown.wait(25) or end.is_set():
            return
        try:
            # The original HTML polls the authenticated state endpoint every 850 ms.
            # Unlike evaluate_js, this does not depend on eval or CSP exceptions.
            deadline=time.monotonic()+25
            while not end.is_set() and time.monotonic()<deadline:
                if api(url,'state').get('uiTicks',0)>0:
                    break
                time.sleep(.15)
            else:
                return
            startup_status(96,'Інтерфейс: HTML та JavaScript відповідають')
            try:
                hwnd = int(window.native.Handle.ToInt64())
            except Exception as exc:
                startup_status(96,'WebView2: HWND недоступний: '+str(exc)[:200])
                hwnd = 0
            marker.write_text(str(hwnd), encoding='ascii')
            startup_status(96,'WebView2: HWND='+str(hwnd))
            if (marker.parent/'gui-test.mode').is_file():
                while not end.wait(.2):
                    if (marker.parent/'gui-test.stop').is_file():
                        window.destroy()
                        return
            else:
                browser_worker(url,webview,end)
        except Exception as exc:
            startup_status(92, 'WebView2: ' + str(exc)[:500])
    threading.Thread(target=verify,daemon=True).start()
    # The parent alone owns the backend lifetime. Closing or crashing the
    # renderer must never shut down the HTTP server before the fallback.
    close_requested = threading.Event()
    def closing():
        try:
            if api(url,'state').get('busy'):
                message('Операція ще триває. Спочатку зупиніть її.')
                return False
        except OSError:
            pass
        close_requested.set()
        startup_status(97,'WebView2: подія закриття вікна')
    def closed():
        if close_requested.is_set():
            (marker.parent/'window.closed').write_text('closed',encoding='ascii')
        startup_status(97,'WebView2: вікно закрито')
    window.events.closing += closing
    window.events.closed += closed
    try:
        startup_status(88, 'WebView2: запуск циклу Windows')
        # A dedicated writable profile avoids stale or inaccessible WebView2 profiles.
        profile = marker.parent / 'webview-profile'
        profile.mkdir(exist_ok=True)
        webview.start(gui='edgechromium', debug=False, private_mode=False,
                      storage_path=str(profile), icon=str(ROOT/'DriverFinder.ico'))
    finally:
        end.set()
        startup_status(97,'WebView2: цикл вікна завершився; close='+str(close_requested.is_set()))
        stream.flush()


def visible_window(pid):
    """Find an actual visible top-level window with our title and process ID."""
    user = ctypes.WinDLL('user32', use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type,wintypes.LPARAM]
    user.EnumWindows.restype = wintypes.BOOL
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsWindowVisible.restype = wintypes.BOOL
    user.GetWindowTextW.argtypes = [wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    user.GetWindowTextW.restype = ctypes.c_int
    user.GetWindowRect.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.RECT)]
    user.GetWindowRect.restype = wintypes.BOOL
    found = []
    @callback_type
    def collect(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user.GetWindowTextW(hwnd,title,len(title))
            rect = wintypes.RECT()
            if TITLE.casefold() in title.value.casefold() and user.GetWindowRect(hwnd,ctypes.byref(rect)) and rect.right-rect.left>200 and rect.bottom-rect.top>100:
                found.append(hwnd)
        return True
    user.EnumWindows(collect,0)
    return found[0] if found else None


def foreground(hwnd):
    user = ctypes.WinDLL('user32')
    user.ShowWindowAsync.argtypes = [wintypes.HWND,ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.IsIconic.restype = wintypes.BOOL
    user.ShowWindowAsync(hwnd,9 if user.IsIconic(hwnd) else 5)
    user.SetForegroundWindow(hwnd)


def hwnd_state(hwnd,pid):
    if not hwnd:
        return 'missing'
    user=ctypes.WinDLL('user32',use_last_error=True)
    for name in ('IsWindow','IsWindowVisible','IsIconic'):
        fn=getattr(user,name)
        fn.argtypes=[wintypes.HWND]
        fn.restype=wintypes.BOOL
    user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype=wintypes.DWORD
    if not user.IsWindow(hwnd):
        return 'destroyed'
    owner=wintypes.DWORD()
    user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
    if owner.value!=pid:
        return 'foreign'
    if user.IsIconic(hwnd):
        return 'minimized'
    if not user.IsWindowVisible(hwnd):
        return 'hidden'
    return 'visible'


def actual_window(process,marker=None):
    if marker is not None:
        try:
            hwnd=int(marker.read_text(encoding='ascii').strip())
            if hwnd_state(hwnd,process.pid) in ('visible','hidden','minimized'):
                return hwnd
        except (OSError,ValueError): pass
    return visible_window(process.pid)


def reveal_hidden(hwnd,pid):
    state=hwnd_state(hwnd,pid)
    if state not in ('hidden','minimized'):
        return
    user=ctypes.WinDLL('user32')
    user.ShowWindowAsync.argtypes=[wintypes.HWND,ctypes.c_int]
    user.ShowWindowAsync(hwnd,9 if state=='minimized' else 5)


def wait_window(process, marker=None, timeout=25, predicate=None):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Процес вікна завершився (код {process.returncode})')
        if marker is None or marker.is_file():
            hwnd = actual_window(process,marker)
            if hwnd:
                reveal_hidden(hwnd,process.pid)
                if hwnd_state(hwnd,process.pid)=='visible' and (predicate is None or predicate()):
                    return hwnd
        time.sleep(.15)
    raise TimeoutError(f'Видиме вікно не з’явилося за {timeout} с.')


def launch_native(url, marker):
    if getattr(sys,'frozen',False):
        cmd=[sys.executable,'--window',url,str(marker)]
    else:
        cmd=[sys.executable,str(Path(__file__).resolve()),'--window',url,str(marker)]
    env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1')
    return subprocess.Popen(cmd,env=env,cwd=str(Path(sys.executable).parent),
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def find_edge():
    import winreg
    for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe',0,winreg.KEY_READ|view) as key:
                candidate=Path(winreg.QueryValueEx(key,None)[0].strip('"'))
                if candidate.is_file(): return candidate
        except OSError: pass
    for key in ('ProgramFiles(x86)','ProgramFiles'):
        if os.environ.get(key):
            candidate=Path(os.environ[key])/'Microsoft'/'Edge'/'Application'/'msedge.exe'
            if candidate.is_file(): return candidate
    raise RuntimeError('Microsoft Edge не знайдено. Встановіть WebView2 Runtime або Microsoft Edge.')


def launch_edge(url, directory):
    # Standard browser app window, no debugging port, no security-disabling flags.
    # An isolated temporary profile avoids handing off to a pre-existing browser.
    edge=find_edge()
    env={k:v for k,v in os.environ.items() if not k.startswith(('_PYI_','PYINSTALLER_'))}
    bundle = str(getattr(sys,'_MEIPASS',''))
    if bundle:
        base=os.path.normcase(os.path.abspath(bundle))
        env['PATH']=os.pathsep.join(x for x in env.get('PATH','').split(os.pathsep)
             if x and not (os.path.normcase(os.path.abspath(x))==base or os.path.normcase(os.path.abspath(x)).startswith(base+os.sep)))
    setdir=ctypes.windll.kernel32.SetDllDirectoryW
    setdir.argtypes=[wintypes.LPCWSTR]
    setdir(None)
    try:
        with open(directory/'edge-diagnostic.log','ab') as diag:
            return subprocess.Popen([str(edge),'--app='+url,'--user-data-dir='+str(directory/'edge-profile'),
                                     '--no-first-run','--no-default-browser-check','--window-size=1280,820'],
                                    cwd=str(edge.parent),env=env,stdin=subprocess.DEVNULL,
                                    stdout=diag,stderr=diag)
    finally:
        if bundle: setdir(bundle)


def stop_child(child):
    if child is not None and child.poll() is None:
        child.terminate()
        try: child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def shutdown_when_idle(url):
    # Do not kill the backend while a driver operation is running.
    while True:
        try:
            if not api(url,'state').get('busy'):
                api(url,'shutdown')
                return
        except (OSError,ValueError): return
        time.sleep(1)


def append_diagnostics(directory):
    for name in ('window-diagnostic.log','edge-diagnostic.log'):
        p=directory/name
        try:
            with p.open('rb') as f:
                f.seek(max(0,p.stat().st_size-12000))
                lines=f.read().decode('utf-8','replace').splitlines()
            for line in lines[-40:]:
                startup_status(97,name+': '+line[:700])
        except OSError:
            pass


def stable_window(child,url,seconds=10,marker=None):
    # A brief native redraw/handle recreation is not a crash. Require ten
    # continuous visible seconds, with fresh browser polls, within a bounded
    # deadline. Never terminate a live renderer for one failed title lookup.
    deadline=time.monotonic()+max(35,seconds+15)
    visible_since=None
    last_state=None
    last_tick=api(url,'state').get('uiTicks',0)
    fresh=time.monotonic()
    last_reveal=0
    while time.monotonic()<deadline:
        code=child.poll()
        if code is not None:
            raise RuntimeError(f'Вікно закрилося під час запуску (код {code})')
        now=time.monotonic()
        hwnd=actual_window(child,marker)
        state=hwnd_state(hwnd,child.pid)
        if state!=last_state:
            startup_status(96,f'Вікно: {state}; HWND={hwnd}; PID={child.pid}')
            last_state=state
        if state=='visible':
            if visible_since is None: visible_since=now
        else:
            visible_since=None
            if hwnd and now-last_reveal>=2:
                reveal_hidden(hwnd,child.pid)
                last_reveal=now
        ticks=api(url,'state').get('uiTicks',0)
        if ticks>last_tick:
            fresh=now
            last_tick=ticks
        if visible_since is not None and now-visible_since>=seconds and now-fresh<3:
            return
        time.sleep(.25)
    raise RuntimeError('Не підтверджено стабільну видимість та JavaScript: '+str(last_state))


def native_session(url,directory,smoke=False):
    marker=directory/'window.ready'
    child=launch_native(url,marker)
    try:
        hwnd=wait_window(child,marker,timeout=35)
        foreground(hwnd)
        startup_status(96,'Перевірка стабільності вікна та JavaScript')
        stable_window(child,url,seconds=10,marker=marker)
        startup_status(100,'Інтерфейс відкрито · WebView2')
        if smoke:
            (directory/'gui-test.stop').write_text('stop',encoding='ascii')
            code=child.wait(timeout=20)
        else:
            code=child.wait()
        startup_status(97,f'WebView2: процес завершився, код {code}')
        if code != 0 or not (directory/'window.closed').is_file():
            raise RuntimeError(f'Непередбачене закриття WebView2 (код {code})')
    finally:
        if child.poll() is None and not api(url,'state').get('busy'):
            stop_child(child)
        append_diagnostics(directory)


def edge_session(url,directory,smoke=False):
    baseline=api(url,'state').get('uiTicks',0)
    child=launch_edge(url,directory)
    try:
        hwnd=wait_window(child,timeout=35,predicate=lambda:api(url,'state').get('uiTicks',0)>baseline)
        foreground(hwnd)
        stable_window(child,url,seconds=10)
        startup_status(100,'Інтерфейс відкрито · резервне вікно Edge')
        if smoke:
            # Only the dedicated disposable browser instance is terminated.
            stop_child(child)
            return
        while child.poll() is None:
            try:
                state=api(url,'state')
                task=state.get('browserTask')
                if task:
                    api(url,'browser-result',{'id':task['id'],'status':'error','message':'Ручна перевірка каталогу доступна лише у WebView2. Windows Update та локальні драйвери доступні.'})
            except OSError:
                pass
            time.sleep(.75)
        startup_status(97,f'Edge: процес завершився, код {child.returncode}')
        if child.returncode:
            raise RuntimeError(f'Edge завершився з кодом {child.returncode}')
    finally:
        if child.poll() is None and not api(url,'state').get('busy'):
            stop_child(child)
        append_diagnostics(directory)


def gui():
    if not engine.supported():
        raise RuntimeError('Потрібна Windows 10/11 x64.')
    if engine.is_admin():
        raise RuntimeError('Відкрийте EXE звичайним кліком. Права запитуються для системного модуля окремо.')
    startup_status(52,'Підготовка локального модуля')
    with tempfile.TemporaryDirectory(prefix='driverfinder-',ignore_cleanup_errors=True) as td:
        directory=Path(td)
        url=connect_backend(directory/'ready.json')
        startup_status(80,'Локальний модуль готовий · запуск графічного вікна')
        try:
            try:
                native_session(url,directory)
            except Exception as exc:
                startup_status(92,'WebView2: '+str(exc)[:500])
                if api(url,'state').get('busy'):
                    shutdown_when_idle(url)
                    raise RuntimeError('Вікно закрилося під час операції. Операцію завершено без примусового переривання.')
                startup_status(94,'Відновлення інтерфейсу через Microsoft Edge')
                edge_session(url,directory)
        finally:
            shutdown_when_idle(url)


def gui_smoke_test():
    # Exercise the *packaged* real UI against a local server, without scanning
    # or installing anything, and require sustained visibility and JS polls.
    with tempfile.TemporaryDirectory(prefix='driverfinder-',ignore_cleanup_errors=True) as td:
        directory=Path(td)
        os.environ['DRIVERFINDER_STARTUP_LOG']=str(directory/'gui-smoke.log')
        os.environ['DRIVERFINDER_STARTUP_STATUS']=str(directory/'gui-smoke.status')
        (directory/'gui-test.mode').write_text('test',encoding='ascii')
        ready=directory/'ready.json'
        worker=threading.Thread(target=backend,args=(ready,),daemon=True)
        worker.start()
        url=read_ready(ready,timeout=10)
        try:
            try:
                native_session(url,directory,smoke=True)
                startup_status(100,'GUI TEST: native PASS')
            except Exception as exc:
                startup_status(92,'GUI TEST: native FAIL; testing recovery: '+str(exc))
            edge_session(url,directory,smoke=True)
            startup_status(100,'GUI TEST: recovery Edge PASS')
        finally:
            shutdown_when_idle(url)
            worker.join(5)
            # Native windowed executable has no stdout; retain evidence outside
            # the extraction dir in the CI workspace for the workflow logs.
            target=os.environ.get('DF_GUI_TEST_LOG')
            if target:
                chunks=[]
                for name in ('gui-smoke.log','window-diagnostic.log','edge-diagnostic.log'):
                    try: chunks.append(name+'\n'+(directory/name).read_text(encoding='utf-8',errors='replace')[-20000:])
                    except OSError: pass
                Path(target).write_text('\n'.join(chunks),encoding='utf-8')


if __name__ == '__main__':
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--backend':
            if not valid_loopback(sys.argv[2]):
                raise ValueError('Invalid local startup endpoint')
            backend(callback=sys.argv[2])
        elif sys.argv[1:]==['--gui-test']:
            gui_smoke_test()
        elif len(sys.argv)==4 and sys.argv[1]=='--window':
            native_window(sys.argv[2],sys.argv[3])
        elif sys.argv[1:] == ['--self-test']:
            import webview
            for name in ('DriverFinderByFilonenko.html', 'windows.ps1', 'DriverFinder.ico'):
                if not (ROOT / name).is_file():
                    raise RuntimeError('Missing resource: ' + name)
        elif sys.argv[1:] == ['--startup-test']:
            startup_test()
        elif len(sys.argv) == 1:
            gui()
        else:
            raise ValueError('Невідомий аргумент запуску')
    except Exception as e:
        if sys.stderr is not None:
            traceback.print_exc()
        startup_status(0, 'Помилка: ' + str(e))
        if len(sys.argv)==3 and sys.argv[1]=='--backend':
            # A hidden modal dialog in an elevated child can block the whole GUI.
            try:
                report_startup(sys.argv[2], 'error', message=type(e).__name__ + ': ' + str(e)[:400])
            except Exception:
                pass
        elif len(sys.argv)==4 and sys.argv[1]=='--window':
            for line in traceback.format_exc().splitlines():
                startup_status(0,line)
        elif sys.argv[1:]==['--gui-test']:
            target=os.environ.get('DF_GUI_TEST_LOG')
            if target:
                with open(target,'a',encoding='utf-8') as f: f.write(traceback.format_exc())
        elif len(sys.argv)==1:
            for line in traceback.format_exc().splitlines():
                startup_status(0, line)
            message(str(e), True)
        sys.exit(1)
