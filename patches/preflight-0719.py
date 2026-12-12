"""v0.7.19: preflight Microsoft package identity and explain native comparison decisions."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Microsoft's search table alone is insufficient: different x86/AMD64 and
# OEM-specific packages can have the same title and version.
p=root/'mscatalog.py'
s=p.read_text(encoding='utf-8')
s+=r'''

class DetailText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):self.skip+=1
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.skip:self.skip-=1
    def handle_data(self,data):
        if not self.skip and data.strip():self.parts.append(data.strip())

def parse_details(raw):
    parser=DetailText();parser.feed(raw)
    text=' '.join(' '.join(parser.parts).split())
    arch=re.search(r'\bArchitecture\s*:\s*(AMD64|X64|X86|ARM64|ARM|IA64)\b',text,re.I)
    products=re.search(r'\bSupported products\s*:\s*(.*?)\s*Supported languages\s*:',text,re.I)
    section=re.search(r'\bSupported Hardware IDs\b(.*?)\bSupported Update IDs\b',text,re.I)
    version=re.search(r'(?<![A-Za-z])Version\s*:\s*(\d{1,5}(?:\.\d{1,5}){1,3})\b',text,re.I)
    provider=re.search(r'\bDriver Provider\s*:\s*(.*?)\s*Version\s*:',text,re.I)
    if not (arch and products and section and version):
        raise ValueError('Microsoft: не вдалося підтвердити архітектуру, ОС, версію або Hardware IDs')
    ids=[]
    for h in re.findall(r'(?:PCI|USB|HDAUDIO|ACPI|HID|BTHENUM|BTH|ROOT|SWD)\\[A-Z0-9_&.\\{}-]+',section[1],re.I):
        if catalog.ID_RE.fullmatch(h) and h.upper() not in ids:ids.append(h.upper())
    if not ids:raise ValueError('Microsoft: відсутній підтверджений список Hardware IDs')
    return {'architecture':arch[1].upper(),'products':products[1],
            'ids':ids,'version':version[1],'provider':provider[1][:160] if provider else ''}

def detail_url(guid):
    if not isinstance(guid,str) or not re.fullmatch(UUID,guid,re.I):
        raise ValueError('Некоректний UpdateID')
    return 'https://'+HOST+'/ScopedViewInline.aspx?'+urlencode({'updateid':guid})

def valid_detail_url(url,guid):
    try:
        u=urlsplit(url)
        return (u.scheme=='https' and u.hostname in (HOST,'catalog.update.microsoft.com')
                and not u.username and not u.password and u.port in (None,443)
                and u.path.lower()=='/scopedviewinline.aspx'
                and parse_qs(u.query).get('updateid')==[guid])
    except (ValueError,TypeError):return False

class DetailRedirect(HTTPRedirectHandler):
    def __init__(self,guid):self.guid=guid
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not valid_detail_url(newurl,self.guid):raise ValueError('Microsoft: стороннє перенаправлення деталей')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def details(guid):
    url=detail_url(guid)
    with build_opener(DetailRedirect(guid)).open(Request(url,headers={'User-Agent':'DriverFinder/0.7.19','Accept':'text/html','Accept-Language':'en-US,en;q=0.9'}),timeout=15) as r:
        if not valid_detail_url(r.geturl(),guid):raise ValueError('Некоректна адреса деталей')
        raw=r.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:raise ValueError('Завелика відповідь деталей')
        return parse_details(raw.decode(r.headers.get_content_charset() or 'utf-8',errors='replace'))

def preflight(d,meta,target):
    if meta['architecture'] not in ('AMD64','X64'):return 'архітектура '+meta['architecture']+' замість AMD64'
    os_name={'windows-10-x64':'windows 10','windows-11-x64':'windows 11'}.get(target)
    if not os_name or os_name not in meta['products'].casefold():return 'інша цільова ОС'
    if not any(exact_windows_match(d,h) for h in meta['ids']):return 'немає точного збігу Hardware/Compatible ID Windows'
    return ''

def matching_details(d,rows,target,probe,emit):
    # Limit metadata requests per device and per user-initiated operation.
    # Stop on access/rate limits instead of attempting alternative endpoints.
    for row in rows[:8]:
        if probe.stop() or probe.ms_blocked:return
        guid=row['id']
        if guid not in probe.ms_details:
            if probe.ms_budget<=0:return
            probe.ms_budget-=1
            try:probe.ms_details[guid]=details(guid)
            except HTTPError as e:
                emit('UpdateID '+guid+': HTTP '+str(e.code))
                if e.code in (403,429):
                    probe.ms_blocked=True;return
                probe.ms_details[guid]=None
            except Exception as e:
                emit('UpdateID '+guid+': '+str(e)[:180]);probe.ms_details[guid]=None
            if probe.stop():return
            import time
            time.sleep(.8)
        meta=probe.ms_details.get(guid)
        if not meta:continue
        reason=preflight(d,meta,target)
        if reason:
            emit('UpdateID '+guid+' · '+meta['version']+' · пропущено: '+reason);continue
        emit('UpdateID '+guid+' · '+meta['version']+' · AMD64, Hardware ID та ОС підтверджені за каталогом')
        yield row,meta
'''
s=s.replace('import catalog\n','import catalog\nfrom urllib.error import HTTPError\n')
p.write_text(s,encoding='utf-8')

replace('driver_status.py','self.full=full','self.full=full;self.ms_details={};self.ms_budget=24;self.ms_blocked=False')
replace('server.py',"""                        r=compatible[0];key=secrets.token_hex(8)
                        publish({'key':key,'source':'Microsoft Catalog','name':d.get('Name') or r['title'],'provider':r['title'].split(' - ')[0],
                                 'hwid':hwid,'version':str(d.get('Version') or '—')+' → '+r['driverVersion'],'status':'review',
                                 'message':'Запис Microsoft Catalog; завантажте CAB для перевірки Windows','allowed':False,'canCheck':True},
                                {'source':'mscab','instance':d['Instance'],'updateid':r['id']})""","""                        r=compatible[0];key=secrets.token_hex(8)
                        publish({'key':key,'source':'Microsoft Catalog','name':d.get('Name') or r['title'],'provider':r['title'].split(' - ')[0],
                                 'hwid':hwid,'version':str(d.get('Version') or '—')+' → варіанти каталогу','status':'review',
                                 'message':f'{len(compatible)} варіантів; перед CAB перевіримо AMD64, ОС та точний Hardware ID. До 2 архівів у межах ліміту.',
                                 'allowed':False,'canCheck':True},
                                {'source':'mscab','instance':d['Instance'],'alternatives':compatible})""")
replace('server.py',"""            if private['source']=='mscab' and not private.get('url'):
                private['url']=cabpackage.resolve(private['updateid'])
            files,note=probe.files(private['url'],private['source'])
            result=None
            if not note:result,note=driver_status.choose(device,files)
            return result,note""","""            if private['source']=='mscab':
                note='Microsoft Catalog: сумісний варіант не підтверджено в межах перевірених записів'
                attempted=0
                for candidate,meta in mscatalog.matching_details(device,private.get('alternatives',[]),catalog.default_os(),probe,lambda msg:log('Microsoft Catalog · '+row['name']+' · '+msg)):
                    if STOP.is_set() or attempted>=2:break
                    current=engine.version_tuple(device.get('Version'))
                    offered=engine.version_tuple(meta['version'])
                    if device.get('Code')!=28 and current and offered and offered<=current:
                        log('Microsoft Catalog · '+row['name']+' · '+meta['version']+' не новіша за '+str(device.get('Version')))
                        continue
                    attempted+=1
                    change(phase='Microsoft CAB · '+row['name']+' · '+meta['version'],detail=0)
                    try:
                        url=cabpackage.resolve(candidate['id'])
                    except HTTPError as e:
                        note='Microsoft CAB: HTTP '+str(e.code)
                        if e.code in (403,429):probe.ms_blocked=True;break
                        continue
                    except Exception as e:
                        note=str(e)[:250];log(note);continue
                    files,note=probe.files(url,'mscab')
                    result=None
                    if not note:result,note=driver_status.choose(device,files)
                    log('Microsoft Catalog · '+row['name']+' · '+note)
                    if result and result['status'] in ('outdated','missing','current'):
                        with LOCK:
                            private['url']=url;private['updateid']=candidate['id']
                        return result,note
                    if probe.downloaded>=probe.max_download:break
                return None,note
            files,note=probe.files(private['url'],private['source'])
            result=None
            if not note:result,note=driver_status.choose(device,files)
            return result,note""")
# Diagnostics identify Windows API errors, not just absence of matches.
replace('winmatch.py','dev=sized(Device);out=[]','dev=sized(Device);out=[];errors=[]')
replace('winmatch.py','            if len(str(p))>=260:continue',"            if len(str(p))>=260:errors.append(p.name+': шлях >=260 символів');continue")
replace('winmatch.py','                if not build(h,c.byref(dev),2):continue # SPDIT_COMPATDRIVER',"""                if not build(h,c.byref(dev),2):
                    err=c.get_last_error()
                    if err not in (0xe0000228,0x800f0228):errors.append(f'{p.name}: BuildDriverInfoList 0x{err:08X}')
                    continue # SPDIT_COMPATDRIVER""")
replace('winmatch.py','                    if not enum(h,c.byref(dev),2,i,c.byref(drv)):break',"""                    if not enum(h,c.byref(dev),2,i,c.byref(drv)):
                        err=c.get_last_error()
                        if err!=259:errors.append(f'{p.name}: EnumDriverInfo 0x{err:08X}')
                        break""")
replace('winmatch.py',"""                        out.append((rank.rank,filetime(drv.date),unpack_version(drv.version),p,drv.provider))
            finally:clear(h,c.byref(dev),2)
        return installed_rank,installed_date,out""","""                        out.append((rank.rank,filetime(drv.date),unpack_version(drv.version),p,drv.provider))
                    else:errors.append(f'{p.name}: GetDriverInstallParams 0x{c.get_last_error():08X}')
            finally:clear(h,c.byref(dev),2)
        if errors:raise RuntimeError('; '.join(errors[:4]))
        return installed_rank,installed_date,out""")
replace('driver_status.py',"""    note=f'Windows: INF {path.name}; ранг 0x{rank:08X}; встановлений '+(f'0x{current_rank:08X}' if current_rank is not None else 'невідомий')""","""    from datetime import datetime,timedelta
    def fmt_date(value):
        try:return (datetime(1601,1,1)+timedelta(microseconds=value//10)).strftime('%Y-%m-%d')
        except (TypeError,OverflowError,ValueError):return 'невідома'
    current_version=engine.version_tuple(d.get('Version'))
    note=(f'Windows: INF {path.name}; встановлено {version_text(current_version) or "невідомо"} ({fmt_date(current_date)}), '
          f'пакет {version_text(version)} ({fmt_date(date)}); ранг 0x{rank:08X}; встановлений '
          +(f'0x{current_rank:08X}' if current_rank is not None else 'невідомий'))
    if state=='current':
        note+='; '+('та сама версія' if current_version==version else 'пакет старіший — не оновлюємо')
    elif state=='outdated':note+='; новіша версія та прийнятний ранг'
    elif state=='missing':note+='; відсутній драйвер'
    elif current_rank is None or current_date is None or not current_version:note+='; дані встановленого драйвера неповні'
    elif rank>current_rank:note+='; гірший ранг — не встановлюємо'
    elif rank==current_rank and date<current_date:note+='; старіша дата — не встановлюємо'""")
# Do not replace a positively verified inventory status with an ambiguous
# result from a second source. Keep the per-package result in its own row.
replace('server.py',"""        if result and d:mark_device(d,result['status'],result['version'],row['source'],note)""","""        if result and d:
            previous=d.get('DriverStatus')
            if previous not in ('outdated','current') or result['status']=='outdated' and (
                    previous!='outdated' or (engine.version_tuple(result['version']) or ())>(engine.version_tuple(d.get('AvailableVersion')) or ())):
                mark_device(d,result['status'],result['version'],row['source'],note)""")
replace('server.py',"log(row['name']+': '+note)","log(row['source']+' · '+row['name']+': '+note)")
replace('DriverFinderByFilonenko.html','Версія 0.7.18 TURBO · Windows x64','Версія 0.7.19 TURBO · Windows x64')
(root/'test_catalog_preflight.py').write_text(r'''import unittest
from unittest.mock import patch
import mscatalog,driver_status
from pathlib import Path
import tempfile
ID=r'PCI\VEN_8086&DEV_0412'
SUB=ID+r'&SUBSYS_04121849'
OTHER=ID+r'&SUBSYS_2B36103C'
GUID='8fdc8256-e39c-4706-aa14-ca85037e378d'
GUID2='106e7335-92d2-4b1e-9115-99069ca4c9cc'
RAW='<p>Architecture: AMD64</p><p>Supported products: Windows 10 and later drivers</p><p>Supported languages: all</p><p>Driver Provider: Intel Corporation</p><p>Version: 20.19.15.4835</p><h3>Supported Hardware IDs</h3><p>'+ID.replace('&','&amp;')+'</p><h3>Supported Update IDs</h3>'+GUID
class PreflightTests(unittest.TestCase):
    def test_metadata_and_exact_match(self):
        d={'Ids':[SUB,ID]}
        meta=mscatalog.parse_details(RAW)
        self.assertEqual(meta['version'],'20.19.15.4835')
        self.assertEqual(mscatalog.preflight(d,meta,'windows-10-x64'),'')
        self.assertIn('архітектура',mscatalog.preflight(d,dict(meta,architecture='X86'),'windows-10-x64'))
        self.assertIn('немає точного',mscatalog.preflight(d,dict(meta,ids=[OTHER]),'windows-10-x64'))
        self.assertIn('ОС',mscatalog.preflight(d,meta,'windows-11-x64'))
    def test_skip_wrong_oem_then_match(self):
        meta=mscatalog.parse_details(RAW)
        with tempfile.TemporaryDirectory() as td:
            probe=driver_status.Probe(td,lambda:False,lambda x:None)
            with patch.object(mscatalog,'details',side_effect=[dict(meta,ids=[OTHER]),meta]),patch('time.sleep'):
                rows=list(mscatalog.matching_details({'Ids':[SUB,ID]},[{'id':GUID2},{'id':GUID}],'windows-10-x64',probe,lambda x:None))
            self.assertEqual([r[0]['id'] for r in rows],[GUID])
    def test_missing_details_are_not_compatible(self):
        with self.assertRaises(ValueError):mscatalog.parse_details('<p>Intel driver</p>')
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=19
    v['StringFileInfo'][key]='0.7.19.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.19: preflight Microsoft architecture and supported IDs, bounded alternative selection and explicit comparison diagnostics.')
