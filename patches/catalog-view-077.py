"""v0.7.7: distinguish real verification from a normal no-result catalog page."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:100])
    p.write_text(s.replace(before,after),encoding='utf-8')
# Keep the existing manual approval guard. Never solve, manufacture, or bypass
# a challenge. Display only a classification of the actual visible page.
p=root/'browserflow.py'
s=p.read_text(encoding='utf-8')
s+='''
def page_detail(raw, expected, actual):
    status=page_status(raw,expected,actual)
    if status!='catalog':
        return status
    hwid=unquote(urlsplit(expected).path.split('/en/hwids/',1)[1].rstrip('/'))
    _,visible=catalog.parse_page(raw,hwid)
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog',visible,re.I):
        return 'not_found'
    return 'catalog'
'''
p.write_text(s,encoding='utf-8')
replace('server.py',"'verify':verify,'approved':0}","'verify':verify,'approved':0,'view':'loading'}")
replace('server.py',"if action in ('browser-approve','browser-wait','browser-result'):","if action in ('browser-approve','browser-wait','browser-result','browser-view'):")
replace('server.py',"""                    elif action=='browser-wait':
                        change(browserTask=dict(task,verify=True),phase='DriverFinder · підтвердьте перевірку у вікні каталогу')
                    else:""","""                    elif action=='browser-wait':
                        change(browserTask=dict(task,verify=True,view='challenge'),phase='DriverFinder · підтвердьте перевірку у вікні каталогу')
                    elif action=='browser-view':
                        view=data.get('view')
                        if view not in ('loading','challenge','catalog','not_found','unknown','denied','wrong','invalid'):
                            raise ValueError('Некоректний стан сторінки')
                        if task['view']!=view:
                            change(browserTask=dict(task,view=view))
                            if view=='not_found':
                                log('Каталог: драйвер для цього Hardware ID відсутній; CAPTCHA не показано.')
                            elif view=='catalog':
                                log('Каталог: звичайна сторінка відкрита; CAPTCHA не показано.')
                            elif view=='challenge':
                                log('Каталог: потрібна ручна перевірка Cloudflare.')
                    else:""")
replace('desktop.py',"task_id=None; approved=0; navigated=False; waiting=False","task_id=None; approved=0; navigated=False; waiting=False; reported=None")
replace('desktop.py',"task_id=task['id'];approved=0;waiting=task['verify'];navigated=False","task_id=task['id'];approved=0;waiting=task['verify'];navigated=False;reported=None")
replace('desktop.py',"'DriverFinder — перевірка сайту driverpack.io'","'DriverFinder — каталог driverpack.io'")
replace('desktop.py',"""                if waiting:
                    if task['approved']<=approved:continue
                    approved=task['approved']
                elif not loaded.is_set():continue""","""                if waiting:
                    if task['approved']<=approved:
                        # Classify only for the explanatory UI; do not accept or
                        # return a page until the visitor explicitly confirms.
                        if loaded.is_set():
                            try:
                                actual=popup.get_current_url()
                                raw=popup.evaluate_js('document.documentElement.outerHTML')
                                detail=browserflow.page_detail(raw,task['url'],actual)
                                if detail!=reported:
                                    api(url,'browser-view',{'id':task['id'],'view':detail})
                                    reported=detail
                            except Exception:
                                pass
                        continue
                    approved=task['approved']
                elif not loaded.is_set():continue""")
replace('desktop.py',"""                if status=='catalog':
                    reply(task,'catalog',url=actual,html=raw);navigated=False""","""                if status=='catalog':
                    reply(task,'catalog',url=actual,html=raw);navigated=False
                    # Initial approval remains mandatory. After the user has
                    # confirmed, leave the existing browser session available
                    # for subsequent ordinary navigation without extra dialogs.""")
# Same layout/styles, only contextual text in existing verification card.
replace('DriverFinderByFilonenko.html','<h2>Потрібне підтвердження доступу</h2><p>У додатковому вікні DriverFinder відкрито справжню сторінку сайту driverpack.io. Якщо з’явиться Cloudflare, пройдіть перевірку вручну. Коли відкриється каталог, натисніть «Продовжити».</p>','<h2 id="verifyTitle">Підтвердження доступу до каталогу</h2><p id="verifyText">У додатковому вікні відкрито справжню сторінку driverpack.io. Якщо з’явиться Cloudflare, пройдіть перевірку вручну. Коли відкриється каталог, натисніть «Продовжити».</p>')
replace('DriverFinderByFilonenko.html',"function render(){ $('verifyCard').hidden=!(state.browserTask&&state.browserTask.verify);","""function render(){ $('verifyCard').hidden=!(state.browserTask&&state.browserTask.verify);if(state.browserTask&&state.browserTask.verify){let v=state.browserTask.view;text('verifyTitle',v==='not_found'?'Драйвер для цього пристрою не знайдено':v==='catalog'?'Каталог відкрився без CAPTCHA':v==='challenge'?'Потрібна ручна перевірка Cloudflare':'Підтвердження доступу до каталогу');text('verifyText',v==='not_found'?'Сайт не знайшов драйвер для цього Hardware ID. Натисніть «Продовжити», щоб перевірити інші пристрої. Не натискайте Install drivers automatically на сайті.':v==='catalog'?'Сайт відкрив звичайну сторінку каталогу. CAPTCHA не потрібна. Натисніть «Продовжити» в DriverFinder.':v==='challenge'?'Завершіть справжню перевірку Cloudflare у додатковому вікні, потім натисніть «Продовжити».':'Перевірте додаткове вікно driverpack.io. Якщо сайт показує CAPTCHA, пройдіть її вручну; якщо відкрито каталог, натисніть «Продовжити».');}""")
replace('test_browserflow.py',"    def test_403_switches_to_same_browser_reader(self):",r'''    def test_normal_no_result_page_is_not_captcha(self):
        hwid=r'ACPI\VEN_PNP&DEV_0100'
        url=catalog.catalog_url(hwid,'windows-10-x64')
        raw='<h1>Drivers for ACPI\\VEN_PNP&amp;DEV_0100 for Windows 10 x64 not found</h1><p>The drivers were not found in the catalog.</p>'
        self.assertEqual(browserflow.page_detail(raw,url,url),'not_found')
        self.assertEqual(browserflow.page_detail('<title>Just a moment...</title>',url,url),'challenge')
        self.assertEqual(browserflow.page_detail(raw,url,'https://example.com/'),'wrong')
        self.assertEqual(browserflow.page_detail(RAW,URL,URL),'catalog')
    def test_403_switches_to_same_browser_reader(self):''')
replace('test_browserflow.py',"""                with self.assertRaises(HTTPError):desktop.api(local,'browser-result',payload)
                desktop.api(local,'browser-approve',{'id':task['id']})""","""                desktop.api(local,'browser-view',{'id':task['id'],'view':'catalog'})
                self.assertEqual(desktop.api(local,'state')['browserTask']['view'],'catalog')
                with self.assertRaises(HTTPError):desktop.api(local,'browser-result',payload)
                desktop.api(local,'browser-approve',{'id':task['id']})""")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=7
    v['StringFileInfo'][key]='0.7.7.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.7: distinguish normal catalog, no-result and actual manual challenge; preserve approval guard.')
