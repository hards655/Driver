"""Full, SHA256-pinned DriverPack SQLite from GitHub Releases; RAM only."""
import hashlib, io, re, sqlite3, zipfile
from contextlib import closing
from urllib.request import Request, build_opener
from remote_index import RestrictedRedirect

NAME='DriverFinder_3.0_index.zip'
URL='https://github.com/hards655/Driver/releases/download/v3.0.0-alpha.6/'+NAME
ZIP_SIZE=204378103
ZIP_SHA256='775e86ddcd6fdc9565f7c2e228925b1acbc352fcadbe02bd5bf530078a2d6ada'
DB_SIZE=748748800
DB_SHA256='8f7f376fa53ba70acb6bdecbdb339f4449638a194a77e87f8a81c1a3c52a0141'
ENTRY='index/db.sqlite'
COMPATIBLE=re.compile(r'(?:PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}|HDAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}|INTELAUDIO\\FUNC_[0-9A-F]{2}&VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',re.I)
SQL="""SELECT d.manufacturer,r.version,r.pack,r.directory,r.inf,u.rank,r.date,
s.sign,r.type,r.allow,r.disallow,r.installationHooks,r.dependencies
FROM Devices d JOIN Usable u ON u.deviceId=d.id
JOIN Sections s ON s.id=u.sectionId JOIN Drivers r ON r.id=s.driverId
WHERE d.deviceId=? AND u.system='10.0x64' AND s.build<=?
ORDER BY u.rank DESC,r.date DESC,r.inf ASC"""

def check_stop(stop):
    if stop():raise RuntimeError('Сканування зупинено')

def fetch(stop):
    request=Request(URL,headers={'User-Agent':'DriverFinder/3.0-alpha.6','Accept-Encoding':'identity'})
    buf=io.BytesIO();digest=hashlib.sha256()
    with build_opener(RestrictedRedirect()).open(request,timeout=45) as response:
        while True:
            check_stop(stop)
            block=response.read(1024*1024)
            if not block:break
            if buf.tell()+len(block)>ZIP_SIZE:raise ValueError('GitHub: ZIP перевищує очікуваний розмір')
            buf.write(block);digest.update(block)
    if buf.tell()!=ZIP_SIZE or digest.hexdigest()!=ZIP_SHA256:
        raise ValueError('GitHub: розмір або SHA256 повної бази не збігається')
    buf.seek(0)
    return buf

def open_database(stop):
    # Peak RAM can exceed 1.5 GiB during SQLite deserialization. No disk copy.
    with fetch(stop) as buf,zipfile.ZipFile(buf) as archive:
        entries=archive.infolist()
        if len(entries)!=1 or entries[0].filename!=ENTRY or entries[0].file_size!=DB_SIZE:
            raise ValueError('GitHub: неправильний вміст ZIP бази')
        raw=bytearray();digest=hashlib.sha256()
        with archive.open(entries[0]) as stream:
            while True:
                check_stop(stop)
                block=stream.read(1024*1024)
                if not block:break
                if len(raw)+len(block)>DB_SIZE:raise ValueError('GitHub: база завелика')
                raw.extend(block);digest.update(block)
        if len(raw)!=DB_SIZE or digest.hexdigest()!=DB_SHA256:
            raise ValueError('GitHub: SHA256 SQLite не збігається')
    db=sqlite3.connect(':memory:')
    try:
        check_stop(stop)
        db.deserialize(raw)
        del raw
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.set_progress_handler(lambda:int(stop()),10000)
        return db
    except BaseException:
        db.close()
        raise

def search_ids(device):
    from engine import ids
    result=[];seen=set()
    actual=ids(device)
    compatible=[h for h in device.get('CompatibleIds') or [] if isinstance(h,str) and len(h)<=512 and COMPATIBLE.fullmatch(h)]
    for h in actual+compatible:
        h=h.upper()
        if h not in seen:
            seen.add(h);result.append(h)
    return result

def lookup_database(db,devices,build,stop=lambda:False):
    from dp_index import repack_url
    import engine,metadata_compare
    result={};cache={}
    for device in devices:
        check_stop(stop)
        instance=device.get('Instance')
        if not instance:continue
        best=None;best_key=None;packages=set();matched_ids=set();safe_packages=set()
        for position,hwid in enumerate(search_ids(device)):
            check_stop(stop)
            if hwid not in cache:cache[hwid]=db.execute(SQL,(hwid,build)).fetchall()
            for vendor,version,pack,directory,inf,rank,date,sign,kind,allow,deny,hooks,deps in cache[hwid]:
                check_stop(stop)
                version_key=engine.version_tuple(version)
                if not version_key or not re.fullmatch(r'DP_[A-Za-z0-9_-]+',pack or '') or not re.fullmatch(r'[^/\\:*?"<>|\x00-\x1f]+\.inf',inf or '',re.I):
                    continue
                if not isinstance(directory,str) or not directory:continue
                package=(pack,directory,inf)
                packages.add(package);matched_ids.add(hwid)
                restricted=not (sign==2 and kind=='default' and (rank or 0)>0 and
                    allow in (None,'[]') and deny in (None,'[]') and hooks in (None,'','[]') and deps in (None,'','[]'))
                if not restricted:safe_packages.add(package)
                meta={'hwid':hwid,'provider':vendor or '', 'version':version,'pack':pack+'.7z',
                      'directory':directory,'inf':inf,'rank':rank or 0,'zip':repack_url(pack,directory) if not restricted else '',
                      'restricted':restricted,'origin':'GitHub Releases full DriverPack 26082 · metadata only'}
                verdict,_=metadata_compare.verdict(device,meta)
                priority={'newer':4,'missing':3,'vendor':2,'not_newer':1,'unknown':0}
                # A restricted candidate never outranks a permitted one. Every
                # actual/compatible ID and candidate is considered; Windows
                # still decides the real rank and signature after download.
                key=(not restricted,priority.get(verdict,0),-position,rank or 0,str(date or ''),version_key)
                if best_key is None or key>best_key:best_key,best=key,meta
        if best:
            best['candidate_count']=len(packages)
            best['safe_candidate_count']=len(safe_packages)
            best['matched_ids_count']=len(matched_ids)
            result[instance]=best
    return result

def lookup(devices,target,build,stop=lambda:False):
    if target not in ('windows-10-x64','windows-11-x64') or not devices:return {}
    with closing(open_database(stop)) as db:
        return lookup_database(db,devices,build,stop)
