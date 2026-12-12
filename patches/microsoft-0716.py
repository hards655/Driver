"""v0.7.16: separate Windows Update offers from Microsoft public catalog matches."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

(root/'mscatalog.py').write_text(r'''"""Read-only Microsoft Update Catalog search; never auto-install search results."""
import re
from html.parser import HTMLParser
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib.request import Request,build_opener,HTTPRedirectHandler
import catalog

HOST='www.catalog.update.microsoft.com'
UUID=r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'

def search_url(hwid):
    if not isinstance(hwid,str) or len(hwid)>512 or not catalog.ID_RE.fullmatch(hwid):
        raise ValueError('Некоректний Hardware ID')
    return 'https://'+HOST+'/Search.aspx?'+urlencode({'q':hwid})

def valid_url(url,hwid):
    try:
        u=urlsplit(url)
        return (u.scheme=='https' and u.hostname in (HOST,'catalog.update.microsoft.com')
                and not u.username and not u.password and u.port in (None,443)
                and u.path.lower()=='/search.aspx'
                and parse_qs(u.query).get('q')==[hwid])
    except (ValueError,TypeError):return False

class Redirect(HTTPRedirectHandler):
    def __init__(self,hwid):self.hwid=hwid
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not valid_url(newurl,self.hwid):raise ValueError('Microsoft Catalog: стороннє перенаправлення')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class Results(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.table=False;self.recognized=False;self.no_result=False
        self.row=None;self.cell=None;self.guid=None;self.rows=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);ident=a.get('id') or ''
        if ident=='ctl00_catalogBody_noResultText':self.no_result=True
        if tag=='table' and ident=='ctl00_catalogBody_updateMatches':
            self.table=True;self.recognized=True
        if not self.table:return
        if tag=='tr':self.row=[];self.guid=None
        if self.row is None:return
        if tag=='td':self.cell=[]
        if tag=='a':
            m=re.fullmatch('('+UUID+')_link',ident,re.I)
            if m:self.guid=m[1].lower()
    def handle_data(self,data):
        if self.cell is not None:self.cell.append(data)
    def handle_endtag(self,tag):
        if tag=='td' and self.cell is not None and self.row is not None:
            self.row.append(' '.join(''.join(self.cell).split()));self.cell=None
        if tag=='tr' and self.row is not None:
            if self.guid and len(self.row)>=7:
                c=self.row
                self.rows.append({'id':self.guid,'title':c[1][:250],'products':c[2][:350],
                                  'classification':c[3][:160],'date':c[4][:40],'version':c[5][:40],'size':c[6][:40]})
            self.row=None;self.cell=None
        if tag=='table':self.table=False

def parse(raw):
    p=Results();p.feed(raw)
    if p.rows:return [x for x in p.rows if 'driver' in x['classification'].casefold()]
    if p.no_result or (p.recognized and 'no results' in raw.lower()):return []
    raise ValueError('Microsoft Catalog: формат результатів не підтверджено')

def search(hwid):
    url=search_url(hwid)
    with build_opener(Redirect(hwid)).open(Request(url,headers={'User-Agent':'DriverFinder/0.7.16 (driver catalog lookup)','Accept':'text/html','Accept-Language':'en-US,en;q=0.9'}),timeout=12) as r:
        if not valid_url(r.geturl(),hwid):raise ValueError('Невірна адреса відповіді')
        raw=r.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:raise ValueError('Завелика відповідь Microsoft Catalog')
        return parse(raw.decode(r.headers.get_content_charset() or 'utf-8',errors='replace'))

def device_ids(d):
    # Use only public device model identifiers, never instance IDs/serials.
    ids=[]
    for h in catalog.lookup_ids(d.get('Ids') or []):
        if re.fullmatch(r'(?:PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}(?:&(?:SUBSYS_[0-9A-F]{8}|REV_[0-9A-F]{2}))*|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}(?:&(?:MI_[0-9A-F]{2}|REV_[0-9A-F]{4}))*|ACPI\\(?:[A-Z0-9]{7,8}|VEN_[A-Z0-9]{3,4}&DEV_[0-9A-F]{4}))',h,re.I):
            ids.append(h)
    return ids[:3]

def exact_windows_match(d,hwid):
    if not isinstance(hwid,str) or not catalog.ID_RE.fullmatch(hwid):return False
    # Only IDs Windows actually reports. Search aliases are not evidence.
    return any(isinstance(h,str) and h.casefold()==hwid.casefold()
               for h in (d.get('Ids') or [])+(d.get('CompatibleIds') or []))
''',encoding='utf-8')

# Explicit online search for both regular and optional offers, default
# configured update service (respect WSUS/GPO). No policy changes.
replace('windows.ps1',"""  $result=$searcher.Search("IsInstalled=0 and IsHidden=0 and Type='Driver'")
  if ([int]$result.ResultCode -ne 2) { throw ('Windows Update search result: '+$result.ResultCode) }""","""  $searcher.Online=$true
  $criteria="(IsInstalled=0 and IsHidden=0 and Type='Driver' and BrowseOnly=0) or (IsInstalled=0 and IsHidden=0 and Type='Driver' and BrowseOnly=1)"
  $result=$searcher.Search($criteria)
  if ([int]$result.ResultCode -ne 2) { throw ('Windows Update search result: '+$result.ResultCode) }""")
replace('windows.ps1',"""  Emit @{ok=$true;rows=$rows}; exit 0""","""  $policy=Get-ItemProperty -LiteralPath 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate' -ErrorAction SilentlyContinue
  $auPolicy=Get-ItemProperty -LiteralPath 'HKLM:\\SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU' -ErrorAction SilentlyContinue
  Emit @{ok=$true;rows=$rows;resultCode=[int]$result.ResultCode;serverSelection=[int]$searcher.ServerSelection;online=[bool]$searcher.Online;excludeDrivers=$policy.ExcludeWUDriversInQualityUpdate;useWSUS=$auPolicy.UseWUServer}; exit 0""")
replace('windows.ps1',"} catch {Emit @{ok=$false;message=$_.Exception.Message}; exit 1}","} catch {Emit @{ok=$false;message=($_.Exception.Message+' (HRESULT 0x'+$_.Exception.HResult.ToString('X8')+')')}; exit 1}")
replace('server.py','import turbo as turbo_scan','import turbo as turbo_scan\nimport mscatalog')
replace('server.py','def scan(use_dp,turbo=False):','def scan(use_dp,turbo=False,ms=False):')
replace('server.py',"""        else:scan_with_versions(use_dp,probe)

def scan_with_versions""","""        else:scan_with_versions(use_dp,probe)
    if ms and not STOP.is_set():
        scan_microsoft_catalog()

def scan_with_versions""")
replace('server.py',"""            rows=r.get('rows',[]);change(wuCount=len(rows));log(f'Windows Update: {len(rows)} пакетів')""","""            rows=r.get('rows',[]);change(wuCount=len(rows))
            log(f'Windows Update: {len(rows)} запропонованих пакетів; код результату {r.get("resultCode","—")}; джерело {r.get("serverSelection","—")}; онлайн {r.get("online","—")}')
            if r.get('excludeDrivers')==1:log('Windows Update: політика виключає драйвери з оновлень якості')
            if r.get('useWSUS')==1:log('Windows Update: налаштований сервер WSUS; політику не змінено')
            if not rows:log('Windows Update: нових пропозицій немає. Це не означає відсутність пакетів у Microsoft Update Catalog.')""")
replace('server.py',"""                targets=[d for d in devices if hwid and hwid in [h.upper() for h in engine.ids(d)]]""","""                targets=[d for d in devices if mscatalog.exact_windows_match(d,hwid)]
                log(f'Windows Update: {u["name"]}; ID {hwid or "—"}; збігів Windows: {len(targets)}')""")
# Catalog matches are visible as informational results, not automatically
# eligible drivers. Architecture / OS / INF / signature require separate verification.
replace('server.py','def check_package(key,shared_probe=None,finish=True):','''def scan_microsoft_catalog():
    cache={};budget=12;blocked=False
    # Prioritize absent drivers and devices not already verified. Bounded
    # first-page lookup; all other device IDs remain available as manual links.
    with LOCK:devices=list(STATE['devices'])
    devices.sort(key=lambda d:(d.get('DriverStatus')!='missing',d.get('DriverStatus') not in ('unknown','missing'),lookup_order(d)))
    log('Microsoft Update Catalog: окремий пошук за Hardware ID; максимум 12 запитів')
    for d in devices:
        if STOP.is_set() or blocked:break
        if inbox_device(d) or d.get('DriverStatus') in ('system','current','outdated'):continue
        ids=mscatalog.device_ids(d)
        if not ids:continue
        for hwid in ids:
            if STOP.is_set():break
            if hwid not in cache:
                if budget<=0:break
                budget-=1
                change(phase='Microsoft Catalog · '+hwid,detail=None)
                try:
                    cache[hwid]=mscatalog.search(hwid)
                except HTTPError as e:
                    log(f'Microsoft Catalog · {hwid}: HTTP {e.code}')
                    blocked=e.code in (403,429)
                    if blocked:break
                    cache[hwid]=None
                except Exception as e:
                    log(f'Microsoft Catalog · {hwid}: {str(e)[:180]}')
                    cache[hwid]=None
                if STOP.wait(.8):break
            rows=cache.get(hwid)
            with LOCK:
                d.setdefault('MicrosoftLookups',[]).append({'id':hwid,'count':len(rows) if rows is not None else None})
            if rows is None:continue
            log(f'Microsoft Catalog · {hwid}: {len(rows)} записів на першій сторінці')
            if rows:
                with LOCK:
                    d['MicrosoftCatalog']=rows[:5]
                    d['MicrosoftQuery']=hwid
                break
        if budget<=0:break
    log('Microsoft Catalog: '+('доступ обмежено' if blocked else 'пошук завершено')+f'; виконано {12-budget} запитів; результати каталогу не є підтвердженими оновленнями')
    change(phase='Сканування завершено' if not STOP.is_set() else 'Сканування зупинено',detail=None)

def check_package(key,shared_probe=None,finish=True):''')
replace('server.py',"if action=='scan':start('scan',scan,data.get('dp') is True,data.get('turbo') is True)","if action=='scan':start('scan',scan,data.get('dp') is True,data.get('turbo') is True,data.get('ms') is True)")
replace('DriverFinderByFilonenko.html','<label class="check"><input type="checkbox" id="turbo" checked> ⚡ TURBO</label>','<label class="check"><input type="checkbox" id="turbo" checked> ⚡ TURBO</label><label class="check"><input type="checkbox" id="ms" checked> Microsoft Catalog</label>')
replace('DriverFinderByFilonenko.html',"$('turbo').disabled=busy;","$('turbo').disabled=busy;$('ms').disabled=busy;")
replace('DriverFinderByFilonenko.html',"command('scan',{dp:$('dp').checked,turbo:$('turbo').checked})","command('scan',{dp:$('dp').checked,turbo:$('turbo').checked,ms:$('ms').checked})")
# Show catalog search links for the real compact and full hardware IDs.
replace('DriverFinderByFilonenko.html',"""if(ids[0]&&state.finderMode==='blocked'){let a=document.createElement('a');a.href='https://www.catalog.update.microsoft.com/Search.aspx?q='+encodeURIComponent(ids[0]);a.target='_blank';a.rel='noopener noreferrer';a.textContent='Microsoft Catalog ↗';a.className='sub';c.append(a)}""","""if(ids[0]){let base=ids[0].match(/^(PCI\\\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})/i);let q=d.MicrosoftQuery||(base?base[1]:ids[0]);let a=document.createElement('a');a.href='https://www.catalog.update.microsoft.com/Search.aspx?q='+encodeURIComponent(q);a.target='_blank';a.rel='noopener noreferrer';a.textContent='Microsoft Catalog ↗';a.className='sub';c.append(a);if(q!==ids[0]){let full=document.createElement('a');full.href='https://www.catalog.update.microsoft.com/Search.aspx?q='+encodeURIComponent(ids[0]);full.target='_blank';full.rel='noopener noreferrer';full.className='sub';full.textContent=' · Повний ID ↗';c.append(full)}}""")
replace('DriverFinderByFilonenko.html',"""if(d.DriverNote)c.append(div(d.DriverNote,'sub'));""","""if(d.DriverNote)c.append(div(d.DriverNote,'sub'));if(d.MicrosoftLookups){let details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Microsoft Catalog · результати';details.append(summary);for(let l of d.MicrosoftLookups)details.append(div(l.id+' · '+(l.count===null?'не перевірено':l.count+' записів на першій сторінці'),'sub'));for(let m of d.MicrosoftCatalog||[]){details.append(div(m.title+' · '+m.products+' · '+m.date+' · '+m.size,'sub'));let a=document.createElement('a');a.href='https://www.catalog.update.microsoft.com/ScopedViewInline.aspx?updateid='+encodeURIComponent(m.id);a.target='_blank';a.rel='noopener noreferrer';a.textContent='Деталі пакета ↗ (сумісність не підтверджено)';a.className='sub';details.append(a)}c.append(details)}""")
replace('DriverFinderByFilonenko.html','Версія 0.7.15 TURBO · Windows x64','Версія 0.7.16 TURBO · Windows x64')
(root/'test_mscatalog.py').write_text(r'''import unittest
from urllib.parse import urlsplit,parse_qs
import mscatalog
BASE=r'PCI\VEN_8086&DEV_0412'
FULL=BASE+r'&SUBSYS_04121849&REV_06'
GUID='8fdc8256-e39c-4706-aa14-ca85037e378d'
class MicrosoftTests(unittest.TestCase):
    def test_query_and_original_compatible(self):
        url=mscatalog.search_url(BASE)
        self.assertIn('%5C',url)
        self.assertIn('%26',url)
        self.assertEqual(parse_qs(urlsplit(url).query)['q'],[BASE])
        self.assertTrue(mscatalog.valid_url(url,BASE))
        self.assertFalse(mscatalog.valid_url(url.replace('microsoft.com','microsoft.com.example'),BASE))
        d={'Ids':[FULL],'CompatibleIds':[BASE]}
        self.assertEqual(mscatalog.device_ids(d)[0],BASE)
        self.assertTrue(mscatalog.exact_windows_match(d,BASE.lower()))
        self.assertFalse(mscatalog.exact_windows_match({'Ids':[FULL]},BASE))
    def test_results_and_unknown(self):
        raw='<table id="ctl00_catalogBody_updateMatches"><tr><td></td><td><a id="'+GUID+'_link">Intel Corporation - Display</a></td><td>Windows 10</td><td>Drivers (Video)</td><td>10/16/2017</td><td>n/a</td><td>100 MB</td></tr></table>'
        self.assertEqual(mscatalog.parse(raw)[0]['id'],GUID)
        self.assertEqual(mscatalog.parse('<span id="ctl00_catalogBody_noResultText">No results</span>'),[])
        with self.assertRaises(ValueError):mscatalog.parse('<html>Access denied</html>')
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=16
    v['StringFileInfo'][key]='0.7.16.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.16: Windows Update optional offers and actual compatible IDs; independent bounded public Microsoft Catalog lookup.')
