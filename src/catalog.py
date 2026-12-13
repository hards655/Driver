# -*- coding: utf-8 -*-
"""Read-only Windows hardware scanner and public DriverPack catalog client."""
import html, json, os, platform, queue, re, subprocess, threading, time, webbrowser
from pathlib import Path
from urllib.parse import quote, urlsplit, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from html.parser import HTMLParser

CATALOG = 'https://driverpack.io/en/hwids/'
OS_CHOICES = ('windows-11-x64','windows-10-x64','windows-10-x86','windows-8.1-x64','windows-8.1-x86','windows-7-x64','windows-7-x86')
ID_RE = re.compile(r'[A-Za-z0-9_.-]+\\[A-Za-z0-9_&.+{}#\\-]+\Z')
URL_RE = re.compile(r'https://dl\.driverpack\.io/driverpacks/repack/[^\s<>"\'\\]+?\.zip(?=[\s<>"\'\\?,;\]]|$)', re.I)

def catalog_url(hwid, target):
    if not ID_RE.fullmatch(hwid) or target not in OS_CHOICES:
        raise ValueError('Некоректний Hardware ID або версія Windows')
    return CATALOG + quote(hwid, safe='') + '?os=' + target

def allowed(url, archive=False):
    u = urlsplit(url)
    if u.scheme != 'https' or u.username or u.password or u.port not in (None,443): return False
    if archive:
        return u.hostname == 'dl.driverpack.io' and u.path.startswith('/driverpacks/repack/') and u.path.lower().endswith('.zip')
    m=re.fullmatch(r'/[a-z]{2}(?:-[a-z0-9]{2,3})?/hwids/([^/]+)/?',u.path,re.I)
    if u.hostname!='driverpack.io' or not m or not ID_RE.fullmatch(unquote(m[1])):return False
    return not u.query or any(u.query=='os='+target for target in OS_CHOICES)

class RestrictedRedirect(HTTPRedirectHandler):
    def __init__(self, archive): self.archive = archive
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, self.archive): raise ValueError('Заблоковано стороннє перенаправлення')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def public_listing_url(url):
    if not allowed(url):raise ValueError('Неприпустима адреса каталогу')
    path=urlsplit(url).path
    hwid=unquote(path.rstrip('/').rsplit('/',1)[-1])
    if not ID_RE.fullmatch(hwid):raise ValueError('Некоректний Hardware ID')
    return 'https://driverpack.io/ru/hwids/'+quote(hwid,safe='')

def request(url, archive=False):
    if not allowed(url, archive): raise ValueError('Неприпустима адреса')
    # The listing has all OS cards; select by explicit OS and DeviceID.
    # Archive requests retain their original URL and behavior.
    if not archive:url=public_listing_url(url)
    return build_opener(RestrictedRedirect(archive)).open(Request(url, headers={'User-Agent':'DriverFinder/0.7.26 (public driver lookup)','Accept':'*/*'}), timeout=20)

class Visible(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.parts=[]; self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'): self.hidden += 1
        if tag in ('p','div','br','li','tr','h1','h2','dt','dd'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script','style') and self.hidden: self.hidden -= 1
        if tag in ('p','div','li','tr','h1','h2','dt','dd'): self.parts.append('\n')
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)

def parse_page(raw, hwid):
    p=Visible(); p.feed(raw); visible=' '.join(''.join(p.parts).split())
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog', visible, re.I): return [], visible
    if hwid.upper() not in visible.upper(): return [], visible
    # Only accept ZIP links from the observed DriverPack repack CDN. No EXEs.
    decoded=html.unescape(raw).replace('\\/','/').replace('\\u002F','/').replace('\\u002f','/').replace('\\u0026','&')
    class ZipAnchors(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True);self.urls=[]
        def handle_starttag(self,tag,attrs):
            if tag not in ('a','button','input'):return
            for key,value in attrs:
                if key not in ('href','data-href','data-url','data-download-url') or not isinstance(value,str):continue
                value=value.strip()
                if value.startswith('//dl.driverpack.io/'):value='https:'+value
                try:
                    if allowed(value,True):self.urls.append(value)
                except (ValueError,TypeError):pass
    anchors=ZipAnchors();anchors.feed(raw)
    links=[]
    for u in anchors.urls+URL_RE.findall(visible)+URL_RE.findall(decoded):
        try:
            if allowed(u,True) and u not in links:links.append(u)
        except (ValueError,TypeError):pass
    return links, visible

def _legacy_page_metadata(raw,hwid,target):
    p=Visible();p.feed(raw)
    visible=' '.join(' '.join(p.parts).split())
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog',visible,re.I):return {}
    if not re.search(r'(?<![A-Z0-9_])'+re.escape(hwid)+r'(?![A-Z0-9_&.\\-])',visible,re.I):return {}
    os_name=target.replace('windows-','Windows ').replace('-',' ')
    # Require the selected package's OS field, not the list in the selector.
    if not re.search(r'Operating Systems?\s*:\s*'+re.escape(os_name)+r'\b',visible,re.I):return {}
    ver=re.search(r'\bVersion\s*:\s*(\d{1,5}(?:\.\d{1,5}){1,3})\s*(?:\(\s*recommended\s*\))?',visible,re.I)
    if not ver:return {}
    def field(pattern):
        m=re.search(pattern,visible,re.I)
        return m[1].strip()[:160] if m else ''
    return {'version':ver[1],
            'date':field(r'\bDate\s*:\s*(\d{1,2}\.\d{1,2}\.\d{4})'),
            'provider':field(r'\bManufacturer\s*:\s*(.{1,150}?)(?=\s+(?:Operating Systems?|Device ID|File\s*\*?\.inf|Category)\s*:|$)'),
            'inf':field(r'\bFile\s*\*?\.inf\s*:\s*([A-Z0-9_.-]+\.inf)\b'),
            'os':os_name}

class PackageText(Visible):
    """Preserve the association between visible fields and real ZIP anchors."""
    def handle_starttag(self,tag,attrs):
        super().handle_starttag(tag,attrs)
        if self.hidden or tag not in ('a','button','input'):return
        for key,value in attrs:
            if key not in ('href','data-href','data-url','data-download-url') or not isinstance(value,str):continue
            value=value.strip()
            if value.startswith('//dl.driverpack.io/'):value='https:'+value
            try:
                if allowed(value,True):self.parts.extend(['\n ',value,' \n'])
            except (ValueError,TypeError):pass

def package_records(raw,hwid,target):
    parser=PackageText();parser.feed(raw)
    visible=' '.join(' '.join(parser.parts).split())
    if re.search(r'were not found in the catalog|drivers (?:were )?not found in the catalog|не найден[ыо] в каталоге|не знайдено в каталозі',visible,re.I):return [],False
    if not re.search(r'(?<![A-Z0-9_])'+re.escape(hwid)+r'(?![A-Z0-9_&.\\-])',visible,re.I):return [],False
    blocks=list(re.finditer(r'(?<![\w])(?:Version|Версия|Версія)\s*:\s*(\d{1,5}(?:\.\d{1,5}){1,3})\b',visible,re.I))
    rows=[];structured=False
    os_name=target.replace('windows-','Windows ').replace('-',' ')
    labels=r'(?:Version|Версия|Версія|Date|Дата|Device type|Тип устройства|Тип пристрою|Manufacturer|Производитель|Виробник|Operating Systems?|Операционные системы|Операційні системи|Device\s*ID|(?:File|Файл)\s*\*?\.inf|Section|Раздел|Розділ)\s*:'
    for i,m in enumerate(blocks):
        block=visible[m.end():blocks[i+1].start() if i+1<len(blocks) else len(visible)]
        def field(label):
            hit=re.search(r'(?:'+label+r')\s*:\s*(.*?)(?=\s+'+labels+r'|\s+https://|\s+(?:Download driver|Скачать драйвер|Завантажити драйвер)|$)',block,re.I)
            return hit[1].strip()[:500] if hit else ''
        hid=field(r'Device\s*ID')
        systems=field(r'Operating Systems?|Операционные системы|Операційні системи')
        if hid and systems:structured=True
        # Explicit ID in each card, not the page heading alone.
        if hid.casefold()!=hwid.casefold():continue
        if not re.search(r'(?<!\w)'+re.escape(os_name)+r'(?![\w.])',systems,re.I):continue
        inf_hit=re.search(r'(?:File|Файл)\s*\*?\.inf\s*:\s*([A-Z0-9_.-]+\.inf)\b',block,re.I)
        if not inf_hit:continue
        inf=inf_hit[1]
        section=field(r'Section|Раздел|Розділ')
        if target.endswith('-x64') and re.search(r'\.NT(?:x86|arm64)(?:\.|$)',section,re.I):continue
        if target.endswith('-x86') and re.search(r'\.NT(?:amd64|arm64)(?:\.|$)',section,re.I):continue
        links=[]
        for url in URL_RE.findall(block):
            if allowed(url,True) and url not in links:links.append(url)
        rows.append({'version':m[1],'date':field('Date|Дата')[:40],
                     'provider':field('Manufacturer|Производитель|Виробник')[:160],
                     'inf':inf,'section':section[:160],'os':os_name,
                     'recommended':bool(re.match(r'\s*\(\s*(?:recommended|рекомендуемая|рекомендована)\s*\)',block,re.I)),
                     'links':links})
    rows.sort(key=lambda r:(r['recommended'],tuple(map(int,r['version'].split('.')))),reverse=True)
    return rows,structured

def page_metadata(raw,hwid,target):
    rows,structured=package_records(raw,hwid,target)
    if not structured:return _legacy_page_metadata(raw,hwid,target)
    if not rows:return {}
    # Prefer a candidate whose own card has exactly one ZIP anchor.
    row=next((r for r in rows if len(r['links'])==1),rows[0])
    meta={k:v for k,v in row.items() if k not in ('links','recommended')}
    meta['zip']=row['links'][0] if len(row['links'])==1 else ''
    meta['structured']=True
    return meta

def preferred_links(links,meta):
    if len(links)<2 or not meta.get('version'):return links
    pattern=r'(?<![0-9.])'+re.escape(meta['version'])+r'(?![0-9.])'
    matches=[u for u in links if re.search(pattern,urlsplit(u).path)]
    return matches if len(matches)==1 else links

PUBLIC_ZIPS={
    (r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892','windows-10-x64'): {
        'url':'https://dl.driverpack.io/driverpacks/repack/Sounds_Realtek/Realtek/FORCED/10x64/9273_Conexant/Realtek-FORCED-10x64-9273_Conexant-drp.zip',
        'version':'6.0.9273.1','date':'25.11.2021','provider':'Realtek',
        'inf':'HDXRT.inf','os':'Windows 10 x64','section':'AzaliaManufacturerID.NTamd64.6.0',
        'origin':'Збережене публічне посилання; перевірена сторінка /ru/hwids, актуальність не підтверджена',
        'listing':'https://driverpack.io/ru/hwids/HDAUDIO%5CFUNC_01%26VEN_10EC%26DEV_0892',
    },
    (r'PCI\VEN_8086&DEV_0412','windows-10-x64'): {
        'url':'https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip',
        'version':'20.19.15.5171','date':'04.11.2020','provider':'Intel Corporation',
        'inf':'igdlh64.inf','os':'Windows 10 x64','origin':'Збережене публічне посилання; актуальність не підтверджена',
    },
}

def public_index(target):
    cache={}
    for (hwid,os_target),entry in PUBLIC_ZIPS.items():
        if os_target!=target or not allowed(entry['url'],True):continue
        page=catalog_url(hwid,target)
        cache[page]=[entry['url']]
        cache[('meta',page)]=dict({k:v for k,v in entry.items() if k!='url'},zip=entry['url'])
    return cache

def default_os():
    arch=os.environ.get('PROCESSOR_ARCHITEW6432',os.environ.get('PROCESSOR_ARCHITECTURE','')).upper()
    if arch == 'ARM64': return ''
    bits='x64' if arch=='AMD64' or platform.machine().lower() in ('amd64','x86_64') else 'x86'
    try:
        import sys
        v=sys.getwindowsversion(); ver='11' if v.build>=22000 else '10' if v.major>=10 else '8.1' if v.minor==3 else '7'
    except AttributeError: ver='11'
    value=f'windows-{ver}-{bits}'
    return value if value in OS_CHOICES else ''

def scan_devices():
    if os.name!='nt': raise RuntimeError('Сканування доступне лише у Windows')
    ps=r'''$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); $signed=@{}; Get-CimInstance Win32_PnPSignedDriver | ForEach-Object { if($_.DeviceID){$signed[$_.DeviceID]=$_} }; $rows=@(Get-CimInstance Win32_PnPEntity | Where-Object {$_.Present -eq $true -and $_.HardwareID} | ForEach-Object { [pscustomobject]@{ Name=$_.Name; Instance=$_.PNPDeviceID; NativeMatch=$true; Class=$_.PNPClass; ClassGuid=$_.ClassGuid; Ids=@($_.HardwareID); Code=$_.ConfigManagerErrorCode; Version=$signed[$_.PNPDeviceID].DriverVersion; Provider=$signed[$_.PNPDeviceID].DriverProviderName; Inf=$signed[$_.PNPDeviceID].InfName; CompatibleIds=@($_.CompatibleID) } }); ConvertTo-Json -InputObject $rows -Depth 4 -Compress'''
    exe=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    out=subprocess.run([str(exe),'-NoProfile','-NonInteractive','-Command',ps],capture_output=True,timeout=90,creationflags=subprocess.CREATE_NO_WINDOW)
    if out.returncode: raise RuntimeError(out.stderr.decode('utf-8',errors='replace')[:600])
    return normalize_devices(json.loads(out.stdout.decode('utf-8-sig') or '[]'))

# Problem codes that mean "no usable driver": not configured (1), reinstall
# required (18), no driver (28), failed to load (31/39), ...
NO_DRIVER_CODES={1,18,28,31,37,39,40,41}
def normalize_devices(rows):
    if isinstance(rows,dict):rows=[rows]
    out=[]
    for d in rows or []:
        if not isinstance(d,dict):continue
        for key in ('Ids','CompatibleIds'):
            v=d.get(key)
            d[key]=[v] if isinstance(v,str) else [x for x in (v or []) if isinstance(x,str)]
        if isinstance(d.get('Version'),str):d['Version']=d['Version'].strip()
        code=d.get('Code')
        # Without an installed driver the device is effectively "missing".
        if code in NO_DRIVER_CODES and code!=28 and not d.get('Version'):
            d['RawCode']=code;d['Code']=28
        out.append(d)
    return out

class BrowserUnavailable(RuntimeError): pass

def lookup_ids(ids):
    """Search aliases only. Installation still matches original hardware IDs."""
    result=[]
    def add(value):
        if isinstance(value,str) and ID_RE.fullmatch(value) and value.upper() not in result:
            result.append(value.upper())
    for value in ids:
        if not isinstance(value,str):
            continue
        # Windows reports both the expanded ACPI vendor/device form and
        # the compact ACPI identifier used by the public catalog.
        match=re.fullmatch(r'ACPI\\VEN_([A-Z0-9]{3,4})&DEV_([A-F0-9]{4})',value,re.I)
        if match:
            add('ACPI\\'+match[1]+match[2])
        # Search the public catalog by the common PCI ID first. More specific
        # aliases are fallbacks; actual Windows IDs remain unchanged for INF checks.
        pci=re.fullmatch(r'(PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if pci:
            add(pci.group(1))
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
        audio=re.fullmatch(r'(HDAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if audio:
            add(audio.group(1))
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
        add(value)
        usb=re.fullmatch(r'(USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',value,re.I)
        if usb and not re.search(r'&MI_',value,re.I):
            # Keep composite-interface identifiers intact.
            add(re.sub(r'&REV_[0-9A-F]+(?=&|$)','',value,flags=re.I))
            add(usb.group(1))
    return result

def fetch_candidates(ids,target,cache=None,page_reader=None,on_lookup=None,on_metadata=None):
    errors=[]; successful=0
    lookups=lookup_ids(ids)[:8]
    def notify(hwid,state,detail=''):
        if on_lookup is not None:on_lookup(hwid,state,detail)
    for hwid in lookups:
        notify(hwid,'search')
        try: url=catalog_url(hwid,target)
        except ValueError: continue
        try:
            if cache is not None and url in cache:
                links=cache[url];meta=cache.get(('meta',url),{})
            else:
                if page_reader is not None:
                    raw=page_reader(url)
                else:
                    with request(url) as resp:
                        data=resp.read(8*1024*1024+1)
                        if len(data)>8*1024*1024: raise ValueError('Завелика відповідь каталогу')
                        raw=data.decode(resp.headers.get_content_charset() or 'utf-8',errors='replace')
                links,visible=parse_page(raw,hwid)
                if hwid.casefold() not in visible.casefold():
                    raise ValueError('Каталог не підтвердив запитаний Hardware ID')
                if re.search(r'\b(?:access denied|error 1020|you have been blocked|403 forbidden)\b',visible,re.I):
                    raise BrowserUnavailable('HTTP 403: доступ відхилено')
                meta=page_metadata(raw,hwid,target)
                # When cards exist, never infer a version-to-archive link
                # from the entire page or from the ZIP filename alone.
                records,structured=package_records(raw,hwid,target)
                if structured:
                    links=[meta['zip']] if meta.get('zip') and meta['zip'] in links else []
                if cache is not None:
                    cache[url]=links;cache[('meta',url)]=meta
                time.sleep(.8)
            successful+=1
            if meta and on_metadata is not None:on_metadata(hwid,meta)
            if links:
                arch=target.rsplit('-',1)[-1]
                links=[u for u in links if re.search(r'/[^/]*'+arch+r'/',urlsplit(u).path,re.I)]
                links=preferred_links(links,meta)
                if links:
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
            errors.append(str(e))
    msg='ZIP не знайдено' if successful else 'Каталог недоступний'
    if errors: msg+='; '+', '.join(dict.fromkeys(errors))[:180]
    return [],msg

def download_zip(url,dest,progress=lambda done,total:None):
    dest=Path(dest); tmp=dest.with_name(dest.name+'.part')
    if dest.exists() or tmp.exists(): raise FileExistsError('Файл уже існує. Виберіть інше ім’я.')
    created=False
    try:
        # Optional local repack cache mirrors the path below /driverpacks/repack/.
        cache_root=os.environ.get('DF_DRIVERPACK_ZIPS')
        if cache_root and allowed(url,True):
            import offline, zipfile
            relative=unquote(urlsplit(url).path).removeprefix('/driverpacks/repack/')
            parts=relative.split('/')
            if parts and all(x not in ('','.','..') and not any(ch in x for ch in '\\:') for x in parts):
                root=Path(cache_root).absolute();local=root.joinpath(*parts)
                if offline.regular(root) and all(offline.regular(root.joinpath(*parts[:i])) for i in range(1,len(parts)+1)) and local.is_file():
                    expected=local.stat().st_size
                    if expected>2*1024**3:raise ValueError('Локальний ZIP перевищує ліміт 2 ГБ')
                    if not zipfile.is_zipfile(local):raise ValueError('Локальний ZIP пошкоджено')
                    with local.open('rb') as r,tmp.open('xb') as f:
                        created=True;total=0
                        while True:
                            chunk=r.read(256*1024)
                            if not chunk:break
                            total+=len(chunk)
                            if total>expected:raise ValueError('Локальний ZIP змінився')
                            f.write(chunk);progress(total,expected)
                    if total!=expected or not zipfile.is_zipfile(tmp):raise ValueError('Локальний ZIP неповний')
                    tmp.rename(dest);return
        with request(url,True) as r, tmp.open('xb') as f:
            created=True
            first=r.read(4)
            if first not in (b'PK\x03\x04',b'PK\x05\x06'): raise ValueError('Сервер не повернув ZIP-архів')
            f.write(first); total=len(first); expected=r.headers.get('Content-Length'); expected=int(expected) if expected else 0; progress(total,expected)
            while True:
                chunk=r.read(1024*256)
                if not chunk: break
                total+=len(chunk)
                if total>2*1024**3: raise ValueError('Архів перевищує ліміт 2 ГБ')
                f.write(chunk); progress(total,expected)
            expected=r.headers.get('Content-Length')
            if expected and total!=int(expected): raise ValueError('Неповне завантаження')
        import zipfile
        if not zipfile.is_zipfile(tmp): raise ValueError('Пошкоджений ZIP')
        if dest.exists(): raise FileExistsError('Файл уже існує')
        tmp.rename(dest)
    finally:
        if created and tmp.exists(): tmp.unlink()
