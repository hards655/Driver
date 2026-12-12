"""v0.7.3: supervise the actual visible UI, not just backend readiness."""
from pathlib import Path
import json
import sys

root = Path(sys.argv[1])
p = root / "desktop.py"
s = p.read_text(encoding="utf-8")
s = s.replace("import json\n", "import json\nimport logging\n")
s = s.replace("if len(sys.argv) != 1:\n        return", "if len(sys.argv) != 1 and not (len(sys.argv)==4 and sys.argv[1]=='--window'):\n        return", 1)
start = s.index("\ndef gui():")
end = s.index("\n\nif __name__ == '__main__':", start)
s = s[:start] + '''
def native_window(url, marker):
    if not valid_loopback(url):
        raise ValueError('Invalid local UI address')
    marker = Path(marker)
    if marker.name != 'window.ready' or not marker.parent.name.startswith('driverfinder-') or not marker.parent.is_dir():
        raise ValueError('Invalid window session')
    startup_status(83, 'WebView2: імпорт бібліотек')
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
        if not shown.wait(25) or not loaded.wait(25) or end.is_set():
            return
        try:
            title = window.evaluate_js('document.title')
            if not isinstance(title,str) or not title.startswith(TITLE):
                startup_status(92, 'WebView2: отримано неочікувану сторінку')
                return
            # Only after both UI events and real DOM validation, tell the supervisor.
            marker.write_text('ready', encoding='ascii')
            browser_worker(url,webview,end)
        except Exception as exc:
            startup_status(92, 'WebView2: ' + str(exc)[:500])
    threading.Thread(target=verify,daemon=True).start()
    def closing():
        try:
            api(url,'shutdown')
        except HTTPError as exc:
            if exc.code == 409:
                message('Операція ще триває. Спочатку зупиніть її та дочекайтеся завершення поточного пакета.')
                return False
        except OSError:
            pass
        return True
    window.events.closing += closing
    try:
        startup_status(88, 'WebView2: запуск циклу Windows')
        # A dedicated writable profile avoids stale or inaccessible WebView2 profiles.
        profile = marker.parent / 'webview-profile'
        profile.mkdir(exist_ok=True)
        webview.start(gui='edgechromium', debug=False, private_mode=False,
                      storage_path=str(profile), icon=str(ROOT/'DriverFinder.ico'))
    finally:
        end.set()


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
    user.ShowWindow.argtypes = [wintypes.HWND,ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.IsIconic.restype = wintypes.BOOL
    # Restore a minimized window; otherwise preserve its current geometry.
    user.ShowWindow(hwnd,9 if user.IsIconic(hwnd) else 5)
    user.SetForegroundWindow(hwnd)


def wait_window(process, marker=None, timeout=25):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        if process.poll() is not None:
            raise RuntimeError(f'Процес вікна завершився (код {process.returncode})')
        if marker is None or marker.is_file():
            hwnd = visible_window(process.pid)
            if hwnd:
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
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\App Paths\\msedge.exe',0,winreg.KEY_READ|view) as key:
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
    env={k:v for k,v in os.environ.items() if not k.startswith('_PYI_')}
    return subprocess.Popen([str(edge),'--app='+url,'--user-data-dir='+str(directory/'edge-profile'),
                             '--no-first-run','--no-default-browser-check','--window-size=1280,820'],
                            cwd=str(edge.parent),env=env,stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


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
        child=None
        try:
            marker=directory/'window.ready'
            try:
                child=launch_native(url,marker)
                hwnd=wait_window(child,marker,timeout=25)
                foreground(hwnd)
                startup_status(100,'Інтерфейс відкрито · WebView2')
                child.wait()
                return
            except Exception as exc:
                startup_status(92,'WebView2: '+str(exc)[:500])
                # If the UI is already doing something, never terminate it.
                if api(url,'state').get('busy'):
                    if child is not None: child.wait()
                    return
                stop_child(child)
            startup_status(94,'Резервне вікно: запуск Microsoft Edge')
            child=launch_edge(url,directory)
            try:
                hwnd=wait_window(child,timeout=20)
                foreground(hwnd)
                startup_status(100,'Інтерфейс відкрито · резервне вікно Edge')
            except Exception:
                stop_child(child)
                raise
            while child.poll() is None:
                try:
                    state=api(url,'state')
                    task=state.get('browserTask')
                    if task:
                        api(url,'browser-result',{'id':task['id'],'status':'error','message':'Перевірка каталогу недоступна в резервному вікні Edge. Windows Update та локальні драйвери доступні.'})
                except OSError: pass
                time.sleep(.75)
        finally:
            shutdown_when_idle(url)

''' + s[end:]
s = s.replace("        elif sys.argv[1:] == ['--self-test']:", "        elif len(sys.argv)==4 and sys.argv[1]=='--window':\n            native_window(sys.argv[2],sys.argv[3])\n        elif sys.argv[1:] == ['--self-test']:",1)
s = s.replace("        elif len(sys.argv)==1:\n            for line in traceback.format_exc().splitlines():", "        elif len(sys.argv)==4 and sys.argv[1]=='--window':\n            for line in traceback.format_exc().splitlines():\n                startup_status(0,line)\n        elif len(sys.argv)==1:\n            for line in traceback.format_exc().splitlines():",1)
p.write_text(s,encoding="utf-8")

p=root/"test_desktop.py"
s=p.read_text(encoding="utf-8")
idx=s.index("    def test_timeout_is_reported(self):")
s=s[:idx]+'''    def test_window_requires_both_marker_and_visible_hwnd(self):
        from unittest.mock import Mock
        child=Mock(pid=123)
        child.poll.return_value=None
        with tempfile.TemporaryDirectory() as td:
            marker=Path(td)/'window.ready'
            with patch.object(desktop,'visible_window',return_value=456):
                with self.assertRaises(TimeoutError):
                    desktop.wait_window(child,marker,timeout=.01)
                marker.write_text('ready')
                self.assertEqual(desktop.wait_window(child,marker,timeout=1),456)

    def test_window_exit_is_not_success(self):
        from unittest.mock import Mock
        child=Mock(pid=123,returncode=1)
        child.poll.return_value=1
        with self.assertRaisesRegex(RuntimeError,'код 1'):
            desktop.wait_window(child,timeout=1)

'''+s[idx:]
p.write_text(s,encoding="utf-8")
p=root/"native/versioninfo.json"
v=json.loads(p.read_text(encoding="utf-8"))
for key in ("FileVersion","ProductVersion"):
    v["FixedFileInfo"][key]["Patch"]=3
    v["StringFileInfo"][key]="0.7.3.0"
p.write_text(json.dumps(v,indent=2),encoding="utf-8")
print("v0.7.3: visible-window supervisor; original HTML unchanged.")
