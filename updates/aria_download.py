"""Run the bundled aria2 client through a per-transfer, URL-restricted relay."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading
from urllib.error import HTTPError, URLError

CLIENT = Path(__file__).resolve().with_name('aria2c.exe')


def download(dest, opener, maximum, validate, progress):
    dest = Path(dest)
    if dest.exists():
        raise FileExistsError(dest)
    route = '/' + secrets.token_hex(32)
    issues = []
    complete = threading.Event()

    class Relay(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != route:
                self.send_error(404)
                return
            started = False
            try:
                headers = {}
                offset = 0
                requested = self.headers.get('Range')
                if requested:
                    match = re.fullmatch(r'bytes=(\d+)-(\d*)', requested)
                    if not match:
                        self.send_error(416)
                        return
                    offset = int(match[1])
                    headers['Range'] = requested
                with opener(headers) as response:
                    status = response.status
                    size = int(response.headers.get('Content-Length') or 0)
                    total = size
                    if status == 206:
                        segment = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)', response.headers.get('Content-Range', ''))
                        if not segment or int(segment[1]) != offset:
                            raise ValueError('Некоректний діапазон відповіді')
                        total = int(segment[3])
                    elif status == 200:
                        offset = 0
                    else:
                        raise ValueError(f'Неочікуваний HTTP {status}')
                    if total > maximum:
                        raise ValueError('Пакет перевищує ліміт розміру')
                    self.send_response(status)
                    for key in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
                        if key in response.headers:
                            self.send_header(key, response.headers[key])
                    self.end_headers()
                    started = True
                    count = offset
                    while chunk := response.read(256 * 1024):
                        count += len(chunk)
                        if count > maximum:
                            raise ValueError('Пакет перевищує ліміт розміру')
                        self.wfile.write(chunk)
                        progress(count, total)
                    if size and count-offset != size:
                        raise OSError('Неповне завантаження')
                    complete.set()
            except Exception as error:
                issues.append(str(error))
                if not started:
                    status = error.code if isinstance(error, HTTPError) else 503 if isinstance(error, (OSError, URLError)) else 400
                    self.send_error(status)

    with tempfile.TemporaryDirectory(dir=dest.parent) as folder, ThreadingHTTPServer(('127.0.0.1', 0), Relay) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            args = [str(CLIENT), '--no-conf', '--all-proxy=', '--no-proxy=127.0.0.1',
                    '--disable-ipv6=true', '--enable-rpc=false', '--follow-torrent=false',
                    '--follow-metalink=false', '--max-tries=3', '--retry-wait=1', '--timeout=45',
                    '--split=1', '--continue=true', '--file-allocation=none', '--auto-file-renaming=false',
                    '--dir=' + folder, '--out=package', f'http://127.0.0.1:{server.server_port}{route}']
            result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        finally:
            server.shutdown()
            thread.join()
        package = Path(folder) / 'package'
        if result.returncode or not complete.is_set() or not package.is_file():
            reason = issues[-1] if issues else f'код {result.returncode}'
            raise RuntimeError('aria2: ' + reason)
        if package.stat().st_size > maximum or not validate(package):
            raise ValueError('Пакет пошкоджено або формат не відповідає очікуваному')
        if dest.exists():
            raise FileExistsError(dest)
        package.rename(dest)
