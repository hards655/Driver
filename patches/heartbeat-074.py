"""v0.7.4: confirm UI JavaScript heartbeat without weakening CSP."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding="utf-8")
    if s.count(before)!=1:raise RuntimeError("Unexpected source: "+file+" "+before[:80])
    p.write_text(s.replace(before,after),encoding="utf-8")
replace("server.py", "                with LOCK: return self.send(200,dict(STATE,admin=engine.is_admin(),supported=engine.supported(),os=catalog.default_os() if engine.supported() else ''))", """                with LOCK:
                    # Only a same-origin authenticated browser state poll counts as
                    # UI activity. The Python supervisor's own probes do not count.
                    if self.headers.get('User-Agent','').startswith('Mozilla/'):
                        STATE['uiTicks'] = STATE.get('uiTicks',0)+1
                    return self.send(200,dict(STATE,admin=engine.is_admin(),supported=engine.supported(),os=catalog.default_os() if engine.supported() else ''))""")
replace("desktop.py", """        if not shown.wait(25) or not loaded.wait(25) or end.is_set():
            return
        try:
            title = window.evaluate_js('document.title')
            if not isinstance(title,str) or not title.startswith(TITLE):
                startup_status(92, 'WebView2: отримано неочікувану сторінку')
                return
            # Only after both UI events and real DOM validation, tell the supervisor.
            marker.write_text('ready', encoding='ascii')""", """        if not shown.wait(25) or end.is_set():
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
            marker.write_text('ready', encoding='ascii')""")
replace("desktop.py", "def wait_window(process, marker=None, timeout=25):", "def wait_window(process, marker=None, timeout=25, predicate=None):")
replace("desktop.py", """            if hwnd:
                return hwnd
        time.sleep(.15)""", """            if hwnd and (predicate is None or predicate()):
                return hwnd
        time.sleep(.15)""")
replace("desktop.py", """            child=launch_edge(url,directory)
            try:
                hwnd=wait_window(child,timeout=20)""", """            baseline=api(url,'state').get('uiTicks',0)
            child=launch_edge(url,directory)
            try:
                hwnd=wait_window(child,timeout=20,predicate=lambda:api(url,'state').get('uiTicks',0)>baseline)""")
replace("test_desktop.py","    def test_busy_shutdown_guard(self):", """    def test_browser_heartbeat(self):
        count=desktop.api(self.url,'state').get('uiTicks',0)
        origin=self.url.split('/',3)[0]+'//'+self.url.split('/',3)[2]
        req=Request(self.url+'state',b'{}',{'Origin':origin,'X-DriverFinder':'1','Content-Type':'application/json','User-Agent':'Mozilla/5.0 test'},method='POST')
        with urlopen(req,timeout=3) as response:
            self.assertEqual(response.status,200)
        self.assertEqual(desktop.api(self.url,'state').get('uiTicks',0),count+1)

    def test_busy_shutdown_guard(self):""")
p=root/"native/versioninfo.json"
v=json.loads(p.read_text(encoding="utf-8"))
for key in ("FileVersion","ProductVersion"):
    v["FixedFileInfo"][key]["Patch"]=4
    v["StringFileInfo"][key]="0.7.4.0"
p.write_text(json.dumps(v,indent=2),encoding="utf-8")
print("v0.7.4: confirm authenticated browser heartbeat; CSP and HTML unchanged.")
