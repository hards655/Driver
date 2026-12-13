"""DriverPack Delorean select API; metadata only, never executes server hooks."""
import json
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote, unquote
from urllib.request import Request, build_opener, HTTPRedirectHandler
import catalog

# Original installer uses HTTP; never downgrade to cleartext.
ENDPOINT = 'https://update.drp.su/api/select'
CDN = 'https://dl.driverpack.io/driverpacks/repack'
MAX_RESPONSE = 8 * 1024 * 1024
BATCH_SIZE = 64

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'API redirect rejected', headers, fp)

def package_url(link):
    if not isinstance(link, str) or not link.startswith('/') or link.startswith('//'):
        return None
    path = unquote(link)
    if any(ord(c)<32 or c in '\\?#:%' for c in path):
        return None
    if any(p in ('', '.', '..') for p in path[1:].split('/')):
        return None
    url = CDN + quote(path, safe='/-._~()')
    return url if catalog.allowed(url, True) else None

def hardware_ids(d):
    return list(dict.fromkeys(x.upper() for x in d.get('Ids', [])
        if isinstance(x, str) and len(x)<=512 and catalog.ID_RE.fullmatch(x)))

def make_query(devices, target, build):
    if target not in ('windows-10-x64', 'windows-11-x64'):
        raise ValueError('Unsupported API Windows target')
    rows = []
    for d in devices:
        ids = hardware_ids(d)
        if not ids:
            raise ValueError('No hardware IDs')
        # The original protocol identifies each device by DeviceID. Use a
        # request-local token rather than sending the PnP instance serial.
        # API compatibility of this privacy-preserving substitution is unverified.
        code = d.get('RawCode', d.get('Code'))
        rows.append({'deviceId':ids[0]+'\\DF'+str(len(rows)),
                     'hardwareId':ids, 'classGuid':d.get('ClassGuid') or '',
                     'status':'OK' if code==0 else 'Error', 'statusCode':code})
    return {'devices':rows, 'windows':{'ver':'10.0','arch':'64','build':int(build)},
            'model':{}, 'limit':5, 'markers':['hooks','dependencies'],
            'useRank':{'filter':False,'sort':True}}

def select(query):
    request = Request(ENDPOINT, data=json.dumps(query, separators=(',',':')).encode('utf-8'),
        method='POST', headers={'Content-Type':'application/json','Accept':'application/json',
        'x-api-version':'1.1','User-Agent':'DriverFinder/0.7.23 (Delorean lookup)'})
    with build_opener(NoRedirect()).open(request, timeout=12) as response:
        raw=response.read(MAX_RESPONSE+1)
    if len(raw)>MAX_RESPONSE:
        raise ValueError('API response too large')
    body=json.loads(raw)
    if not isinstance(body,dict) or not isinstance(body.get('data'),list):
        raise ValueError('Invalid API response')
    return body['data']

def candidates(query, response, devices, target):
    # Require a response row for each input and an echoed identifier.
    if len(response)!=len(query['devices']):
        raise ValueError('API response length mismatch')
    found={}
    for requested, row, d in zip(query['devices'],response,devices):
        if not isinstance(row,dict) or row.get('deviceId')!=requested['deviceId']:
            continue
        ids=set(requested['hardwareId'])
        drivers=row.get('drivers')
        if not isinstance(drivers,list):
            continue
        for driver in drivers:
            if not isinstance(driver,dict):
                continue
            rank=driver.get('rank')
            if type(rank) not in (int,float) or rank<=0:
                continue
            if driver.get('installationHooks') or driver.get('dependencies'):
                continue
            if str(driver.get('class','')).lower() in ('inputdev','touchpad'):
                continue
            hwid=str(driver.get('deviceId','')).upper()
            if hwid not in ids:
                continue
            systems=driver.get('systems')
            if not isinstance(systems,list) or '10.0x64' not in systems:
                continue
            version=str(driver.get('version',''))
            inf=str(driver.get('inf',''))
            if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}',version):
                continue
            if not re.fullmatch(r'[^\\/:*?"<>|\x00-\x1f]+\.inf',inf,re.I):
                continue
            url=package_url(driver.get('link'))
            if not url:
                continue
            meta={'version':version,'provider':str(driver.get('manufacturer') or '')[:200],
                  'inf':inf,'zip':url,'origin':'DriverPack Delorean API; INF not yet verified'}
            found[d['Instance']]=([(hwid,catalog.catalog_url(hwid,target),url)],meta)
            break # Preserve server ranking; existing INF/CAT checks are authoritative.
    return found

def lookup(devices, target):
    if sys.platform!='win32' or target not in ('windows-10-x64','windows-11-x64'):
        return {}
    # Only real scan rows; no private machine identifiers or telemetry.
    rows=[d for d in devices if 'ClassGuid' in d and d.get('Instance') and hardware_ids(d)]
    result={}
    for i in range(0,len(rows),BATCH_SIZE):
        batch=rows[i:i+BATCH_SIZE]
        query=make_query(batch,target,sys.getwindowsversion().build)
        result.update(candidates(query,select(query),batch,target))
    return result
