"""v0.7.18: Windows-native driver matching and full ZIP/CAB package verification."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

(root/'winmatch.py').write_text(r'''"""Read-only SetupAPI matching against an existing device, no driver staging."""
import ctypes as c
from ctypes import wintypes as w
import uuid
from pathlib import Path
D=w.DWORD;P=c.c_void_p;U=c.c_size_t;W=w.WCHAR
class Guid(c.Structure):
    _fields_=[('a',D),('b',w.WORD),('d',w.WORD),('e',c.c_ubyte*8)]
class Device(c.Structure):
    _fields_=[('size',D),('guid',Guid),('devinst',D),('reserved',U)]
class Params(c.Structure):
    _fields_=[('size',D),('flags',D),('flagsEx',D),('parent',P),('callback',P),
              ('context',P),('queue',P),('classReserved',U),('reserved',D),('path',W*260)]
class Driver(c.Structure):
    _fields_=[('size',D),('type',D),('reserved',U),('description',W*256),
              ('manufacturer',W*256),('provider',W*256),('date',w.FILETIME),('version',c.c_uint64)]
class Rank(c.Structure):
    _fields_=[('size',D),('rank',D),('flags',D),('private',U),('reserved',D)]
class Key(c.Structure):
    _fields_=[('guid',Guid),('pid',D)]
def sized(t):
    v=t();v.size=c.sizeof(t);return v
def filetime(t):return (t.dwHighDateTime<<32)|t.dwLowDateTime
def unpack_version(v):return tuple((v>>shift)&65535 for shift in (48,32,16,0))
def compare(rank,date,version,installed_rank,installed_date,installed_version):
    if installed_rank is None or installed_date is None or installed_version is None:return 'unknown'
    # Never recommend numeric downgrades even if Windows would prefer the package.
    if version<=installed_version:return 'current'
    if rank>installed_rank or rank==installed_rank and date<installed_date:return 'unknown'
    return 'outdated'
def query(instance,files):
    """Returns installed rank/date and best Windows match for each local INF."""
    api=c.WinDLL('setupapi',use_last_error=True)
    def fn(name,result,args):
        f=getattr(api,name);f.restype=result;f.argtypes=args;return f
    create=fn('SetupDiCreateDeviceInfoList',P,[P,P])
    destroy=fn('SetupDiDestroyDeviceInfoList',w.BOOL,[P])
    open_dev=fn('SetupDiOpenDeviceInfoW',w.BOOL,[P,w.LPCWSTR,P,D,P])
    prop=fn('SetupDiGetDevicePropertyW',w.BOOL,[P,P,P,P,P,D,P,D])
    get_params=fn('SetupDiGetDeviceInstallParamsW',w.BOOL,[P,P,P])
    set_params=fn('SetupDiSetDeviceInstallParamsW',w.BOOL,[P,P,P])
    build=fn('SetupDiBuildDriverInfoList',w.BOOL,[P,P,D])
    enum=fn('SetupDiEnumDriverInfoW',w.BOOL,[P,P,D,D,P])
    ranker=fn('SetupDiGetDriverInstallParamsW',w.BOOL,[P,P,P,P])
    clear=fn('SetupDiDestroyDriverInfoList',w.BOOL,[P,P,D])
    h=create(None,None)
    if not h or h==c.c_void_p(-1).value:raise c.WinError(c.get_last_error())
    dev=sized(Device);out=[]
    try:
        if not open_dev(h,instance,None,0,c.byref(dev)):raise c.WinError(c.get_last_error())
        def property_value(pid,t,typ):
            k=Key(Guid.from_buffer_copy(uuid.UUID('a8b865dd-2e3d-4094-ad97-e593a70c75d6').bytes_le),pid)
            value=t();kind=D();need=D()
            if prop(h,c.byref(dev),c.byref(k),c.byref(kind),c.byref(value),c.sizeof(value),c.byref(need),0) and kind.value==typ:
                return value.value
        installed_rank=property_value(14,D,7)
        installed_date=property_value(2,c.c_uint64,16)
        for path in files:
            p=Path(path).resolve()
            if len(str(p))>=260:continue
            params=sized(Params)
            if not get_params(h,c.byref(dev),c.byref(params)):raise c.WinError(c.get_last_error())
            params.flags|=0x10000|0x800000 # DI_ENUMSINGLEINF | DI_QUIETINSTALL
            params.flagsEx|=0x800 # DI_FLAGSEX_ALLOWEXCLUDEDDRVS
            params.path=str(p)
            if not set_params(h,c.byref(dev),c.byref(params)):raise c.WinError(c.get_last_error())
            try:
                if not build(h,c.byref(dev),2):continue # SPDIT_COMPATDRIVER
                for i in range(256):
                    drv=sized(Driver)
                    if not enum(h,c.byref(dev),2,i,c.byref(drv)):break
                    rank=sized(Rank)
                    if ranker(h,c.byref(dev),c.byref(drv),c.byref(rank)):
                        out.append((rank.rank,filetime(drv.date),unpack_version(drv.version),p,drv.provider))
            finally:clear(h,c.byref(dev),2)
        return installed_rank,installed_date,out
    finally:destroy(h)
''',encoding='utf-8')

(root/'cabpackage.py').write_text(r'''"""Download one public Microsoft CAB and extract via a restricted SetupAPI callback."""
import ctypes as c,json,html,re
from ctypes import wintypes as w
from pathlib import Path
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
import mscatalog

HOSTS={'download.windowsupdate.com','www.download.windowsupdate.com','catalog.s.download.windowsupdate.com','catalog.sf.dl.delivery.mp.microsoft.com'}
MAX=512*1024**2
def allowed(url):
    try:
        u=urlsplit(url)
        return u.scheme=='https' and u.hostname in HOSTS and not u.username and not u.password and u.port in (None,443) and u.path.lower().endswith('.cab')
    except (ValueError,TypeError):return False
class Redirect(HTTPRedirectHandler):
    def __init__(self,validator):self.validator=validator
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not self.validator(newurl):raise ValueError('Стороннє перенаправлення CAB')
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def links(raw):
    urls=[]
    for value in re.findall(r"downloadInformation\[\d+\]\.files\[\d+\]\.url\s*=\s*['\"]([^'\"]+)['\"]",raw,re.I):
        value=html.unescape(value)
        if value.startswith('http://'):value='https://'+value[7:]
        if allowed(value) and value not in urls:urls.append(value)
    return urls
def resolve(guid):
    if not isinstance(guid,str) or not re.fullmatch(mscatalog.UUID,guid,re.I):raise ValueError('Некоректний UpdateID')
    url='https://'+mscatalog.HOST+'/DownloadDialog.aspx'
    body=urlencode({'updateIDs':json.dumps([{'size':0,'updateID':guid,'uidInfo':guid}])}).encode()
    with build_opener(Redirect(lambda u:u==url)).open(Request(url,data=body,headers={'User-Agent':'DriverFinder/0.7.18','Content-Type':'application/x-www-form-urlencoded'}),timeout=20) as r:
        raw=r.read(2*1024**2+1)
        if len(raw)>2*1024**2:raise ValueError('Завелика відповідь Microsoft')
    urls=links(raw.decode('utf-8',errors='replace'))
    if len(urls)!=1:raise ValueError('Microsoft Catalog: потрібен один однозначний CAB; знайдено '+str(len(urls)))
    return urls[0]
def download(url,dest,progress):
    if not allowed(url):raise ValueError('Недозволений CAB URL')
    dest=Path(dest);part=dest.with_suffix('.part')
    try:
        with build_opener(Redirect(allowed)).open(Request(url,headers={'User-Agent':'DriverFinder/0.7.18'}),timeout=30) as r,part.open('xb') as f:
            total=int(r.headers.get('Content-Length') or 0)
            first=r.read(4)
            if first!=b'MSCF':raise ValueError('Відповідь не є CAB')
            f.write(first);done=4;progress(done,total)
            while True:
                chunk=r.read(256*1024)
                if not chunk:break
                done+=len(chunk)
                if done>MAX or total>MAX:raise ValueError('CAB перевищує 512 МБ')
                f.write(chunk);progress(done,total)
            if total and done!=total:raise ValueError('Неповне завантаження CAB')
        part.rename(dest)
    finally:
        if part.exists():part.unlink()

def member_path(name):
    parts=name.replace('\\','/').split('/')
    reserved=re.compile(r'^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]|CONIN\$|CONOUT\$)(\.|$)',re.I)
    if not parts or any(not x or x in ('.','..') or x.endswith(('.', ' ')) or reserved.match(x) or re.search(r'[<>:"|?*\x00-\x1f]',x) for x in parts):
        raise ValueError('Небезпечний шлях у CAB')
    return parts

def extract(archive,dest):
    dest=Path(dest).resolve();dest.mkdir();seen=set();total=0;failure=[]
    class File(c.Structure):
        _fields_=[('name',w.LPCWSTR),('size',w.DWORD),('error',w.DWORD),('date',w.WORD),('time',w.WORD),('attr',w.WORD),('target',w.WCHAR*260)]
    class Paths(c.Structure):
        _fields_=[('target',w.LPCWSTR),('source',w.LPCWSTR),('error',w.UINT),('flags',w.DWORD)]
    callback_type=c.WINFUNCTYPE(w.UINT,c.c_void_p,w.UINT,c.c_size_t,c.c_size_t)
    @callback_type
    def callback(ctx,event,a,b):
        nonlocal total
        try:
            if event==0x12:raise ValueError('Багатотомний CAB не підтримується')
            if event==0x13:
                error=Paths.from_address(a).error
                if error:raise OSError(error,'Помилка розпакування CAB')
                return 0
            if event!=0x11:return 0
            item=File.from_address(a);parts=member_path(item.name)
            key='/'.join(parts).casefold();total+=item.size
            if key in seen or len(seen)>=12000 or total>3*1024**3 or item.attr&0x400:raise ValueError('CAB: ліміт або небезпечний запис')
            seen.add(key)
            target=dest.joinpath(*parts)
            if len(str(target))>=260 or target.exists():raise ValueError('CAB: неприпустимий цільовий шлях')
            target.parent.mkdir(parents=True,exist_ok=True);item.target=str(target)
            return 1 # FILEOP_DOIT
        except Exception as e:
            failure.append(str(e))
            return 0 if event==0x11 else 13
    api=c.WinDLL('setupapi',use_last_error=True).SetupIterateCabinetW
    api.argtypes=[w.LPCWSTR,w.DWORD,callback_type,c.c_void_p];api.restype=w.BOOL
    ok=api(str(archive),0,callback,None)
    if failure:raise ValueError(failure[0])
    if not ok:raise c.WinError(c.get_last_error())
''',encoding='utf-8')

# Actual devices are marked by the Windows inventory, never by HTTP clients.
replace('catalog.py','Instance=$_.PNPDeviceID; Class=', 'Instance=$_.PNPDeviceID; NativeMatch=$true; Class=')
replace('engine.py','def inf_match(p,hwids):','def inf_match(p,hwids,native=False):')
replace('engine.py','    if not ranked: return None','    if not ranked and not native: return None')
replace('engine.py','return min(ranked),[p.parent/v for v in set(cats)]','return min(ranked) if ranked else 0,[p.parent/v for v in set(cats)]')

replace('driver_status.py','import catalog,engine','import catalog,engine,winmatch,cabpackage')
replace('driver_status.py','    current=engine.version_tuple(d.get(\'Version\'))\n    rows=[]', '''    if d.get('NativeMatch'):
        return choose_native(d,files)
    current=engine.version_tuple(d.get('Version'))
    rows=[]''')
replace('driver_status.py','class Probe:', '''def choose_native(d,files):
    files=list(dict.fromkeys(files))
    if not files:return None,'Архів не містить INF'
    if len(files)>512:return None,'Забагато INF для перевірки Windows'
    # Ask Windows for decorated model/architecture/OS selection and actual
    # device ranking. Do not treat search-only aliases as compatibility.
    try:current_rank,current_date,rows=winmatch.query(d['Instance'],files)
    except Exception as e:return None,'SetupAPI: '+str(e)[:180]
    if not rows:return None,f'Windows не знайшла сумісного INF серед {len(files)} файлів'
    rows.sort(key=lambda r:(r[0],-r[1],tuple(-x for x in r[2])))
    rank,date,version,path,provider=rows[0]
    state='missing' if d.get('Code')==28 else winmatch.compare(rank,date,version,current_rank,current_date,engine.version_tuple(d.get('Version')))
    note=f'Windows: INF {path.name}; ранг 0x{rank:08X}; встановлений '+(f'0x{current_rank:08X}' if current_rank is not None else 'невідомий')
    result={'version':version_text(version),'status':state,'path':path,'provider':provider,'rank':rank}
    guard=engine.inf_match(path,engine.ids(d),native=True)
    if not guard or (d.get('Code')!=28 and engine.inf_class(path)!=str(d.get('Class') or '').lower()):
        result['status']='unknown'
        return result,note+'; сумісний за Windows, але обмеження безпеки INF/CAT потребують ручної перевірки'
    if d.get('Code')!=28 and (not provider_key(provider) or provider_key(provider)!=provider_key(d.get('Provider'))):
        result['status']='unknown'
        return result,note+'; постачальники різні'
    if state in ('outdated','missing'):
        for cat in guard[1]:
            try:
                if not engine.ps('signature','-FilePath',cat).get('ok'):raise ValueError('CAT не підтверджено')
            except Exception as e:
                result['status']='unknown';return result,note+'; '+str(e)[:160]
    return result,note

class Probe:''')
# Explicit checks use complete packages; light background scan still only
# materializes INF/CAT. Bound complete archives and total expansion.
replace('driver_status.py','def __init__(self,root,stop,emit,max_archive=MAX_ARCHIVE,max_download=MAX_DOWNLOAD):','def __init__(self,root,stop,emit,max_archive=MAX_ARCHIVE,max_download=MAX_DOWNLOAD,full=False):')
replace('driver_status.py','self.max_archive=max_archive;self.max_download=max_download','self.max_archive=max_archive;self.max_download=max_download;self.full=full')
replace('driver_status.py','def files(self,url):','def files(self,url,source="dp"):')
replace('driver_status.py',"archive=folder/'driver.zip';last=0","archive=folder/('driver.cab' if source=='mscab' else 'driver.zip');last=0")
replace('driver_status.py','            catalog.download_zip(url,archive,progress)\n            with zipfile.ZipFile(archive) as z:', '''            if source=='mscab':
                cabpackage.download(url,archive,progress)
                target=folder/'package';cabpackage.extract(archive,target)
                files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
                self.expanded+=sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
                if self.expanded>3*1024**3:raise ValueError('Ліміт повного розпакування')
                self.cache[url]=(files,'');return self.cache[url]
            catalog.download_zip(url,archive,progress)
            if self.full:
                target=folder/'package';engine.safe_extract(archive,target)
                files=[p for p in target.rglob('*') if p.is_file() and p.suffix.lower()=='.inf']
                self.expanded+=sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
                if self.expanded>3*1024**3:raise ValueError('Ліміт повного розпакування')
                self.cache[url]=(files,'');return self.cache[url]
            with zipfile.ZipFile(archive) as z:''')
# Install path revalidates fresh hardware, native rank, provider, CAT and
# scanned version. PnPUtil remains non-forcing and performs package validation.
replace('engine.py',"        else:\n            emit('Завантаження ZIP',0)","""        elif row.get('source')=='mscab':
            import cabpackage
            archive=base/'driver.cab'
            emit('Завантаження Microsoft CAB',0)
            cabpackage.download(row['url'],archive,lambda done,total:emit('Завантаження Microsoft CAB',min(100,int(100*done/total)) if total else None))
            cabpackage.extract(archive,unpacked)
            files=(p for p in unpacked.rglob('*') if p.suffix.lower()=='.inf' and p.is_file())
        else:
            emit('Завантаження ZIP',0)""")
replace('engine.py','        candidates=[]\n        for p in files:', '''        if device.get('NativeMatch'):
            import driver_status
            selected,note=driver_status.choose(device,list(files))
            if not selected or selected['status'] not in ('outdated','missing') or (row.get('expected_version') and selected['version']!=row['expected_version']):
                return {'outcome':'skip','message':note}
            files=[selected['path']]
        candidates=[]
        for p in files:''')
replace('engine.py','            m=inf_match(p,hwids)','            m=inf_match(p,hwids,native=bool(device.get("NativeMatch")))')
# Microsoft matches become explicit checkable rows (not auto-install offers).
replace('server.py','import mscatalog','import mscatalog,cabpackage')
replace('server.py',"""                    d['MicrosoftCatalog']=rows[:25]
                    d['MicrosoftQuery']=hwid
                break""","""                    d['MicrosoftCatalog']=rows[:25]
                    d['MicrosoftQuery']=hwid
                if d.get('Instance') and (d.get('Code')==28 or engine.dp_update_allowed(d)) and not engine.RISK.search(d.get('Name') or ''):
                    # Only one recommended review row per device; the other
                    # first-page variants remain visible in Hardware.
                    target=catalog.default_os()
                    os_name='windows 11' if target=='windows-11-x64' else 'windows 10'
                    compatible=[r for r in rows if os_name in r['products'].casefold() and r.get('driverVersion')]
                    if compatible:
                        r=compatible[0];key=secrets.token_hex(8)
                        publish({'key':key,'source':'Microsoft Catalog','name':d.get('Name') or r['title'],'provider':r['title'].split(' - ')[0],
                                 'hwid':hwid,'version':str(d.get('Version') or '—')+' → '+r['driverVersion'],'status':'review',
                                 'message':'Запис Microsoft Catalog; завантажте CAB для перевірки Windows','allowed':False,'canCheck':True},
                                {'source':'mscab','instance':d['Instance'],'updateid':r['id']})
                break""")
replace('server.py','            files,note=probe.files(private[\'url\'])', '''            if private['source']=='mscab' and not private.get('url'):
                private['url']=cabpackage.resolve(private['updateid'])
            files,note=probe.files(private['url'],private['source'])''')
replace('server.py','max_archive=256*1024**2,max_download=256*1024**2)','max_archive=512*1024**2,max_download=512*1024**2,full=True)')
replace('server.py','max_archive=256*1024**2,max_download=512*1024**2)','max_archive=512*1024**2,max_download=768*1024**2,full=True)')
p=root/'server.py';s=p.read_text(encoding='utf-8')
s=s.replace("PRIVATE.get(key,{}).get('source')=='dp'","PRIVATE.get(key,{}).get('source') in ('dp','mscab')").replace("PRIVATE.get(key,{}).get('source')!='dp'","PRIVATE.get(key,{}).get('source') not in ('dp','mscab')").replace("PRIVATE.get(r['key'],{}).get('source')=='dp'","PRIVATE.get(r['key'],{}).get('source') in ('dp','mscab')")
s=s.replace("result['version'],'DriverFinder',note)","result['version'],row['source'],note)") if False else s
s=s.replace("if result and d:mark_device(d,result['status'],result['version'],'DriverFinder',note)","if result and d:mark_device(d,result['status'],result['version'],row['source'],note)")
p.write_text(s,encoding='utf-8')
replace('server.py',"row_status(key,status='working',canCheck=False,message='Завантаження ZIP для перевірки')","row_status(key,status='working',canCheck=False,message='Повне завантаження пакета для перевірки Windows')")
replace('DriverFinderByFilonenko.html','Завантажити знайдені ZIP лише для перевірки версій (до 512 МБ)?','Завантажити знайдені ZIP/CAB для перевірки Windows (до 768 МБ)?')
replace('DriverFinderByFilonenko.html','Версія 0.7.17 TURBO · Windows x64','Версія 0.7.18 TURBO · Windows x64')
(root/'test_native_packages.py').write_text(r'''import unittest, tempfile,os,subprocess
from pathlib import Path
import winmatch,cabpackage

class NativePackageTests(unittest.TestCase):
    def test_comparison(self):
        self.assertEqual(winmatch.compare(10,200,(2,0,0,0),10,100,(1,0,0,0)),'outdated')
        self.assertEqual(winmatch.compare(11,200,(2,0,0,0),10,100,(1,0,0,0)),'unknown')
        self.assertEqual(winmatch.compare(10,50,(2,0,0,0),10,100,(1,0,0,0)),'unknown')
        self.assertEqual(winmatch.compare(10,200,(1,0,0,0),10,100,(2,0,0,0)),'current')
        self.assertEqual(winmatch.compare(10,200,(2,0,0,0),None,100,(1,0,0,0)),'unknown')
    def test_links_and_paths(self):
        u='https://catalog.s.download.windowsupdate.com/d/msdownload/update/driver/a.cab'
        self.assertEqual(cabpackage.links("downloadInformation[0].files[0].url = '"+u+"';"),[u])
        self.assertFalse(cabpackage.allowed(u.replace('windowsupdate.com','windowsupdate.com.evil')))
        self.assertEqual(cabpackage.member_path(r'folder\a.inf'),['folder','a.inf'])
        for s in ('../a.inf','C:/a.inf','CON.txt','a:stream','/x.inf'):
            with self.assertRaises(ValueError):cabpackage.member_path(s)
    @unittest.skipUnless(os.name=='nt','Windows CAB integration')
    def test_windows_cab_extraction(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);f=p/'sample.inf';f.write_text('[Version]')
            exe=Path(os.environ['SystemRoot'])/'System32/makecab.exe'
            cab=p/'sample.cab'
            subprocess.run([str(exe),str(f),str(cab)],check=True,capture_output=True)
            cabpackage.extract(cab,p/'extracted')
            self.assertEqual((p/'extracted/sample.inf').read_text(),'[Version]')
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=18
    v['StringFileInfo'][key]='0.7.18.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.18: native Windows compatibility/rank, full package checks and Microsoft CAB downloads.')
