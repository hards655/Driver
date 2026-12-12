"""v0.7.5 - UI lifetime, crash diagnostics and real packaged GUI smoke tests."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1: raise RuntimeError("Unexpected source "+file+": "+before[:100])
    p.write_text(s.replace(before,after),encoding='utf-8')

replace('desktop.py','import logging\n','import logging\nimport faulthandler\n')
# The pywebview process is a windowed frozen Python: stdout/stderr may be None.
# Preserve crash and .NET diagnostics, without changing the original HTML.
replace('desktop.py', '''    startup_status(83, 'WebView2: імпорт бібліотек')
    import webview''','''    startup_status(83, 'WebView2: імпорт бібліотек')
    diagnostic = marker.parent / 'window-diagnostic.log'
    stream = open(diagnostic,'a',encoding='utf-8',buffering=1)
    sys.stdout = sys.stderr = stream
    faulthandler.enable(file=stream)
    import webview''')
replace('desktop.py', '''    def closing():
        try:
            api(url,'shutdown')
        except HTTPError as exc:
            if exc.code == 409:
                message('Операція ще триває. Спочатку зупиніть її та дочекайтеся завершення поточного пакета.')
                return False
        except OSError:
            pass
        return True
    window.events.closing += closing''','''    # The parent alone owns the backend lifetime. Closing or crashing the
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
    window.events.closed += closed''')
replace('desktop.py', '''    finally:
        end.set()


def visible_window''','''    finally:
        end.set()
        startup_status(97,'WebView2: цикл вікна завершився; close='+str(close_requested.is_set()))
        stream.flush()


def visible_window''')
# Test closure is requested only by the parent in a dedicated smoke-test session.
replace('desktop.py', '''            marker.write_text('ready', encoding='ascii')
            browser_worker(url,webview,end)''','''            marker.write_text('ready', encoding='ascii')
            if (marker.parent/'gui-test.mode').is_file():
                while not end.wait(.2):
                    if (marker.parent/'gui-test.stop').is_file():
                        window.destroy()
                        return
            else:
                browser_worker(url,webview,end)''')
# Restore OS loader paths before starting external Edge, per PyInstaller docs.
replace('desktop.py', '''    env={k:v for k,v in os.environ.items() if not k.startswith('_PYI_')}
    return subprocess.Popen([str(edge),'--app='+url,'--user-data-dir='+str(directory/'edge-profile'),
                             '--no-first-run','--no-default-browser-check','--window-size=1280,820'],
                            cwd=str(edge.parent),env=env,stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)''','''    env={k:v for k,v in os.environ.items() if not k.startswith(('_PYI_','PYINSTALLER_'))}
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
        if bundle: setdir(bundle)''')
# Use continuously advancing browser heartbeat, not a single historic poll.
p=root/'desktop.py'
s=p.read_text(encoding='utf-8')
start=s.index('\ndef gui():')
end=s.index("\n\nif __name__ == '__main__':",start)
s=s[:start]+'''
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


def stable_window(child,url,seconds=10):
    start=time.monotonic()
    baseline=api(url,'state').get('uiTicks',0)
    while time.monotonic()-start<seconds:
        code=child.poll()
        if code is not None:
            raise RuntimeError(f'Вікно закрилося під час запуску (код {code})')
        if not visible_window(child.pid):
            raise RuntimeError('Графічне вікно зникло під час запуску')
        time.sleep(.25)
    if api(url,'state').get('uiTicks',0)<=baseline:
        raise RuntimeError('HTML перестав відповідати під час запуску')


def native_session(url,directory,smoke=False):
    marker=directory/'window.ready'
    child=launch_native(url,marker)
    try:
        hwnd=wait_window(child,marker,timeout=35)
        foreground(hwnd)
        startup_status(96,'Перевірка стабільності вікна та JavaScript')
        stable_window(child,url,seconds=10)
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
            native_session(url,directory,smoke=True)
            edge_session(url,directory,smoke=True)
        finally:
            shutdown_when_idle(url)
            worker.join(5)
            # Native windowed executable has no stdout; retain evidence outside
            # the extraction dir in the CI workspace for the workflow logs.
            target=os.environ.get('DF_GUI_TEST_LOG')
            if target:
                chunks=[]
                for name in ('gui-smoke.log','window-diagnostic.log','edge-diagnostic.log'):
                    try: chunks.append(name+'\\n'+(directory/name).read_text(encoding='utf-8',errors='replace')[-20000:])
                    except OSError: pass
                Path(target).write_text('\\n'.join(chunks),encoding='utf-8')
''' + s[end:]
s=s.replace("        elif len(sys.argv)==4 and sys.argv[1]=='--window':","        elif sys.argv[1:]==['--gui-test']:\n            gui_smoke_test()\n        elif len(sys.argv)==4 and sys.argv[1]=='--window':",1)
s=s.replace("if len(sys.argv) != 1 and not (len(sys.argv)==4 and sys.argv[1]=='--window'):","if len(sys.argv) != 1 and sys.argv[1:]!=['--gui-test'] and not (len(sys.argv)==4 and sys.argv[1]=='--window'):",1)
# Catch exceptions in the GUI test without presenting a modal dialog on CI.
s=s.replace("        elif len(sys.argv)==1:\n            for line in traceback.format_exc().splitlines():","        elif sys.argv[1:]==['--gui-test']:\n            target=os.environ.get('DF_GUI_TEST_LOG')\n            if target:\n                with open(target,'a',encoding='utf-8') as f: f.write(traceback.format_exc())\n        elif len(sys.argv)==1:\n            for line in traceback.format_exc().splitlines():",1)
p.write_text(s,encoding='utf-8')
replace('native/main_windows.go','(args[0] == "--self-test" || args[0] == "--startup-test")','(args[0] == "--self-test" || args[0] == "--startup-test" || args[0] == "--gui-test")')
replace('native/main_windows.go','os.Args[1] != "--self-test" && os.Args[1] != "--startup-test"','os.Args[1] != "--self-test" && os.Args[1] != "--startup-test" && os.Args[1] != "--gui-test"')
# Execute real GUI smoke after packaging; fail release if it flashes and dies.
replace('build.py', "        subprocess.run([str(exe),'--startup-test'],check=True,timeout=180)", """        subprocess.run([str(exe),'--startup-test'],check=True,timeout=180)
        gui_log=ROOT/'gui-smoke.log'
        try:
            subprocess.run([str(exe),'--gui-test'],check=True,timeout=180,
                           env=dict(os.environ,DF_GUI_TEST_LOG=str(gui_log)))
        finally:
            if gui_log.exists():
                print(gui_log.read_text(encoding='utf-8',errors='replace'))
        print('Packaged WebView2 and Edge visible-window stability checks passed.')""")
replace('test_desktop.py','    def test_window_exit_is_not_success(self):','''    def test_stability_rejects_early_exit(self):
        from unittest.mock import Mock
        child=Mock(pid=123)
        child.poll.return_value=0
        with patch.object(desktop,'api',return_value={'uiTicks':1}):
            with self.assertRaisesRegex(RuntimeError,'код 0'):
                desktop.stable_window(child,'unused',seconds=1)

    def test_window_exit_is_not_success(self):''')
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=5
    v['StringFileInfo'][key]='0.7.5.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.5: supervise renderer lifetime and require real GUI stability.')
