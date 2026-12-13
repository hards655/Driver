"""Read-only Microsoft Update Catalog search; never auto-install search results."""
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib.request import Request,build_opener,HTTPRedirectHandler
import catalog
from urllib.error import HTTPError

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

def numeric_version(row):
    # Microsoft's Version column is frequently "n/a". The driver title
    # often ends in an explicit numeric version; do not parse dates as versions.
    value=str(row.get('version') or '').strip()
    if not re.fullmatch(r'\d{1,5}(?:\.\d{1,5}){1,3}',value):
        m=re.search(r'\s[-–]\s(\d{1,5}(?:\.\d{1,5}){1,3})\s*$',str(row.get('title') or ''))
        value=m[1] if m else ''
    return value

def sort_results(rows):
    def key(row):
        value=numeric_version(row)
        parts=tuple(map(int,value.split('.'))) if value else ()
        try:date=datetime.strptime(row['date'],'%m/%d/%Y').toordinal()
        except (KeyError,ValueError):date=0
        return (bool(parts),parts+(0,)*(4-len(parts)),date)
    return [dict(r,driverVersion=numeric_version(r)) for r in sorted(rows,key=key,reverse=True)]

def parse(raw):
    p=Results();p.feed(raw)
    if p.rows:return sort_results([x for x in p.rows if 'driver' in x['classification'].casefold()])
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
        if re.fullmatch(r'(?:PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}(?:&(?:SUBSYS_[0-9A-F]{8}|REV_[0-9A-F]{2}))*|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}(?:&(?:MI_[0-9A-F]{2}|REV_[0-9A-F]{4}))*|HDAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}(?:&(?:SUBSYS_[0-9A-F]{8}|REV_[0-9A-F]{4}))*|ACPI\\(?:[A-Z0-9]{7,8}|VEN_[A-Z0-9]{3,4}&DEV_[0-9A-F]{4}))',h,re.I):
            ids.append(h)
    return ids[:3]

def exact_windows_match(d,hwid):
    if not isinstance(hwid,str) or not catalog.ID_RE.fullmatch(hwid):return False
    # Only IDs Windows actually reports. Search aliases are not evidence.
    return any(isinstance(h,str) and h.casefold()==hwid.casefold()
               for h in (d.get('Ids') or [])+(d.get('CompatibleIds') or []))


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

def os_supported(products,target):
    """Microsoft Catalog product names: Windows 10 drivers labelled
    '... and later' are also valid for Windows 11."""
    text=str(products or '').casefold()
    if target=='windows-11-x64':
        return 'windows 11' in text or bool(re.search(r'windows 10[^;]*and later',text))
    if target=='windows-10-x64':
        return 'windows 10' in text
    return False

def preflight(d,meta,target):
    if meta['architecture'] not in ('AMD64','X64'):return 'архітектура '+meta['architecture']+' замість AMD64'
    if not os_supported(meta['products'],target):return 'інша цільова ОС'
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
