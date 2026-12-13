"""Read-only DriverPack index; derived HTTPS repack ZIP candidates."""
import os, sqlite3, sys, re
from pathlib import Path
from contextlib import closing
from urllib.parse import quote

SQL = """SELECT d.deviceId,d.manufacturer,r.version,r.pack,r.directory,r.inf,u.rank
FROM Devices d JOIN Usable u ON u.deviceId=d.id
JOIN Sections s ON s.id=u.sectionId JOIN Drivers r ON r.id=s.driverId
WHERE d.deviceId=? AND u.system='10.0x64' AND u.rank>0
AND s.build<=? AND s.sign=2 AND r.type='default'
AND coalesce(r.allow,'[]')='[]' AND coalesce(r.disallow,'[]')='[]'
AND coalesce(r.installationHooks,'') IN ('','[]')
AND coalesce(r.dependencies,'') IN ('','[]')
ORDER BY u.rank DESC,r.date DESC,r.inf ASC LIMIT 40"""

def database():
    if os.environ.get('DF_DRIVERPACK_DB'):
        return Path(os.environ['DF_DRIVERPACK_DB'])
    root=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'DriverFinder'
    default=root/'index'/'db.sqlite'
    wrapper=os.environ.get('DRIVERFINDER_WRAPPER')
    adjacent=(Path(wrapper).resolve().parent if wrapper else Path(__file__).resolve().parent)/'index'/'db.sqlite'
    return default if default.is_file() or not adjacent.is_file() else adjacent

def repack_url(pack,directory):
    """Naming pattern observed in supplied DriverPack JS and known ZIP links.
    A generated URL is a candidate, never proof of availability or compatibility.
    """
    m=re.fullmatch(r'DP_([A-Za-z0-9_-]+)_[0-9]{4,8}',pack or '')
    if not m or not isinstance(directory,str) or len(directory)>512:
        return ''
    if directory.startswith(('/', '\\')) or ':' in directory:
        return ''
    parts=directory.replace('\\','/').rstrip('/').split('/')
    if not parts or any(not re.fullmatch(r'[A-Za-z0-9_().+ -]{1,120}',x) or x in ('.','..') or x.endswith(('.', ' ')) for x in parts):
        return ''
    filename='-'.join(parts)+'-drp.zip'
    if len(filename)>240:return ''
    return 'https://dl.driverpack.io/driverpacks/repack/'+quote('/'.join([m[1],*parts,filename]),safe='/-._~()')

def lookup(devices,target,stop=lambda:False,path=None,build=None):
    if target not in ('windows-10-x64','windows-11-x64'):return {}
    if build is None:build=sys.getwindowsversion().build
    if path is None:
        import remote_index
        return remote_index.lookup(devices,target,build,stop)
    path=Path(path)
    if not path.is_file():return {}
    result={}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.set_progress_handler(lambda: int(stop()),10000)
        for d in devices:
            if stop():break
            if not d.get('Instance'):continue
            for hwid in d.get('Ids') or []:
                if stop():break
                if not isinstance(hwid,str) or len(hwid)>512:continue
                rows=[]
                for h,vendor,version,pack,directory,inf,rank in db.execute(SQL,(hwid.upper(),build)):
                    if not re.fullmatch(r'DP_[A-Za-z0-9_-]+',pack or ''):continue
                    if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}',version or ''):continue
                    if not re.fullmatch(r'[^/\\:*?"<>|\x00-\x1f]+\.inf',inf or '',re.I):continue
                    url=repack_url(pack,directory)
                    rows.append({'hwid':h,'provider':vendor or '', 'version':version,'pack':pack+'.7z',
                                 'directory':directory,'inf':inf,'rank':rank,'zip':url,
                                 'origin':'DriverPack SQLite; derived ZIP, not verified'})
                if rows:
                    result[d['Instance']]=next((m for m in rows if m['zip']),rows[0])
                    break
    return result
