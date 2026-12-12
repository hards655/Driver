"""v0.7.12: validate catalog identity independently of language and report mismatches."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

p=root/'browserflow.py'
s=p.read_text(encoding='utf-8')
a=s.index('def same_page(')
b=s.index('\ndef page_status(',a)
s=s[:a]+r'''def page_identity(url):
    """Permit localized catalog routes, not other origins or arbitrary pages."""
    if not isinstance(url,str) or len(url)>4096:
        return None
    try:
        u=urlsplit(url)
        if u.scheme!='https' or u.hostname!='driverpack.io' or u.username or u.password or u.port not in (None,443):
            return None
        route=re.fullmatch(r'/[a-z]{2}(?:-[a-z]{2})?/hwids/([^/]+)/?',u.path,re.I)
        if not route:return None
        hwid=unquote(route[1])
        if not catalog.ID_RE.fullmatch(hwid):return None
        os_values=parse_qs(u.query,keep_blank_values=True).get('os',[])
        target=os_values[0] if len(os_values)==1 and os_values[0] in catalog.OS_CHOICES else None
        return hwid.upper(),target
    except (ValueError,TypeError,AttributeError):return None


def mismatch_reason(expected,actual):
    a,b=page_identity(expected),page_identity(actual)
    if not a or not a[1]:return 'Некоректна запитана адреса каталогу'
    if not b:return 'Відкрито іншу сторінку або інший сайт, не каталог Hardware ID'
    if a[0]!=b[0]:return 'Інший Hardware ID: очікується '+a[0]+', відкрито '+b[0]
    if a[1]!=b[1]:
        return 'ОС не збігається: очікується '+a[1]+', відкрито '+(b[1] or 'сторінку без вибраної ОС')+'. Виберіть потрібну Windows у каталозі.'
    return ''


def same_page(expected,actual):
    return not mismatch_reason(expected,actual)


def display_address(url):
    """Log only catalog identity, never challenge tokens or arbitrary queries."""
    v=page_identity(url)
    if v:return v[0]+' · '+(v[1] or 'ОС не вибрана')
    return 'непідтверджена адреса каталогу'

''' + s[b:]
p.write_text(s,encoding='utf-8')
# Do not accept another device or OS. Do not modify access restrictions or
# automatically approve verification. Explain the precise reason in the UI.
replace('desktop.py',"""                if not browserflow.same_page(task['url'],actual):
                    if waiting:
                        message('Поверніться до оригінальної сторінки каталогу та завершіть перевірку.');continue
                    reply(task,'error',message='Сайт перенаправив запит');navigated=False;continue""","""                reason=browserflow.mismatch_reason(task['url'],actual)
                if reason:
                    if waiting:
                        api(url,'browser-view',{'id':task['id'],'view':'wrong','detail':reason})
                        continue
                    reply(task,'error',message=reason);navigated=False;continue""")
replace('desktop.py',"""                                    api(url,'browser-view',{'id':task['id'],'view':detail})
                                    reported=detail""","""                                    api(url,'browser-view',{'id':task['id'],'view':detail,'detail':browserflow.mismatch_reason(task['url'],actual) if detail=='wrong' else ''})
                                    reported=detail""")
# Record validation outcomes, not raw HTML, cookies or challenge tokens.
replace('server.py',"""                        if task['view']!=view:
                            change(browserTask=dict(task,view=view))""","""                        detail=str(data.get('detail') or '')[:500] if view=='wrong' else ''
                        if task['view']!=view or task.get('viewNote','')!=detail:
                            change(browserTask=dict(task,view=view,viewNote=detail))
                            if view=='wrong' and detail:
                                log('Каталог: '+detail)""")
replace('server.py',"""                            if browserflow.page_status(data.get('html'),task['url'],data.get('url'))!='catalog':raise ValueError('Сторінку каталогу не підтверджено')
                            BROWSER_REPLY={'status':'catalog','html':data['html']}""","""                            status=browserflow.page_status(data.get('html'),task['url'],data.get('url'))
                            if status!='catalog':
                                reason=browserflow.mismatch_reason(task['url'],data.get('url')) or ('Стан сторінки: '+status)
                                log('Каталог: '+reason)
                                raise ValueError(reason)
                            ident=browserflow.page_identity(task['url'])
                            links,_=catalog.parse_page(data['html'],ident[0])
                            log('Каталог: Hardware ID та ОС підтверджено; ZIP-посилань: '+str(len(links)))
                            BROWSER_REPLY={'status':'catalog','html':data['html']}""")
replace('DriverFinderByFilonenko.html',"""v==='challenge'?'Потрібна ручна перевірка Cloudflare':'Підтвердження доступу до каталогу'""","""v==='challenge'?'Потрібна ручна перевірка Cloudflare':v==='wrong'?'Адреса каталогу не збігається':'Підтвердження доступу до каталогу'""")
replace('DriverFinderByFilonenko.html',"""v==='challenge'?'Завершіть справжню перевірку Cloudflare у додатковому вікні, потім натисніть «Продовжити».':'Перевірте додаткове вікно driverpack.io.""","""v==='challenge'?'Завершіть справжню перевірку Cloudflare у додатковому вікні, потім натисніть «Продовжити».':v==='wrong'?(state.browserTask.viewNote||'Перевірте Hardware ID та вибрану Windows у каталозі.'):'Перевірте додаткове вікно driverpack.io.""")
replace('DriverFinderByFilonenko.html','Версія 0.7.11 · Windows x64','Версія 0.7.12 · Windows x64')
# Exercise the exact reported device plus locale, encoding and OS differences.
replace('test_browserflow.py','    def test_real_page_and_challenge(self):',r'''    def test_localized_catalog_identity(self):
        hwid=r'PCI\VEN_8086&DEV_0412'
        expected=catalog.catalog_url(hwid,'windows-10-x64')
        actual=expected.replace('/en/','/uk/').replace('%5C','%5c').replace('%26','&')+'&utm_source=test'
        raw='<h1>'+hwid+'</h1><p>Windows 10 x64</p>'
        self.assertTrue(browserflow.same_page(expected,actual))
        self.assertEqual(browserflow.page_status(raw,expected,actual),'catalog')
        self.assertFalse(browserflow.same_page(expected,actual.split('?')[0]))
        self.assertIn('ОС не збігається',browserflow.mismatch_reason(expected,actual.split('?')[0]))
        self.assertFalse(browserflow.same_page(expected,actual.replace('10-x64','10-x86')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('0412','0416')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('driverpack.io','driverpack.io.example.com')))
        self.assertFalse(browserflow.same_page(expected,actual.replace('https://','https://user@')))
        self.assertFalse(browserflow.same_page(expected,actual+'&os=windows-10-x86'))
    def test_real_page_and_challenge(self):''')
# Verify that the actual HTTP handoff accepts a localized page only AFTER
# the visitor's explicit manual confirmation.
replace('test_browserflow.py',"""                desktop.api(local,'browser-result',payload);worker.join(3)""","""                localized=dict(payload,url=URL.replace('/en/','/uk/'))
                desktop.api(local,'browser-result',localized);worker.join(3)""")
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=12
    v['StringFileInfo'][key]='0.7.12.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.12: localized catalog identity and explicit mismatch diagnostics; manual approval retained.')
