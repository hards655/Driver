"""v0.7.10: sequential PCI lookup aliases, visible progress and safe catalog window handling."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file
    s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:120])
    p.write_text(s.replace(before,after),encoding='utf-8')

replace('catalog.py',r'''        add(value)
    return result

def fetch_candidates(ids,target,cache=None,page_reader=None):''',r'''        add(value)
        # These are search aliases only. Never substitute them for the real
        # Windows HardwareIDs used by the INF validator or installer.
        pci=re.fullmatch(r'(PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if pci:
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
            add(pci.group(1))
        usb=re.fullmatch(r'(USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if usb and not re.search(r'&MI_',value,re.I):
            # Keep composite-interface identifiers intact.
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
            add(usb.group(1))
    return result

def fetch_candidates(ids,target,cache=None,page_reader=None,on_lookup=None):''')
replace('catalog.py', '''    errors=[]; successful=0
    for hwid in lookup_ids(ids)[:8]:''','''    errors=[]; successful=0
    lookups=lookup_ids(ids)[:8]
    def notify(hwid,state,detail=''):
        if on_lookup is not None:on_lookup(hwid,state,detail)
    for hwid in lookups:
        notify(hwid,'search')''')
replace('catalog.py', """                if links: return [(hwid,url,u) for u in links], '' 
        except BrowserUnavailable as e:
            errors.append(str(e));break
        except HTTPError as e:
            errors.append(f'HTTP {e.code}')
            if e.code in (403,429): break
        except Exception as e: errors.append(str(e))""","""                if links:
                    notify(hwid,'found',str(len(links))+' ZIP')
                    return [(hwid,url,u) for u in links], ''
            notify(hwid,'not_found','Немає відповідного ZIP для цієї ОС')
        except BrowserUnavailable as e:
            notify(hwid,'error',str(e)[:180])
            errors.append(str(e));break
        except HTTPError as e:
            notify(hwid,'error',f'HTTP {e.code}')
            errors.append(f'HTTP {e.code}')
            if e.code in (403,429): break
        except Exception as e:
            notify(hwid,'error',str(e)[:180])
            errors.append(str(e))""")
# Expose each actual search attempt, not just the list of possible IDs.
replace('server.py',"""                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader) if reader else catalog.fetch_candidates(hwids,target,cache)""","""                def lookup_progress(hwid,status,detail):
                    labels={'search':'Пошук','found':'Пакет знайдено','not_found':'Немає пакета','error':'Помилка'}
                    with LOCK:
                        attempts=d.setdefault('DriverLookups',[])
                        if status=='search':
                            attempts.append({'id':hwid,'status':status,'detail':''})
                        elif attempts and attempts[-1]['id']==hwid:
                            attempts[-1].update(status=status,detail=detail)
                    if status=='search':
                        change(phase='Пошук · '+name+' · '+hwid,detail=None)
                    else:
                        log(f'{name}: {hwid} · {labels[status]}'+(' · '+detail if detail else ''))
                candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=reader,on_lookup=lookup_progress)""")
# Keep the already-confirmed ordinary browser session out of the way.
# Initial HTTP 403 still requires visitor approval. A real new challenge
# must become visible and must be completed manually; no automatic approval.
replace('desktop.py',"""                    reply(task,'catalog',url=actual,html=raw);navigated=False
                    # Initial approval remains mandatory. After the user has
                    # confirmed, leave the existing browser session available
                    # for subsequent ordinary navigation without extra dialogs.""","""                    reply(task,'catalog',url=actual,html=raw);navigated=False
                    try:popup.hide()
                    except Exception:pass
                    # Preserve the already-approved browser session without
                    # covering the main UI with ordinary catalog pages.""")
replace('desktop.py',"""                    if not waiting:
                        api(url,'browser-wait',{'id':task['id']});waiting=True""","""                    if not waiting:
                        popup.show()
                        api(url,'browser-wait',{'id':task['id']});waiting=True""")
replace('desktop.py',"""                    else:
                        loaded.clear();popup.load_url(task['url'])""","""                    else:
                        if task['verify']:popup.show()
                        loaded.clear();popup.load_url(task['url'])""")
# Existing hardware table gets the actual attempts below its status. All
# external strings go through the existing textContent-based div helper.
replace('DriverFinderByFilonenko.html',"""if(d.DriverNote)c.append(div(d.DriverNote,'sub'));if(d.Code&&d.Code!==28)""","""if(d.DriverNote)c.append(div(d.DriverNote,'sub'));if(Array.isArray(d.DriverLookups)&&d.DriverLookups.length){let details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Спроби пошуку ('+d.DriverLookups.length+')';details.append(summary);let names={search:'Пошук…',found:'Пакет знайдено',not_found:'Не знайдено',error:'Помилка'};for(let a of d.DriverLookups){let line=div((names[a.status]||a.status)+' · '+a.id+(a.detail?' · '+a.detail:''),'sub');line.style.overflowWrap='anywhere';details.append(line)}c.append(details)}if(d.Code&&d.Code!==28)""")
replace('DriverFinderByFilonenko.html','Версія 0.7.9 · Windows x64','Версія 0.7.10 · Windows x64')
# Use a recorded public-catalog example without hitting the live service
# in unit tests. Check every attempted URL and exact order.
(root/'test_lookup_fallback.py').write_text(r'''import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog

FULL=r'PCI\VEN_8086&DEV_0412&SUBSYS_04121849&REV_06'
NO_REV=r'PCI\VEN_8086&DEV_0412&SUBSYS_04121849'
BASE=r'PCI\VEN_8086&DEV_0412'
OS='windows-10-x64'
ZIP='https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip'

class LookupTests(unittest.TestCase):
    def test_alias_order_and_dedup(self):
        self.assertEqual(catalog.lookup_ids([FULL]),[FULL,NO_REV,BASE])
        self.assertEqual(catalog.lookup_ids([FULL,NO_REV,BASE]),[FULL,NO_REV,BASE])
        self.assertEqual(catalog.lookup_ids([r'USB\VID_1234&PID_5678&MI_01']),[r'USB\VID_1234&PID_5678&MI_01'])
    def test_not_found_then_base_success(self):
        calls=[];events=[]
        def page(url):
            calls.append(url)
            hwid=[x for x in (FULL,NO_REV,BASE) if catalog.catalog_url(x,OS)==url][0]
            text=hwid.replace('&','&amp;')
            if hwid!=BASE:
                return '<h1>'+text+'</h1><p>The drivers were not found in the catalog.</p>'
            return '<h1>'+text+'</h1><p>Windows 10 x64</p><a href="'+ZIP+'">Download ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([FULL],OS,page_reader=page,on_lookup=lambda *x:events.append(x))
        self.assertEqual(calls,[catalog.catalog_url(x,OS) for x in (FULL,NO_REV,BASE)])
        self.assertEqual(rows,[(BASE,catalog.catalog_url(BASE,OS),ZIP)])
        self.assertEqual(note,'')
        self.assertEqual([x[1] for x in events],['search','not_found','search','not_found','search','found'])
    def test_rate_limit_stops_alias_search(self):
        with patch.object(catalog.time,'sleep'),patch.object(catalog,'request',side_effect=HTTPError('url',429,'Rate limit',{},None)) as request:
            rows,note=catalog.fetch_candidates([FULL],OS)
        self.assertEqual(rows,[])
        self.assertIn('HTTP 429',note)
        self.assertEqual(request.call_count,1)
''',encoding='utf-8')
# Existing alias tests now include the base PCI ID as a search-only alias.
p=root/'native/versioninfo.json'
v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=10
    v['StringFileInfo'][key]='0.7.10.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.10: sequential exact/revision-free/base hardware lookup, visible results, manual challenge retained.')
