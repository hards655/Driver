"""Apply the v0.7.1 startup hotfix to the checked-in v0.7.0 source archive."""
from pathlib import Path
import json
import sys

root = Path(sys.argv[1])
def replace(file, before, after):
    p = root / file
    s = p.read_text(encoding="utf-8")
    if s.count(before) != 1:
        raise RuntimeError(f"Unexpected source in {file}: {before[:80]}")
    p.write_text(s.replace(before, after), encoding="utf-8")

# The smoke test must wait for its child launcher, which is a second copy
# of the same EXE. Otherwise Windows still locks the executable during cleanup.
replace("desktop.py", """def startup_test():
    with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
        url = connect_backend(Path(td) / 'ready.json', force_direct=True)
        api(url, 'shutdown')
""", """def startup_test():
    with tempfile.TemporaryDirectory(prefix='driverfinder-') as td:
        ready = Path(td) / 'ready.json'
        process = spawn_backend(ready, force_direct=True)
        url = None
        try:
            url = read_ready(ready, process)
            state = api(url, 'state')
            if 'busy' not in state:
                raise RuntimeError('Invalid backend state')
        finally:
            if url is not None:
                api(url, 'shutdown')
            code = process.wait(timeout=45)
            if code:
                raise RuntimeError(f'Backend smoke test exit code {code}')
""")
# A transient antivirus/file-system lock after a successful build is not
# a compilation failure. Actual subprocess/test failures still propagate.
replace("build.py", "tempfile.TemporaryDirectory(prefix='df-build-')", "tempfile.TemporaryDirectory(prefix='df-build-', ignore_cleanup_errors=True)")
# Distinguish an exited backend from a slow backend. If an elevated backend
# has already exited before creating its rendezvous file, allow read-only mode.
replace("desktop.py", "def read_ready(ready, process=None, timeout=90):", """class BackendExited(RuntimeError):
    pass


def read_ready(ready, process=None, timeout=90):""")
replace("desktop.py", "raise RuntimeError(f'Системний модуль завершився до запуску (код {code}).')", "raise BackendExited(f'Системний модуль завершився до запуску (код {code}).')")
replace("desktop.py", """    finally:
        if isinstance(process, ElevatedProcess):
            process.close()


def startup_test():""", """    except BackendExited as exc:
        if force_direct or not isinstance(process, ElevatedProcess) or ready.exists():
            raise
        startup_status(70, str(exc) + ' · запуск без прав адміністратора')
        # Only fall back after the elevated process has actually exited.
        fallback = spawn_backend(ready, force_direct=True)
        url = read_ready(ready, fallback)
        if 'busy' not in api(url, 'state'):
            raise RuntimeError('Локальний модуль повернув некоректну відповідь.')
        startup_status(78, 'Режим сканування: встановлення потребує прав адміністратора')
        return url
    finally:
        if isinstance(process, ElevatedProcess):
            process.close()


def startup_test():""")
# Preserve the non-elevated browser boundary. Clarify the launcher error.
replace("native/main_windows.go", "Запустіть програму звичайним подвійним кліком, не від адміністратора. Права запитуються окремо для системного модуля.", "Головне вікно має працювати без прав адміністратора. Закрийте програму та відкрийте EXE звичайним подвійним кліком. Підтвердьте UAC для системного модуля, коли він з'явиться.")
# Redirect actual GUI Python exceptions to the per-session startup log.
# Backend error dialogs remain independent of the unprivileged log path.
replace("desktop.py", "        startup_status(0, 'Помилка: ' + str(e))", """        startup_status(0, 'Помилка: ' + str(e))
        if len(sys.argv) == 1:
            for line in traceback.format_exc().splitlines():
                startup_status(0, line)""")
# Remove obsolete instructions to elevate a .cmd file.
replace("server.py", "Запустіть Start.cmd з правами адміністратора", "Потрібні права системного модуля. Перезапустіть EXE звичайним кліком і підтвердьте UAC.")
# Regression test: shutdown waits until the wrapper process really exits.
replace("test_desktop.py", "    def test_timeout_is_reported(self):", """    def test_startup_waits_for_child_exit(self):
        from unittest.mock import Mock
        child = Mock()
        child.wait.return_value = 0
        url = 'http://127.0.0.1:1234/' + 'a' * 43 + '/'
        with patch.object(desktop, 'spawn_backend', return_value=child), patch.object(desktop, 'read_ready', return_value=url), patch.object(desktop, 'api', side_effect=[{'busy':False}, {'ok':True}]) as api:
            desktop.startup_test()
        child.wait.assert_called_once_with(timeout=45)
        self.assertEqual(api.call_args_list[-1].args, (url, 'shutdown'))

    def test_timeout_is_reported(self):""")
p = root / "native/versioninfo.json"
v = json.loads(p.read_text(encoding="utf-8"))
for key in ("FileVersion", "ProductVersion"):
    v["FixedFileInfo"][key]["Patch"] = 1
    v["StringFileInfo"][key] = "0.7.1.0"
p.write_text(json.dumps(v, indent=2), encoding="utf-8")
print("Applied v0.7.1 startup hotfix; main HTML unchanged.")
