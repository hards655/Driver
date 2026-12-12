"""v0.7.2: replace cross-UAC ready-file handoff with loopback rendezvous."""
from pathlib import Path
import json
import sys

root = Path(sys.argv[1])
def replace(file, before, after):
    p = root / file
    s = p.read_text(encoding="utf-8")
    if s.count(before) != 1:
        raise RuntimeError(f"Unexpected source in {file}: {before[:100]}")
    p.write_text(s.replace(before, after), encoding="utf-8")

replace("desktop.py", "import json\n", "import json\nimport secrets\nimport queue\nimport socketserver\n")
replace("desktop.py", "from urllib.request import Request, build_opener, ProxyHandler", "from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler")
replace("desktop.py", "from http.server import ThreadingHTTPServer", "from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler")
replace("desktop.py", "def backend(ready_path):", '''class LoopbackServer(ThreadingHTTPServer):
    def server_bind(self):
        # Base HTTPServer performs reverse DNS during bind. Avoid it entirely.
        socketserver.TCPServer.server_bind(self)
        self.server_name = '127.0.0.1'
        self.server_port = self.server_address[1]


def valid_loopback(url):
    return isinstance(url, str) and bool(re.fullmatch(
        r'http://127\\.0\\.0\\.1:[0-9]{1,5}/[A-Za-z0-9_-]{43}/', url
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
'''.rstrip())
# Remove old first half of backend implementation (the watchdog remains).
replace("desktop.py", '''    ready = Path(ready_path)
    # This one-time rendezvous file is created by the UI in a random temp directory.
    if ready.name != 'ready.json' or not ready.parent.name.startswith('driverfinder-') or not ready.parent.is_dir():
        raise ValueError('Invalid startup session')
    server.BROWSER_ENABLED = True
    with ThreadingHTTPServer(('127.0.0.1', 0), DesktopHandler) as httpd:
        httpd.last_seen = time.monotonic()
        httpd.closing = False
        url = f'http://127.0.0.1:{httpd.server_port}/{server.TOKEN}/'
        with ready.open('x', encoding='utf-8') as out:
            json.dump({'url': url}, out)
''', "")
replace("desktop.py", "            startup_status(63, f'UAC не підтверджено (код {error}); режим сканування')", "            startup_status(63, f'UAC не підтверджено (код {error}); режим сканування')\n            return None")
p = root / "desktop.py"
s = p.read_text(encoding="utf-8")
start = s.index("def connect_backend(")
end = s.index("\ndef api(", start)
s = s[:start] + '''def connect_backend(ready, force_direct=False):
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

''' + s[end:]
p.write_text(s, encoding="utf-8")
replace("desktop.py", "            backend(sys.argv[2])", """            if not valid_loopback(sys.argv[2]):
                raise ValueError('Invalid local startup endpoint')
            backend(callback=sys.argv[2])""")
replace("desktop.py", """        startup_status(0, 'Помилка: ' + str(e))
        if sys.argv[1:] not in (['--self-test'], ['--startup-test']):
            message(str(e), True)""", """        startup_status(0, 'Помилка: ' + str(e))
        if len(sys.argv)==3 and sys.argv[1]=='--backend':
            # A hidden modal dialog in an elevated child can block the whole GUI.
            try:
                report_startup(sys.argv[2], 'error', message=type(e).__name__ + ': ' + str(e)[:400])
            except Exception:
                pass
        elif len(sys.argv)==1:
            for line in traceback.format_exc().splitlines():
                startup_status(0, line)
            message(str(e), True)""")
replace("build.py", "tempfile.TemporaryDirectory(prefix='df-build-')", "tempfile.TemporaryDirectory(prefix='df-build-', ignore_cleanup_errors=True)")
replace("server.py", "Запустіть Start.cmd з правами адміністратора", "Перезапустіть EXE звичайним кліком і підтвердьте UAC.")
# Record native launch stages across UAC. No writes to an arbitrary user log path.
replace("native/main_windows.go", '"encoding/hex"', '"encoding/hex"\n "encoding/json"\n "net/http"\n "regexp"\n "bytes"')
replace("native/main_windows.go", "func run() error {", '''var callbackPattern = regexp.MustCompile("^http://127[.]0[.]0[.]1:[0-9]{1,5}/[A-Za-z0-9_-]{43}/$")
func reportBackend(event, message string) {
    if len(os.Args) != 3 || os.Args[1] != "--backend" || !callbackPattern.MatchString(os.Args[2]) {
        return
    }
    data, _ := json.Marshal(map[string]string{"event":event,"message":message})
    client := &http.Client{Timeout:2*time.Second, Transport:&http.Transport{Proxy:nil}, CheckRedirect:func(*http.Request,[]*http.Request) error {return http.ErrUseLastResponse}}
    response, err := client.Post(os.Args[2],"application/json",bytes.NewReader(data))
    if err == nil { response.Body.Close() }
}

func run() error {''')
replace("native/main_windows.go", "if elevated {\n\t\tdir, err = protectedTemp()", "if elevated {\n        reportBackend(\"phase\", \"UAC: створення захищеної робочої папки\")\n\t\tdir, err = protectedTemp()")
replace("native/main_windows.go", "\tif err = unpack(payload, dir);", '\tif backend { reportBackend("phase", "Розпакування системних компонентів") }\n\tif err = unpack(payload, dir);')
replace("native/main_windows.go", "\tif err = cmd.Start();", '\tif backend { reportBackend("phase", "Запуск внутрішнього EXE") }\n\tif err = cmd.Start();')
replace("native/main_windows.go", '''			if os.Args[1] != "--self-test" && os.Args[1] != "--startup-test" {
				box(err.Error())
			}''', '''            if os.Args[1] == "--backend" {
                reportBackend("error", err.Error())
            } else if os.Args[1] != "--self-test" && os.Args[1] != "--startup-test" {
                box(err.Error())
            }''')
# The same Python lines were logged twice by Python and the native splash.
replace("native/splash_windows.go", "stage(n, strings.TrimSpace(parts[1]))", '''startup.Lock()
    startup.percent = n
    startup.stage = strings.TrimSpace(parts[1])
    startup.lines = append(startup.lines, time.Now().Format("15:04:05")+"  "+startup.stage)
    if len(startup.lines)>3 { startup.lines = startup.lines[len(startup.lines)-3:] }
    startup.Unlock()''')
replace("test_desktop.py", "    def test_timeout_is_reported(self):", '''    def test_loopback_handshake(self):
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

    def test_timeout_is_reported(self):''')
p = root / "native/versioninfo.json"
v = json.loads(p.read_text(encoding="utf-8"))
for key in ("FileVersion","ProductVersion"):
    v["FixedFileInfo"][key]["Patch"] = 2
    v["StringFileInfo"][key] = "0.7.2.0"
p.write_text(json.dumps(v, indent=2), encoding="utf-8")
print("Applied v0.7.2 authenticated loopback startup and bounded fallback.")
