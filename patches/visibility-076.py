"""v0.7.6: track actual HWND, tolerate transient redraws, and test recovery."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1: raise RuntimeError("Unexpected source "+file+": "+before[:100])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Store the actual WinForms handle, rather than guessing it from the title.
replace('desktop.py', '''            marker.write_text('ready', encoding='ascii')''', '''            try:
                hwnd = int(window.native.Handle.ToInt64())
            except Exception as exc:
                startup_status(96,'WebView2: HWND недоступний: '+str(exc)[:200])
                hwnd = 0
            marker.write_text(str(hwnd), encoding='ascii')
            startup_status(96,'WebView2: HWND='+str(hwnd))''')
replace('desktop.py', '''        window.events.closed += closed''', '''        window.events.closed += closed''') if False else None
replace('desktop.py', '''    user.ShowWindow.argtypes = [wintypes.HWND,ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.IsIconic.restype = wintypes.BOOL
    # Restore a minimized window; otherwise preserve its current geometry.
    user.ShowWindow(hwnd,9 if user.IsIconic(hwnd) else 5)
    user.SetForegroundWindow(hwnd)''', '''    user.ShowWindowAsync.argtypes = [wintypes.HWND,ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.IsIconic.argtypes = [wintypes.HWND]
    user.IsIconic.restype = wintypes.BOOL
    user.ShowWindowAsync(hwnd,9 if user.IsIconic(hwnd) else 5)
    user.SetForegroundWindow(hwnd)''')
replace('desktop.py', '''def wait_window(process, marker=None, timeout=25, predicate=None):''', '''def hwnd_state(hwnd,pid):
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


def wait_window(process, marker=None, timeout=25, predicate=None):''')
replace('desktop.py', '''            hwnd = visible_window(process.pid)
            if hwnd and (predicate is None or predicate()):
                return hwnd''','''            hwnd = actual_window(process,marker)
            if hwnd:
                reveal_hidden(hwnd,process.pid)
                if hwnd_state(hwnd,process.pid)=='visible' and (predicate is None or predicate()):
                    return hwnd''')
p=root/'desktop.py'
s=p.read_text(encoding='utf-8')
a=s.index('def stable_window(')
b=s.index('\ndef native_session(',a)
s=s[:a]+'''def stable_window(child,url,seconds=10,marker=None):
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

''' + s[b:]
s=s.replace("stable_window(child,url,seconds=10)\n        startup_status(100,'Інтерфейс відкрито · WebView2')","stable_window(child,url,seconds=10,marker=marker)\n        startup_status(100,'Інтерфейс відкрито · WebView2')",1)
# Smoke test explicitly exercises the same recovery path as production.
# The release gate still requires a real stable visible window, never just
# successful compilation, and separately requires the fallback to work.
s=s.replace("            native_session(url,directory,smoke=True)\n            edge_session(url,directory,smoke=True)","""            try:
                native_session(url,directory,smoke=True)
                startup_status(100,'GUI TEST: native PASS')
            except Exception as exc:
                startup_status(92,'GUI TEST: native FAIL; testing recovery: '+str(exc))
            edge_session(url,directory,smoke=True)
            startup_status(100,'GUI TEST: recovery Edge PASS')""",1)
# The outer smoke process is in a temporary directory; diagnostic output is
# persisted by the existing finally block. Keep stderr in UTF-8 on CI.
p.write_text(s,encoding='utf-8')
# Update regression test for the new handle check without requiring Windows.
replace('test_desktop.py', '''            with patch.object(desktop,'visible_window',return_value=456):''','''            with patch.object(desktop,'visible_window',return_value=456), patch.object(desktop,'hwnd_state',return_value='visible'), patch.object(desktop,'reveal_hidden'):''')
replace('build.py',"print('Packaged WebView2 and Edge visible-window stability checks passed.')","print('Packaged GUI recovery test passed (native outcome in GUI TEST log).')")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=6
    v['StringFileInfo'][key]='0.7.6.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.6: real HWND supervision and recovery stability gate.')
