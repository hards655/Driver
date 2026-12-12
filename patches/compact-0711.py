"""v0.7.11: compact-first search and explicit opt-in before opening the external catalog."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

replace('catalog.py',r'''        add(value)
        # These are search aliases only. Never substitute them for the real
        # Windows HardwareIDs used by the INF validator or installer.
        pci=re.fullmatch(r'(PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if pci:
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
            add(pci.group(1))''',r'''        # Search the public catalog by the common PCI ID first. More specific
        # aliases are fallbacks; actual Windows IDs remain unchanged for INF checks.
        pci=re.fullmatch(r'(PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if pci:
            add(pci.group(1))
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
        add(value)''')
# HTTP 403 does not prove that the website will show a CAPTCHA. Do not
# launch a browser automatically. Keep the initial approval and actual
# challenge handling unchanged, and allow the user to skip the catalog.
replace('server.py',"'verify':verify,'approved':0,'view':'loading'}","'verify':verify,'approved':0,'view':'permission' if verify else 'loading','openRequested':not verify}")
replace('server.py',"phase='DriverFinder · підтвердьте перевірку у вікні каталогу' if verify else 'DriverFinder · завантаження каталогу'","phase='DriverFinder · сайт обмежив доступ (HTTP 403)' if verify else 'DriverFinder · завантаження каталогу'")
replace('server.py',"'DriverFinder: HTTP 403 — відкриваємо оригінальну сторінку перевірки'","'DriverFinder: HTTP 403 — очікуємо рішення користувача щодо відкриття каталогу'")
replace('server.py',"if action in ('browser-approve','browser-wait','browser-result','browser-view'):","if action in ('browser-approve','browser-wait','browser-result','browser-view','browser-open'):")
replace('server.py',"""                    if action=='browser-approve':
                        if not task['verify']:raise ValueError('Перевірка не очікується')
                        change(browserTask=dict(task,approved=task['approved']+1))""","""                    if action=='browser-open':
                        if not task['verify'] or task['openRequested']:raise ValueError('Відкриття каталогу не очікується')
                        change(browserTask=dict(task,openRequested=True,view='loading'),phase='DriverFinder · відкриття каталогу за підтвердженням')
                    elif action=='browser-approve':
                        if not task['verify'] or not task['openRequested']:raise ValueError('Спочатку відкрийте каталог')
                        change(browserTask=dict(task,approved=task['approved']+1))""")
replace('server.py',"if task['verify'] and not task['approved']:raise ValueError('Потрібне ручне підтвердження')","if task['verify'] and (not task['openRequested'] or not task['approved']):raise ValueError('Потрібне ручне підтвердження')")
replace('desktop.py',"""                if task['id']!=task_id:
                    task_id=task['id'];approved=0;waiting=task['verify'];navigated=False;reported=None""","""                if task['verify'] and not task.get('openRequested',False):
                    # Initial 403: stay in the main UI until the visitor chooses
                    # to open the real site. Do not manufacture a CAPTCHA.
                    continue
                if task['id']!=task_id:
                    task_id=task['id'];approved=0;waiting=task['verify'];navigated=False;reported=None""")
replace('DriverFinderByFilonenko.html',"""let v=state.browserTask.view;text('verifyTitle',""","""let v=state.browserTask.view;let needsOpen=!state.browserTask.openRequested;text('verifyGo',needsOpen?'Відкрити каталог':'Продовжити');text('verifyTitle',needsOpen?'Каталог обмежив доступ (HTTP 403)':""")
replace('DriverFinderByFilonenko.html',"""text('verifyText',v==='not_found'?""","""text('verifyText',needsOpen?'Зовнішній каталог обмежив прямий запит. Відкрийте справжню сторінку сайту лише за бажанням або пропустіть зовнішній каталог. Windows Update залишиться доступним.':v==='not_found'?""")
replace('DriverFinderByFilonenko.html',"""$('verifyGo').onclick=()=>{if(state.browserTask)command('browser-approve',{id:state.browserTask.id})};$('verifyStop').onclick=()=>command('stop',{});""","""$('verifyGo').onclick=()=>{if(state.browserTask)command(state.browserTask.openRequested?'browser-approve':'browser-open',{id:state.browserTask.id})};$('verifyStop').onclick=()=>{if(state.browserTask)command('browser-result',{id:state.browserTask.id,status:'error',message:'Користувач пропустив зовнішній каталог'})};""")
replace('DriverFinderByFilonenko.html','id="verifyStop">Скасувати пошук','id="verifyStop">Пропустити каталог')
replace('DriverFinderByFilonenko.html','Версія 0.7.10 · Windows x64','Версія 0.7.11 · Windows x64')
# Adjust the earlier regression fixture for the new order.
replace('test_engine.py',r'''self.assertEqual(server.device_lookup_ids(d),[r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025',r'PCI\VEN_10EC&DEV_8168'])''',r'''self.assertEqual(server.device_lookup_ids(d),[r'PCI\VEN_10EC&DEV_8168',r'PCI\VEN_10EC&DEV_8168&SUBSYS_80001025'])''')
p=root/'test_lookup_fallback.py'
s=p.read_text(encoding='utf-8').replace('[FULL,NO_REV,BASE])','[BASE,NO_REV,FULL])').replace('if hwid!=BASE:','if hwid!=FULL:').replace('rows,[(BASE,catalog.catalog_url(BASE,OS),ZIP)]','rows,[(FULL,catalog.catalog_url(FULL,OS),ZIP)]').replace('for x in (FULL,NO_REV,BASE)])','for x in (BASE,NO_REV,FULL)])')
s=s.replace('    def test_rate_limit_stops_alias_search(self):',r'''    def test_short_id_success_never_queries_full_id(self):
        calls=[]
        def page(url):
            calls.append(url)
            return '<h1>'+BASE.replace('&','&amp;')+'</h1><a href="'+ZIP+'">Download ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([FULL],OS,page_reader=page)
        self.assertEqual(calls,[catalog.catalog_url(BASE,OS)])
        self.assertEqual(rows,[(BASE,catalog.catalog_url(BASE,OS),ZIP)])
        self.assertEqual(note,'')
    def test_rate_limit_stops_alias_search(self):''')
p.write_text(s,encoding='utf-8')
replace('test_browserflow.py',"""                self.assertTrue(task['verify']);self.assertTrue(worker.is_alive())""","""                self.assertTrue(task['verify']);self.assertTrue(worker.is_alive())
                self.assertFalse(task['openRequested'])
                self.assertEqual(task['view'],'permission')
                with self.assertRaises(HTTPError):desktop.api(local,'browser-approve',{'id':task['id']})
                desktop.api(local,'browser-open',{'id':task['id']})
                self.assertTrue(desktop.api(local,'state')['browserTask']['openRequested'])""")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=11
    v['StringFileInfo'][key]='0.7.11.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.11: compact-first PCI lookup, no automatic initial HTTP 403 popup.')
