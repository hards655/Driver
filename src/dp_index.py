"""Read-only DriverPack offline index."""
import os, sqlite3, sys, re
from pathlib import Path
SQL = """SELECT d.deviceId,d.manufacturer,r.version,r.pack,r.directory,r.inf,u.rank
FROM Devices d JOIN Usable u ON u.deviceId=d.id
JOIN Sections s ON s.id=u.sectionId JOIN Drivers r ON r.id=s.driverId
WHERE d.deviceId=? AND u.system='10.0x64' AND u.rank>0
AND s.build<=? AND s.sign=2 AND r.type='default'
AND coalesce(r.allow,'[]')='[]' AND coalesce(r.disallow,'[]')='[]'
AND coalesce(r.installationHooks,'') IN ('','[]')
AND coalesce(r.dependencies,'') IN ('','[]')
ORDER BY u.rank DESC,r.date DESC LIMIT 20"""
def database():
    root=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'DriverFinder'
    return Path(os.environ.get('DF_DRIVERPACK_DB',str(root/'index'/'db.sqlite')))
def lookup(devices,target,stop=lambda:False,path=None,build=None):
    path=Path(path or database())
    if not path.is_file() or target not in ('windows-10-x64','windows-11-x64'):return {}
    if build is None:build=sys.getwindowsversion().build
    result={}
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        for d in devices:
            if stop():break
            for hwid in d.get('Ids') or []:
                if not isinstance(hwid,str):continue
                for h,vendor,version,pack,directory,inf,rank in db.execute(SQL,(hwid.upper(),build)):
                    if not re.fullmatch(r'DP_[A-Za-z0-9_-]+',pack or ''):continue
                    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}',version or ''):continue
                    if not re.fullmatch(r'[^/\\:]+\.inf',inf or '',re.I):continue
                    result[d['Instance']]={'hwid':h,'provider':vendor or '', 'version':version,'pack':pack+'.7z','directory':directory,'inf':inf,'rank':rank,'origin':'DriverPack SQLite; metadata only'}
                    break
                if d.get('Instance') in result:break
    return result
