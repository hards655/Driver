"""v0.7.14 Turbo: bounded concurrent lookup, parallel Windows Update and verified batch updates."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

(root/'turbo.py').write_text(r'''"""Bounded read-only public catalog prefetch. No challenge or browser automation."""
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
import threading,time
import catalog

class Prefetch:
    def __init__(self,stop,workers=3,interval=.8):
        self.stop=stop
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='catalog')
        self.workers=workers;self.interval=interval
        self.lock=threading.Lock();self.slots=threading.BoundedSemaphore(workers)
        self.pending={};self.code=0;self.next_start=0
    def __enter__(self):return self
    def __exit__(self,*args):
        self.pool.shutdown(wait=True,cancel_futures=True)
    def _read(self,url):
        with self.slots:
            return self._limited_read(url)
    def _limited_read(self,url):
        # Share the original minimum request interval across workers. Only
        # overlap response latency; never evade a rate or access restriction.
        with self.lock:
            while True:
                if self.stop():raise catalog.BrowserUnavailable('Пошук зупинено')
                if self.code:raise HTTPError(url,self.code,'Catalog restricted',{},None)
                delay=self.next_start-time.monotonic()
                if delay<=0:break
                time.sleep(min(delay,.1))
            self.next_start=time.monotonic()+self.interval
        try:
            with catalog.request(url) as response:
                raw=response.read(8*1024*1024+1)
                if len(raw)>8*1024*1024:raise ValueError('Завелика відповідь каталогу')
                return raw.decode(response.headers.get_content_charset() or 'utf-8',errors='replace')
        except HTTPError as e:
            if e.code in (403,429):
                with self.lock:
                    if self.code!=429:self.code=e.code
            raise
    def prime(self,urls):
        # Only a small rolling window, not a queue of all hardware IDs.
        if self.stop() or self.code:return
        for url in dict.fromkeys(urls):
            if self.code or self.stop() or len(self.pending)>=self.workers:break
            if url not in self.pending:self.pending[url]=self.pool.submit(self._read,url)
    def read(self,url):
        if self.stop():raise catalog.BrowserUnavailable('Пошук зупинено')
        if self.code==429:raise HTTPError(url,429,'Rate limited',{},None)
        f=self.pending.pop(url,None)
        if f is not None:return f.result()
        return self._read(url)
    def guard(self,url):
        if self.code==429:raise HTTPError(url,429,'Rate limited',{},None)
    def devices(self,devices,lookup_ids,target,cache):
        for i,d in enumerate(devices):
            if self.stop():return
            ahead=[]
            for item in devices[i:i+self.workers]:
                ids=lookup_ids(item)
                if ids:
                    u=catalog.catalog_url(ids[0],target)
                    if u not in cache:ahead.append(u)
            # Drop irrelevant prefetch results to bound retained HTML.
            for u in list(self.pending):
                if u not in ahead:
                    f=self.pending[u]
                    if f.done() or f.cancel():self.pending.pop(u,None)
            self.prime(ahead)
            yield d
''',encoding='utf-8')
replace('server.py','import tempfile\n','import tempfile\nimport turbo as turbo_scan\nfrom concurrent.futures import ThreadPoolExecutor\n')
replace('server.py','def browser_reader():','def browser_reader(direct_read=None,guard=None):')
replace('server.py',"""        if STOP.is_set():raise catalog.BrowserUnavailable('Пошук зупинено')
        if use_browser:return browser_page(url,False)
        try:
            with catalog.request(url) as resp:""","""        if STOP.is_set():raise catalog.BrowserUnavailable('Пошук зупинено')
        if guard:guard(url)
        if use_browser:return browser_page(url,False)
        try:
            if direct_read:return direct_read(url)
            with catalog.request(url) as resp:""")
replace('server.py',"            if e.code!=403:raise\n            log('DriverFinder:","            if e.code!=403:raise\n            if guard:guard(url)\n            log('DriverFinder:")
replace('server.py','def scan(use_dp):','def scan(use_dp,turbo=False):')
replace('server.py',"""        scan_with_versions(use_dp,probe)

def scan_with_versions(use_dp,probe):""","""        if turbo:
            with turbo_scan.Prefetch(STOP.is_set) as prefetch, ThreadPoolExecutor(max_workers=1,thread_name_prefix='windows-update') as pool:
                scan_with_versions(use_dp,probe,prefetch,pool)
        else:scan_with_versions(use_dp,probe)

def scan_with_versions(use_dp,probe,prefetch=None,wu_pool=None):""")
replace('server.py',"""    change(devices=devices,scanTotal=len(devices)); log(f'Windows: {len(devices)} пристроїв')
    local_count=0""","""    change(devices=devices,scanTotal=len(devices),turbo=bool(prefetch)); log(f'Windows: {len(devices)} пристроїв')
    wu_future=wu_pool.submit(engine.ps,'scan') if wu_pool and not STOP.is_set() else None
    if wu_future:log('TURBO: Windows Update запущено паралельно з пошуком')
    local_count=0""")
replace('server.py',"""        reader=browser_reader() if BROWSER_ENABLED else None
        change(scanStatus='running',phase='DriverFinder · 0 із '+str(len(devices))+' пристроїв',percent=0)
        import re
        for d in sorted(devices,key=lookup_order):""","""        reader=browser_reader(prefetch.read,prefetch.guard) if prefetch and BROWSER_ENABLED else prefetch.read if prefetch else browser_reader() if BROWSER_ENABLED else None
        change(scanStatus='running',phase='DriverFinder · 0 із '+str(len(devices))+' пристроїв',percent=0)
        import re
        ordered=sorted(devices,key=lookup_order)
        if prefetch:
            log('TURBO: до 3 паралельних запитів; обмеження частоти та ручна перевірка збережені')
            ordered=prefetch.devices(ordered,lambda d:[] if inbox_device(d) else device_lookup_ids(d),target,cache)
        for d in ordered:""")
# In Turbo mode do not download hundreds of MB during inventory. Metadata
# cards and buttons are available as soon as results arrive. Manual single
# or bulk verification performs the exact same INF eligibility checks.
replace('server.py',"""                    else:
                        change(phase='Перевірка версії INF · '+name,detail=None)
                        files,note=probe.files(url)""","""                    elif prefetch:
                        note='TURBO: пакет знайдено; версію INF перевіримо під час завантаження'
                    else:
                        change(phase='Перевірка версії INF · '+name,detail=None)
                        files,note=probe.files(url)""")
replace('server.py',"""            r=engine.ps('scan');rows=r.get('rows',[]);change(wuCount=len(rows));log(f'Windows Update: {len(rows)} пакетів')""","""            r=wu_future.result() if wu_future is not None else engine.ps('scan')
            rows=r.get('rows',[]);change(wuCount=len(rows));log(f'Windows Update: {len(rows)} пакетів')""")
# Use a shared, bounded download budget during a confirmed batch. Per-row
# check is still read-only; install revalidates fresh hardware, INF and CAT.
replace('server.py','def check_package(key):','def check_package(key,shared_probe=None,finish=True):')
replace('server.py',"""        with tempfile.TemporaryDirectory(prefix='driverfinder-check-',ignore_cleanup_errors=True) as td:
            probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=256*1024**2,max_download=256*1024**2)
            files,note=probe.files(private['url'])
            result=None
            if not note:result,note=driver_status.choose(device,files)""","""        def inspect(probe):
            files,note=probe.files(private['url'])
            result=None
            if not note:result,note=driver_status.choose(device,files)
            return result,note
        if shared_probe is not None:
            result,note=inspect(shared_probe)
        else:
            with tempfile.TemporaryDirectory(prefix='driverfinder-check-',ignore_cleanup_errors=True) as td:
                probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=256*1024**2,max_download=256*1024**2)
                result,note=inspect(probe)""")
replace('server.py',"""    finally:change(phase='Перевірку пакета завершено',percent=100,detail=None)

def install(keys,allow_without):""","""    finally:
        if finish:change(phase='Перевірку пакета завершено',percent=100,detail=None)

def verify_batch(keys):
    with tempfile.TemporaryDirectory(prefix='driverfinder-batch-',ignore_cleanup_errors=True) as td:
        probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=256*1024**2,max_download=512*1024**2)
        for i,key in enumerate(keys):
            if STOP.is_set():break
            with LOCK:
                row=next((r for r in STATE['rows'] if r['key']==key),None)
                can_check=bool(row and row.get('canCheck') and row['status']=='review' and PRIVATE.get(key,{}).get('source')=='dp')
            if can_check:check_package(key,probe,False)
            change(percent=round(100*(i+1)/max(1,len(keys))),detail=None)

def update_all_verified(keys,allow_without):
    verify_batch(keys)
    if STOP.is_set():
        change(phase='Оновлення зупинено до встановлення')
        return
    with LOCK:
        ready=[r['key'] for r in STATE['rows'] if r['key'] in keys and r.get('allowed') and r['status']=='ready']
    if not ready:
        change(phase='Немає підтверджених оновлень',percent=100,detail=None)
        return
    install(ready,allow_without)

def install(keys,allow_without):""")
replace('server.py',"if action=='scan':start('scan',scan,data.get('dp') is True)","if action=='scan':start('scan',scan,data.get('dp') is True,data.get('turbo') is True)")
replace('server.py',"""                elif action=='install':
                    keys=data.get('keys');available=""","""                elif action in ('verify-batch','update-all'):
                    keys=data.get('keys')
                    available={r['key'] for r in STATE['rows'] if (r.get('allowed') and r['status']=='ready') or (r.get('canCheck') and r['status']=='review' and PRIVATE.get(r['key'],{}).get('source')=='dp')}
                    if not STATE['scanned'] or not isinstance(keys,list) or not keys or len(keys)!=len(set(keys)) or not set(keys)<=available or data.get('confirmed') is not True:raise ValueError('Потрібне підтвердження пакетів')
                    if action=='update-all':
                        if not engine.is_admin():raise ValueError('Потрібні права адміністратора')
                        start('install',update_all_verified,keys,data.get('withoutRestore') is True)
                    else:start('check',verify_batch,keys)
                elif action=='install':
                    keys=data.get('keys');available=""")
# Prefer an early visible row with buttons, but don't permit installation
# while the inventory changes. Maintain original confirmation modal.
replace('DriverFinderByFilonenko.html','<span class="smalltext">Windows Update · автоматичний підбір</span>','<label class="check"><input type="checkbox" id="turbo" checked> ⚡ TURBO</label><span class="smalltext">Windows Update · автоматичний підбір</span>')
replace('DriverFinderByFilonenko.html','<button class="secondary" id="selected" disabled>Встановити вибрані</button>','<button class="secondary" id="selected" disabled>Встановити вибрані</button><button class="secondary" id="verifyAll" disabled>Перевірити всі пакети</button>')
replace('DriverFinderByFilonenko.html',"function controls(){let e=eligible(),sel=e.filter(r=>picked.has(r.key));","function checkable(){return state.rows.filter(r=>r.canCheck&&r.status==='review')}function allCandidates(){return [...eligible(),...checkable()]}let batchInstall=false;function controls(){let e=eligible(),sel=e.filter(r=>picked.has(r.key));")
replace('DriverFinderByFilonenko.html'," $('scan').disabled=!connected||!state.supported||busy;$('dp').disabled=busy;$('update').disabled=busy||!connected||!state.admin||!state.scanned||!e.length;"," $('scan').disabled=!connected||!state.supported||busy;$('dp').disabled=busy;$('turbo').disabled=busy;$('update').disabled=busy||!connected||!state.admin||!state.scanned||!allCandidates().length;$('verifyAll').disabled=busy||!connected||!state.scanned||!checkable().length;")
replace('DriverFinderByFilonenko.html',"command('scan',{dp:$('dp').checked})","command('scan',{dp:$('dp').checked,turbo:$('turbo').checked})")
replace('DriverFinderByFilonenko.html',"function confirmInstall(rows){pending=rows.map(r=>r.key);text('confirmText',", "function confirmInstall(rows,batch=false){batchInstall=batch;pending=rows.map(r=>r.key);text('confirmText',")
replace('DriverFinderByFilonenko.html',"""Кандидати DriverFinder перевірятимуться перед встановленням; неоднозначні будуть пропущені.""","""Знайдені пакети спочатку перевіряються за INF; встановлюються тільки підтверджені оновлення. Неоднозначні будуть пропущені.""")
replace('DriverFinderByFilonenko.html',"$('update').onclick=()=>confirmInstall(eligible());","$('update').onclick=()=>confirmInstall(allCandidates(),true);$('verifyAll').onclick=()=>{if(confirm('Завантажити знайдені ZIP лише для перевірки версій (до 512 МБ)? Драйвери не встановлюватимуться.'))command('verify-batch',{keys:checkable().map(r=>r.key),confirmed:true})};")
replace('DriverFinderByFilonenko.html',"command('install',{keys:pending,confirmed:true,withoutRestore:$('withoutRestore').checked})","command(batchInstall?'update-all':'install',{keys:pending,confirmed:true,withoutRestore:$('withoutRestore').checked})")
replace('DriverFinderByFilonenko.html','Версія 0.7.13 · Windows x64','Версія 0.7.14 TURBO · Windows x64')
(root/'test_turbo.py').write_text(r'''import threading,time,unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog,server,turbo

class Response:
    class Headers:
        def get_content_charset(self):return 'utf-8'
    headers=Headers()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return b'page'

class TurboTests(unittest.TestCase):
    def test_overlapping_and_dedup(self):
        gate=threading.Barrier(3,timeout=3)
        calls=[]
        def request(url):
            calls.append(url);gate.wait();return Response()
        with patch.object(catalog,'request',side_effect=request):
            with turbo.Prefetch(lambda:False,interval=0) as p:
                p.prime(['a','a','b','c'])
                self.assertEqual([p.read(x) for x in ('a','b','c')],['page']*3)
        self.assertCountEqual(calls,['a','b','c'])
    def test_rate_limit_stops_new_network(self):
        with patch.object(catalog,'request',side_effect=HTTPError('a',429,'limited',{},None)) as request:
            with turbo.Prefetch(lambda:False,interval=0) as p:
                with self.assertRaises(HTTPError):p.read('a')
                p.prime(['b','c'])
                with self.assertRaises(HTTPError):p.read('b')
                self.assertEqual(request.call_count,1)
    def test_forbidden_stops_direct_prefetch(self):
        with patch.object(catalog,'request',side_effect=HTTPError('a',403,'blocked',{},None)) as request:
            with turbo.Prefetch(lambda:False,interval=0) as p:
                with self.assertRaises(HTTPError):p.read('a')
                p.prime(['b'])
                with self.assertRaises(HTTPError):p.read('b')
                self.assertEqual(request.call_count,1)
    def test_batch_only_installs_verified(self):
        server.STOP.clear()
        server.change(rows=[{'key':'yes','allowed':True,'status':'ready'},{'key':'no','allowed':False,'status':'review'}])
        with patch.object(server,'verify_batch'),patch.object(server,'install') as install:
            server.update_all_verified(['yes','no'],False)
            install.assert_called_once_with(['yes'],False)
''',encoding='utf-8')
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=14
    v['StringFileInfo'][key]='0.7.14.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.14 TURBO: bounded parallel prefetch, parallel WU, explicit verification and safe batch installation.')
