import json,secrets,threading,webbrowser,time,sys,os,ctypes,subprocess,re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import engine,catalog,offline,browserflow,driver_status
import tempfile
import turbo as turbo_scan
import mscatalog,cabpackage,drp_api,metadata_compare,online_catalog,dp_index
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
ROOT=Path(__file__).resolve().parent; TOKEN=secrets.token_urlsafe(32); LOCK=threading.RLock(); STOP=threading.Event()
STATE={'busy':False,'phase':'Готово до сканування','kind':'idle','percent':0,'detail':None,'rows':[],'devices':[],'logs':[],'reboot':False,'scanned':False,'error':'','done':0,'total':0,'restore':'Не створено','scanDone':0,'scanTotal':0,'scanMatches':0,'scanErrors':0,'scanStatus':'idle','wuCount':None,'finderMode':'','browserTask':None}
PRIVATE={}
BROWSER_ENABLED=False
BROWSER_REPLY=None

def browser_page(url,verify):
    global BROWSER_REPLY
    if not catalog.allowed(url):raise ValueError('Некоректна адреса каталогу')
    task={'id':secrets.token_hex(12),'url':url,'verify':verify,'approved':0,'view':'permission' if verify else 'loading','openRequested':not verify}
    with LOCK:
        BROWSER_REPLY=None
        change(browserTask=task,phase='DriverFinder · сайт обмежив доступ (HTTP 403)' if verify else 'DriverFinder · завантаження каталогу')
    deadline=time.monotonic()+300
    try:
        while not STOP.wait(.2) and time.monotonic()<deadline:
            with LOCK:
                if BROWSER_REPLY is not None:
                    result=BROWSER_REPLY
                    if result.get('status')=='catalog':return result['html']
                    raise catalog.BrowserUnavailable('HTTP 403: '+result.get('message','Доступ не підтверджено'))
        raise catalog.BrowserUnavailable('HTTP 403: перевірку скасовано або час вичерпано')
    finally:
        with LOCK:
            change(browserTask=None);BROWSER_REPLY=None

def browser_reader(direct_read=None,guard=None):
    use_browser=False
    def read(url):
        nonlocal use_browser
        if STOP.is_set():raise catalog.BrowserUnavailable('Пошук зупинено')
        if guard:guard(url)
        if use_browser:return browser_page(url,False)
        try:
            if direct_read:return direct_read(url)
            with catalog.request(url) as resp:
                raw=resp.read(8*1024*1024+1)
                if len(raw)>8*1024*1024:raise ValueError('Завелика відповідь каталогу')
                return raw.decode(resp.headers.get_content_charset() or 'utf-8',errors='replace')
        except HTTPError as e:
            if e.code!=403:raise
            if guard:guard(url)
            log('DriverFinder: HTTP 403 — очікуємо рішення користувача щодо відкриття каталогу')
            result=browser_page(url,True)
            use_browser=True
            return result
    return read

def change(**kwargs):
    with LOCK: STATE.update(kwargs)
def log(msg):
    with LOCK: STATE['logs']=(STATE['logs']+[{'time':time.strftime('%H:%M:%S'),'text':str(msg)[:700]}])[-250:]
def row_status(key,**kw):
    with LOCK:
        for r in STATE['rows']:
            if r['key']==key:r.update(kw)
def publish(row,private):
    with LOCK: STATE['rows'].append(row);PRIVATE[row['key']]=private
def mark_device(d,status=None,available=None,source=None,note=None):
    with LOCK:
        if status is not None:d['DriverStatus']=status
        if available is not None:d['AvailableVersion']=available
        if source is not None:d['DriverSource']=source
        if note is not None:d['DriverNote']=note

def initial_status(d):
    if d.get('Code')==28:return 'missing'
    if inbox_device(d):return 'system'
    return 'unknown'

def scan_local(devices,index,issues):
    change(finderMode='offline',scanStatus='running',scanDone=0,scanMatches=0,scanErrors=issues,percent=0)
    matches=0;processed=0
    for d in devices:
        if STOP.is_set():break
        if not inbox_device(d):
            files=[]
            for h in engine.ids(d):
                for p,v in index.get(h.upper(),[]):
                    try:files.append(offline.safe_inf(p))
                    except (OSError,ValueError):pass
            result,note=driver_status.choose(d,files)
            if result:
                status=result['status']
                mark_device(d,status,result['version'],'Локальна база',note)
                if status in ('outdated','missing'):
                    matches+=1;key=secrets.token_hex(8)
                    publish({'key':key,'source':'DriverFinder','name':d.get('Name') or 'Невідомий пристрій','provider':result['provider'] or 'Локальна база','hwid':(engine.ids(d) or [''])[0],'version':str(d.get('Version') or '—')+' → '+result['version'],'status':'ready','message':note,'allowed':True}, {'source':'local','instance':d.get('Instance'),'path':str(result['path']),'expected_version':result['version']})
            else:
                mark_device(d,note=note,source='Локальна база')
        processed+=1
        change(scanDone=processed,scanMatches=matches,phase=f'DriverFinder · {processed} із {len(devices)} пристроїв',percent=round(100*processed/max(1,len(devices))))
    status='stopped' if STOP.is_set() else 'partial' if issues else 'complete'
    change(scanStatus=status)
    if issues:change(error='DriverFinder: частину локальної бази не вдалося прочитати.')
    log(f'DriverFinder (офлайн): {processed} із {len(devices)} пристроїв; кандидатів: {matches}; помилок бази: {issues}')

def inbox_device(d):
    if d.get('Code')!=0:
        return False
    ids=set(catalog.lookup_ids(engine.ids(d)))
    name=str(d.get('Name') or '')
    instance=str(d.get('Instance') or '')
    if (instance.upper().startswith('ROOT\\KDNIC\\') or r'ROOT\KDNIC' in ids
            or name.casefold().startswith('wan miniport (')):
        return True
    if r'ACPI\PNP0100' in ids and str(d.get('Class') or '').lower()=='system':
        return True
    return (str(d.get('Class') or '').lower()=='system'
            and str(d.get('Provider') or '').casefold()=='microsoft'
            and str(d.get('Inf') or '').casefold()=='machine.inf')

def lookup_order(d):
    if d.get('Code')==28: return 0
    if engine.dp_update_allowed(d): return 1
    return 3 if inbox_device(d) else 2

def device_lookup_ids(d):
    # Try actual HardwareIDs first, then only Windows-reported compatible
    # IDs containing a concrete vendor and product. Never query broad class
    # matches (PCI\\CC_..., USB\\Class_...) or guess a subsystem.
    ids=engine.ids(d)
    compatible=d.get('CompatibleIds') or []
    extra=[i for i in compatible if isinstance(i,str) and re.fullmatch(
        r'(?:PCI\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4})(?:&[A-Z0-9_]+)*',i,re.I)]
    return catalog.lookup_ids(ids+extra)

def scan(use_dp,turbo=False,ms=False,remote_index=False,torrent=False):
    # Inventory and online metadata only. Explicit verification/install downloads packages.
    with tempfile.TemporaryDirectory(prefix='driverfinder-versions-',ignore_cleanup_errors=True) as directory:
        probe=driver_status.Probe(directory,STOP.is_set,lambda n:change(detail=n))
        if turbo:
            with turbo_scan.Prefetch(STOP.is_set) as prefetch, ThreadPoolExecutor(max_workers=1,thread_name_prefix='windows-update') as pool:
                scan_with_versions(use_dp,probe,prefetch,pool,remote_index,torrent)
        else:scan_with_versions(use_dp,probe,remote_index=remote_index,torrent=torrent)
    if ms and not STOP.is_set():
        scan_microsoft_catalog()
    if not STOP.is_set():
        log('Сканування метаданих завершено; пакети не завантажувались')

AUTO_VERIFY_LIMIT=768*1024**2
def auto_verify():
    """Download and check found packages automatically, so devices get a
    verified available version and ready rows without an extra click.
    Bounded by AUTO_VERIFY_LIMIT; remaining rows keep the manual button."""
    with LOCK:
        by_instance={d.get('Instance'):d for d in STATE['devices']}
        rows=[r for r in STATE['rows'] if r.get('canCheck') and r['status']=='review'
              and PRIVATE.get(r['key'],{}).get('source') in ('dp','mscab','torrent')]
    if not rows:return
    def order(r):
        d=by_instance.get(PRIVATE[r['key']].get('instance')) or {}
        return (d.get('Code')!=28,PRIVATE[r['key']]['source']!='dp')
    keys=[r['key'] for r in sorted(rows,key=order)]
    log(f'Автоматична перевірка знайдених пакетів: {len(keys)} (ліміт завантаження {AUTO_VERIFY_LIMIT//1024**2} МБ)')
    change(phase='Автоматична перевірка знайдених пакетів',percent=0,detail=None)
    verify_batch(keys,AUTO_VERIFY_LIMIT)
    with LOCK:
        ready=sum(1 for r in STATE['rows'] if r.get('allowed') and r['status']=='ready')
        current=sum(1 for r in STATE['rows'] if r['status']=='current')
    log(f'Автоматична перевірка: готових оновлень {ready}; актуальних {current}')
    change(phase='Сканування зупинено' if STOP.is_set() else 'Сканування завершено',percent=100,detail=None)

def scan_github(devices,torrent):
    """Production DriverPack search: GitHub index only, no Delorean or web catalog.
    Windows Update and Microsoft Catalog run independently in the caller.
    Download transport is deferred until explicit package verification.
    """
    change(finderMode='github',scanStatus='running',scanDone=0,scanMatches=0,scanErrors=0,
           phase='GitHub Releases · завантаження повної бази 195 МіБ у RAM',percent=None)
    target=catalog.default_os()
    from full_index import search_ids
    eligible=[d for d in devices if not inbox_device(d) and search_ids(d)]
    log(f'GitHub Releases: повна база 26082; для пошуку {len(eligible)} з {len(devices)} пристроїв; завантаження 195 МіБ у RAM')
    if not target:
        change(scanStatus='partial',scanErrors=1,error='GitHub: непідтримувана версія Windows')
        return
    try:
        results=dp_index.lookup(eligible,target,STOP.is_set)
    except Exception as e:
        if STOP.is_set():
            change(scanStatus='stopped')
            return
        note='GitHub: індекс недоступний або не пройшов перевірку: '+str(e)[:250]
        log(note)
        change(scanStatus='partial',scanErrors=1,error=note)
        return
    log(f'GitHub Releases: {len(results)} збігів з {len(eligible)} пристроїв; повна база у RAM; пакетів-кандидатів {sum(m.get("candidate_count",1) for m in results.values())}')
    matches=found=processed=0
    for d in sorted(devices,key=lookup_order):
        if STOP.is_set():break
        name=d.get('Name') or 'Невідомий пристрій'
        meta=results.get(d.get('Instance')) if not inbox_device(d) else None
        if meta:
            verdict,note=metadata_compare.verdict(d,meta)
            if meta.get('restricted'):
                verdict,note='unknown','Збіг є, але пакет має обмеження/залежності або непідтверджений підпис; автоматична перевірка заборонена'
            if 'candidate_count' in meta:
                note+=f' · пакетів: {meta["candidate_count"]}; без обмежень: {meta["safe_candidate_count"]}; ID: {meta["matched_ids_count"]}'
            url=meta.get('zip') or ''
            zip_ok=bool(url and catalog.allowed(url,True))
            pack_ok=bool(torrent and meta.get('pack') and meta.get('directory'))
            can_check=bool(not meta.get('restricted') and (zip_ok or pack_ok) and d.get('Instance')
                and (d.get('Code')==28 or engine.dp_update_allowed(d))
                and not engine.RISK.search(name) and verdict!='not_newer')
            status={'newer':'offered','missing':'missing','vendor':'offered','not_newer':'catalog_current'}.get(verdict,initial_status(d))
            mark_device(d,status,meta['version'],'GitHub index',note)
            key=secrets.token_hex(8)
            message=note+' · '+meta['pack']+' · '+(
                'ZIP torrent → HTTPS ZIP → вибраний 7z; INF/CAT ще не перевірено' if torrent else
                'ZIP за індексом; INF/CAT ще не перевірено' if zip_ok else 'Прямий ZIP не визначено')
            publish({'key':key,'source':'DriverFinder','name':name,'provider':meta['provider'],'hwid':meta['hwid'],
                     'version':str(d.get('Version') or '—')+' → '+meta['version'],
                     'catalogMetadata':meta,'metadataVerdict':verdict,'status':'current' if verdict=='not_newer' else 'review',
                     'message':message,'transport':'torrent' if torrent else 'https',
                     'directZip':url if zip_ok else '','allowed':False,'canCheck':can_check},
                    {'source':'torrent' if torrent else 'dp','instance':d['Instance'],'url':url,
                     'catalog_version':meta['version'],'catalog_inf':meta['inf'],'torrent_meta':meta}
                    if can_check else {'source':'catalog-only'})
            if verdict in ('newer','missing','vendor'):matches+=1
            if can_check:found+=1
        elif not inbox_device(d):
            mark_device(d,note='GitHub: збіг у цьому індексі не знайдено; інші джерела перевіряються окремо',source='GitHub index')
        processed+=1
        change(scanDone=processed,scanMatches=matches,phase=f'GitHub · {processed} із {len(devices)} пристроїв',
               percent=round(100*processed/max(1,len(devices))))
    change(scanStatus='stopped' if STOP.is_set() else 'complete',scanSkipped=len(devices)-len(eligible))
    log(f'GitHub: опрацьовано {processed} із {len(devices)}; кандидатів {matches}; на перевірку {found}')


def scan_with_versions(use_dp,probe,prefetch=None,wu_pool=None,remote_index=False,torrent=False):
    change(phase='Визначення обладнання',percent=None,rows=[],devices=[],scanned=False,restore='Не створено',reboot=False,done=0,total=0,scanDone=0,scanTotal=0,scanMatches=0,scanErrors=0,scanSkipped=0,msStatus='idle',msDone=0,msTotal=0,msMatches=0,scanStatus='idle' if use_dp else 'disabled',wuCount=None,finderMode='');PRIVATE.clear()
    devices=catalog.scan_devices()
    for d in devices:
        mark_device(d,initial_status(d),'','',
                    'Вбудований драйвер Windows' if inbox_device(d) else 'Ще не підтверджено версію у джерелах')
    change(devices=devices,scanTotal=len(devices),turbo=bool(prefetch)); log(f'Windows: {len(devices)} пристроїв')
    wu_future=wu_pool.submit(engine.ps,'scan') if wu_pool and not STOP.is_set() else None
    if wu_future:log('TURBO: Windows Update запущено паралельно з пошуком')
    if use_dp and remote_index and not STOP.is_set():
        scan_github(devices,torrent)
    # Legacy/local lookup is available only to explicit internal callers; the
    # desktop scan endpoint always selects the GitHub-only search above.
    local_count=0
    if use_dp and not remote_index and not STOP.is_set():
        change(phase='DriverFinder · перевірка локальної бази',percent=None)
        index,local_count,issues=offline.build(devices,STOP.is_set,lambda n:change(phase=f'DriverFinder · індексація {n} INF',percent=None))
        if local_count and not STOP.is_set():
            log(f'DriverFinder: локальна база, {local_count} INF; зовнішній каталог не потрібен')
            scan_local(devices,index,issues)
    local_ready={r.get('instance') for r in PRIVATE.values() if r.get('source')=='local'}
    if use_dp and not remote_index and not STOP.is_set() and len(local_ready)<len([d for d in devices if not inbox_device(d)]):
        change(finderMode='online')
        target=catalog.default_os();cache=catalog.public_index(target);matches=errors=0;processed=0;blocked=False
        reader=prefetch.read if prefetch else None
        api_results={}
        index_results={}
        api_restricted=None
        skipped=0
        if target and not STOP.is_set():
            try:
                api_results=drp_api.lookup([d for d in devices if not inbox_device(d) and d.get('Instance') not in local_ready],target)
                if api_results:log(f'DriverPack Delorean API: {len(api_results)} ZIP; INF/CAT verification required')
            except HTTPError as e:
                log(f'DriverPack Delorean API: HTTP {e.code}')
                if e.code in (403,429):
                    api_restricted=e.code
            except Exception as e:
                log(f'DriverPack Delorean API unavailable ({type(e).__name__}); public catalog fallback')
        if api_restricted:
            blocked=True
            errors+=1
            def restricted_reader(url):
                raise HTTPError(url,api_restricted,'DriverPack API restricted',{},None)
            reader=restricted_reader
        log('DriverFinder: Delorean /api/select (до 64 пристроїв), публічний каталог та збережені ZIP. HTTP 403/429 припиняє нові запити до DriverPack.')
        change(scanStatus='running',phase='DriverFinder · 0 із '+str(len(devices))+' пристроїв',percent=0)
        import re
        # Resolve local published links before any remote access restriction.
        def cached_priority(d):
            if inbox_device(d) or d.get('Instance') in local_ready:return 2
            return 0 if d.get('Instance') in api_results or d.get('Instance') in index_results or any(catalog.catalog_url(h,target) in cache for h in device_lookup_ids(d)) else 1
        ordered=sorted(devices,key=lambda d:(cached_priority(d),lookup_order(d))) if target else sorted(devices,key=lookup_order)
        if prefetch and not api_restricted:
            log('TURBO: до 3 паралельних запитів; обмеження частоти та ручна перевірка збережені')
            ordered=prefetch.devices(ordered,lambda d:[] if blocked or inbox_device(d) or d.get('Instance') in local_ready or d.get('Instance') in api_results or d.get('Instance') in index_results else device_lookup_ids(d),target,cache)
        for d in ordered:
            if STOP.is_set():break
            name=d.get('Name') or 'Невідомий пристрій'
            change(phase=f'DriverFinder · {processed} із {len(devices)} пристроїв',detail=None)
            hwids=device_lookup_ids(d)
            indexed_actionable=False
            meta=index_results.get(d.get('Instance'))
            if meta:
                verdict,note=metadata_compare.verdict(d,meta)
                url=meta.get('zip') or ''
                api=api_results.get(d.get('Instance'))
                same_url=bool(not torrent and api and api[0] and api[0][0][2]==url)
                indexed_actionable=bool(((torrent and meta.get('pack') and meta.get('directory')) or (url and catalog.allowed(url,True))) and d.get('Instance')
                    and (d.get('Code')==28 or engine.dp_update_allowed(d))
                    and not engine.RISK.search(name) and verdict!='not_newer')
                if not same_url:
                    status={'newer':'offered','missing':'missing','vendor':'offered','not_newer':'catalog_current'}.get(verdict,initial_status(d))
                    mark_device(d,status,meta['version'],'GitHub index',note)
                    key=secrets.token_hex(8)
                    publish({'key':key,'source':'DriverFinder','name':name,'provider':meta['provider'],'hwid':meta['hwid'],
                             'version':str(d.get('Version') or '—')+' → '+meta['version'],
                             'catalogMetadata':meta,'metadataVerdict':verdict,'status':'current' if verdict=='not_newer' else 'review',
                             'message':note+' · '+meta['pack']+' · '+('ZIP torrent → HTTPS ZIP → вибраний 7z; INF/CAT ще не перевірено' if torrent else 'ZIP за індексом; доступність та INF/CAT ще не перевірено' if url else 'Прямий ZIP не визначено'),
                             'transport':'torrent' if torrent else 'https',
                             'directZip':url,'allowed':False,'canCheck':indexed_actionable},
                            {'source':'torrent' if torrent else 'dp','instance':d.get('Instance'),'url':url,'catalog_version':meta['version'],
                             'catalog_inf':meta['inf'],'torrent_meta':meta} if indexed_actionable else {'source':'catalog-only'})
                    if verdict in ('newer','missing','vendor'):matches+=1
            if inbox_device(d):
                log(f'{name}: вбудований системний драйвер Windows; пошук у зовнішньому каталозі не потрібен')
            elif d.get('Instance') in local_ready:
                log(f'{name}: уже є перевірений локальний пакет')
            elif indexed_actionable and (d.get('Instance') not in api_results or (torrent and url and api_results[d['Instance']][0][0][2]==url)):
                log(f'{name}: кандидат з GitHub; незалежні джерела Windows залишаються доступними')
            elif not hwids:
                log(f'{name}: немає підтримуваного Hardware ID')
            else:
                def lookup_progress(hwid,status,detail):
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
                def metadata_progress(hwid,meta):
                    with LOCK:d['CatalogMetadata']=dict(meta,hwid=hwid)
                    log(f'{name}: каталог повідомляє версію {meta["version"]}; {meta.get("provider") or ""}; {meta.get("inf") or ""}; {meta.get("origin") or "онлайн-картка"}')
                api_result=api_results.get(d.get('Instance'))
                if blocked and not api_result:
                    hwids=[h for h in hwids if target and catalog.catalog_url(h,target) in cache]
                    if not hwids:
                        skipped+=1
                        mark_device(d,note='DriverPack недоступний; очікує перевірки в інших вибраних джерелах')
                        continue
                log(f'{name}: пошук {", ".join(hwids[:8])} · {target}')
                if api_result:
                    candidates,meta=api_result
                    api_hwid=candidates[0][0]
                    lookup_progress(api_hwid,'search','Delorean API')
                    metadata_progress(api_hwid,meta)
                    lookup_progress(api_hwid,'found','Delorean API ZIP')
                    note=''
                else:
                    # Even after a denial, a previously saved ZIP can be used.
                    # The reader cannot make any new requests in this state.
                    def cache_only(url):
                        raise catalog.BrowserUnavailable('DriverPack: доступ обмежено')
                    candidates,note=catalog.fetch_candidates(hwids,target,cache,page_reader=cache_only if blocked else reader,on_lookup=lookup_progress,on_metadata=metadata_progress)
                if candidates:
                    hwid,page,url=candidates[0]
                    with LOCK:
                        d['DirectZip']=url if len(candidates)==1 and catalog.allowed(url,True) else ''
                    meta=d.get('CatalogMetadata',{})
                    if len(candidates)!=1 or meta.get('zip')!=url:
                        meta={}
                    verdict,note=metadata_compare.verdict(d,meta)
                    version=meta.get('version') or ''
                    can_check=(len(candidates)==1 and bool(d.get('Instance'))
                               and (d.get('Code')==28 or engine.dp_update_allowed(d))
                               and not engine.RISK.search(name) and verdict!='not_newer')
                    if not can_check and verdict in ('newer','vendor','missing'):
                        verdict='unknown'
                        note='Пакет або пристрій потребує ручної перевірки'
                    status='missing' if verdict=='missing' else 'offered' if verdict in ('newer','vendor') else 'catalog_current' if verdict=='not_newer' else initial_status(d)
                    mark_device(d,status,version,'DriverFinder',note)
                    if verdict in ('newer','missing','vendor'):matches+=1
                    key=secrets.token_hex(8)
                    torrent_candidate=bool(torrent and can_check and catalog.allowed(url,True) and meta.get('inf') and version)
                    publish({'key':key,'source':'DriverFinder','name':name,
                             'provider':meta.get('provider') or 'Публічний каталог','hwid':hwid,
                             'version':str(d.get('Version') or '—')+' → '+(version or 'не підтверджено'),
                             'catalogMetadata':meta,'directZip':url if len(candidates)==1 and catalog.allowed(url,True) else '',
                             'status':'current' if verdict=='not_newer' else 'review','message':note,
                             'metadataVerdict':verdict,'allowed':False,'page':page,'canCheck':bool(can_check),
                             'transport':'torrent' if torrent_candidate else 'https'},
                            {'source':'torrent' if torrent_candidate else 'dp','instance':d.get('Instance'),'url':url,'catalog_version':version,
                             'catalog_inf':meta['inf'],'torrent_meta':dict(meta,zip=url)} if torrent_candidate else
                            {'source':'dp','instance':d.get('Instance'),'url':url,'catalog_version':version})
                    log(f'{name}: {note}')
                    change(detail=None)
                else:
                    mark_device(d,note=note,source='DriverFinder')
                    meta=d.get('CatalogMetadata')
                    if meta:
                        mark_device(d,available=meta.get('version') or '',source='DriverFinder',note=note)
                        key=secrets.token_hex(8)
                        publish({'key':key,'source':'DriverFinder','name':name,'provider':meta.get('provider') or 'Публічний каталог','hwid':meta['hwid'],
                                 'version':str(d.get('Version') or '—')+' → '+meta['version'],'catalogMetadata':meta,
                                 'status':'review','message':'Версія є на сторінці, прямий ZIP не підтверджено. '+note,'allowed':False},
                                {'source':'catalog-only'})
                    log(f'{name}: {note}')
                    if 'Каталог недоступний' in note or 'HTTP ' in note: errors+=1
                    if 'HTTP 403' in note or 'HTTP 429' in note:blocked=True
            processed+=1
            change(scanDone=processed,scanMatches=matches,scanErrors=errors,phase=f'DriverFinder · {processed} із {len(devices)} пристроїв',percent=round(100*processed/max(1,len(devices))))
            # Continue local inventory/cached results, never new requests.
            if errors>=5 and errors>=processed:blocked=True
        status='stopped' if STOP.is_set() else 'partial' if blocked or errors else 'complete'
        change(scanStatus=status,scanSkipped=skipped)
        with LOCK:
            found=sum(1 for r in STATE['rows'] if r['source']=='DriverFinder' and (r.get('directZip') or r.get('allowed')))
        log(f'DriverFinder: опрацьовано {processed} із {len(devices)}; пропущено через обмеження {skipped}; знайдено пакетів: {found}; кандидатів за метаданими: {matches}; помилок джерела: {errors}')
        if status=='partial':
            if blocked:
                change(finderMode='blocked',error='DriverFinder: сайт обмежив прямий доступ; онлайн-пошук неповний. Збережені пакети та Windows Update залишаються доступними. Зовнішнє вікно не відкривалося.')
                log('DriverPack недоступний: нові запити до нього припинено. Незалежні джерела мають власний статус.')
            else:change(error='DriverFinder: каталог повернув помилки; перевірка неповна. Див. журнал.')
    if not STOP.is_set():
        change(phase='Перевірка Windows Update',percent=None)
        try:
            r=wu_future.result() if wu_future is not None else engine.ps('scan')
            rows=r.get('rows',[]);change(wuCount=len(rows))
            log(f'Windows Update: {len(rows)} запропонованих пакетів; код результату {r.get("resultCode","—")}; джерело {r.get("serverSelection","—")}; онлайн {r.get("online","—")}')
            if r.get('excludeDrivers')==1:log('Windows Update: політика виключає драйвери з оновлень якості')
            if r.get('useWSUS')==1:log('Windows Update: налаштований сервер WSUS; політику не змінено')
            if not rows:log('Windows Update: нових пропозицій немає. Це не означає відсутність пакетів у Microsoft Update Catalog.')
            for u in rows:
                key=secrets.token_hex(8)
                hwid=str(u.get('hwid') or '').upper()
                version=driver_status.wu_version(u.get('name'))
                offered=engine.version_tuple(version)
                targets=[d for d in devices if mscatalog.exact_windows_match(d,hwid)]
                log(f'Windows Update: {u["name"]}; ID {hwid or "—"}; збігів Windows: {len(targets)}')
                # Windows Update offers a driver only when it ranks better than
                # the installed one for that device. Only a numeric downgrade or
                # the same version from the same vendor is rejected here.
                verdicts=[wu_verdict(d,u,offered) for d in targets]
                compatible=bool(targets) and all(v in ('missing','outdated') for v in verdicts)
                allowed=bool(compatible and engine.wu_allowed(u))
                for d,verdict in zip(targets,verdicts):
                    existing=engine.version_tuple(d.get('AvailableVersion'))
                    if verdict in ('missing','outdated'):
                        if not existing or not offered or offered>existing or d.get('DriverStatus') not in ('missing','outdated'):
                            mark_device(d,verdict,version or 'Windows Update','Windows Update',
                                        'Windows Update пропонує драйвер'+(f' {version}' if version else '')+(f' від {u.get("date")}' if u.get('date') else ''))
                    elif verdict=='current' and d.get('DriverStatus') not in ('missing','outdated'):
                        mark_device(d,'current',version,'Windows Update','Windows Update пропонує ту саму або старішу версію')
                installed=' / '.join(dict.fromkeys(str(d.get('Version') or '—') for d in targets)) or '—'
                reason=('Доступне оновлення' if allowed else
                        'Пристрій із цим Hardware ID не знайдено' if not targets else
                        'Запропонована версія не новіша за встановлену' if 'current' in verdicts else
                        'Потрібна ручна перевірка класу або типу оновлення')
                publish({'key':key,'source':'Windows Update','name':u['name'],'provider':u.get('provider') or 'Microsoft Update','hwid':hwid,'version':installed+' → '+(version or 'версія в назві не вказана'),'status':'ready' if allowed else 'current' if 'current' in verdicts else 'review','message':reason,'allowed':allowed},dict(u,source='wu'))
        except Exception as e: log('Windows Update: '+str(e));change(error=(STATE['error']+' ' if STATE['error'] else '')+'Не вдалося перевірити Windows Update; див. журнал.')
    partial=STOP.is_set() or bool(STATE['error'])
    change(scanned=True,phase='Сканування зупинено' if STOP.is_set() else 'Сканування завершено з помилками' if partial else 'Сканування завершено',percent=STATE['scanDone']*100//max(1,STATE['scanTotal']) if partial and use_dp else 100);log(STATE['phase'])
def wu_verdict(d,u,offered):
    """Status of a Windows Update driver offer for one matching device."""
    if d.get('Code')==28:return 'missing'
    current=engine.version_tuple(d.get('Version'))
    # A device with a problem code (10, 43...) also benefits from a WU offer;
    # the same-vendor no-downgrade rule still applies.
    if offered and current and driver_status.same_vendor(u.get('provider'),d.get('Provider')):
        return 'outdated' if offered>current else 'current'
    # Different vendor, or no numeric version in the title: Windows Update's
    # own applicability rules already established that the offer ranks higher.
    return 'outdated'

def scan_microsoft_catalog():
    """Independent metadata-only source. Search result titles are not proof of compatibility."""
    with LOCK: devices=list(STATE['devices'])
    target=catalog.default_os()
    # Skip only known system devices and Windows Update offers already verified
    # by the OS. Other physical devices can be inspected; unsupported classes
    # remain manual and cannot be installed automatically.
    jobs=[d for d in devices if not inbox_device(d) and
          d.get('DriverStatus') not in ('system','outdated') and
          d.get('Instance') and mscatalog.device_ids(d)]
    jobs.sort(key=lambda d:(d.get('Code')!=28,
                           not engine.dp_update_allowed(d),
                           lookup_order(d)))
    change(msStatus='running',msDone=0,msTotal=len(jobs),msMatches=0,
           phase='Microsoft Catalog · перевірка метаданих',percent=0)
    source=online_catalog.MicrosoftLookup(STOP.is_set,log)
    matches=done=unresolved=0
    for d in jobs:
        if STOP.is_set() or source.blocked:break
        name=d.get('Name') or 'Невідомий пристрій'
        change(phase='Microsoft Catalog · '+name,detail=None)
        result=source.lookup(d,target)
        done+=1
        with LOCK:
            d['MicrosoftLookups']=result['lookups']
            d['MicrosoftCatalog']=result['rows'][:25]
            if result['lookups']:d['MicrosoftQuery']=result['lookups'][0]['id']
        selected=result['candidate']
        if selected:
            row,meta,verdict,note=selected
            offered=meta['version']
            old_version=engine.version_tuple(d.get('AvailableVersion'))
            previous=d.get('DriverStatus')
            # Do not replace a valid newer proposal with a worse or
            # incomparable catalog result. Keep one automatic choice/device.
            with LOCK:
                old_rows=[r for r in STATE['rows'] if
                    PRIVATE.get(r['key'],{}).get('instance')==d['Instance']
                    and r.get('canCheck') and r.get('status')=='review']
            old_meta=next((r.get('catalogMetadata',{}) for r in old_rows
                           if r.get('metadataVerdict') in ('newer','missing','vendor')), {})
            existing=bool(old_meta)
            comparable=driver_status.same_vendor(old_meta.get('provider'),meta.get('provider'))
            prefer=(not existing or (verdict in ('newer','missing','vendor') and
                    comparable and (engine.version_tuple(offered) or ()) >= (old_version or ())))
            if prefer:
                status={'newer':'offered','vendor':'offered','missing':'missing',
                        'not_newer':'catalog_current'}.get(verdict,initial_status(d))
                mark_device(d,status,offered,'Microsoft Catalog',note)
                can_check=verdict in ('newer','missing','vendor') and not engine.RISK.search(name)
                if can_check:
                    matches+=1
                    # Avoid two packages for one device in bulk update.
                    for old in old_rows:
                        row_status(old['key'],canCheck=False,allowed=False,
                                   message='Заміщено вибраним пакетом Microsoft Catalog')
                key=secrets.token_hex(8)
                publish({'key':key,'source':'Microsoft Catalog','name':name,
                         'provider':meta.get('provider') or 'Microsoft Catalog',
                         'hwid':next((h for h in meta['ids'] if mscatalog.exact_windows_match(d,h)),''),
                         'version':str(d.get('Version') or '—')+' → '+offered,
                         'catalogMetadata':dict(meta,origin='Microsoft Catalog: AMD64, ОС та ID перевірено'),
                         'metadataVerdict':verdict,'status':'current' if verdict=='not_newer' else 'review',
                         'message':note,'allowed':False,'canCheck':can_check},
                        {'source':'mscab','instance':d['Instance'],'alternatives':[row],
                         'catalog_version':offered,'catalog_provider':meta.get('provider','')})
            log(f'Microsoft Catalog · {name}: {d.get("Version") or "—"} → {offered} · {note}')
        else:
            unresolved+=1
            if not d.get('AvailableVersion'):
                mark_device(d,note=result['note'],source='Microsoft Catalog')
            log(f'Microsoft Catalog · {name}: {result["note"]}')
        change(msDone=done,msMatches=matches,percent=round(100*done/max(1,len(jobs))),detail=None)
    status='stopped' if STOP.is_set() else 'partial' if source.blocked or source.exhausted or source.errors else 'complete'
    change(msStatus=status,msDone=done,msMatches=matches,
           phase='Сканування зупинено' if STOP.is_set() else 'Перевірку метаданих завершено' if status=='complete' else 'Microsoft Catalog · неповна перевірка',
           detail=None)
    log(f'Microsoft Catalog: {done}/{len(jobs)} пристроїв; {source.searches} пошуків, {source.details_count} карток; {matches} кандидатів; {unresolved} без підтвердженої версії; статус {status}')

def check_package(key,shared_probe=None,finish=True,devices=None):
    row=next(r for r in STATE['rows'] if r['key']==key)
    private=PRIVATE[key]
    prepared=None
    row_status(key,status='working',canCheck=False,message='Повне завантаження пакета для перевірки Windows')
    change(phase=row['source']+' · завантаження для перевірки · '+row['name'],detail=0)
    try:
        device=next((d for d in (devices if devices is not None else catalog.scan_devices()) if d.get('Instance')==private['instance']),None)
        if not device:raise ValueError('Пристрій більше не підключено')
        def inspect(probe):
            if private['source']=='mscab':
                note='Microsoft Catalog: сумісний варіант не підтверджено в межах перевірених записів'
                attempted=0;not_newer=[]
                alternatives=private.get('alternatives',[])
                current=engine.version_tuple(device.get('Version'))
                # A generic Microsoft driver's number (10.0.x) is not comparable
                # with vendor versions; Windows ranking decides after download.
                comparable=device.get('Code')!=28 and not driver_status.generic_driver(device)
                for candidate,meta in mscatalog.matching_details(device,alternatives,catalog.default_os(),probe,lambda msg:log('Microsoft Catalog · '+row['name']+' · '+msg)):
                    if STOP.is_set() or attempted>=2:break
                    current=engine.version_tuple(device.get('Version'))
                    offered=engine.version_tuple(meta['version'])
                    if private.get('catalog_version') and offered!=engine.version_tuple(private['catalog_version']):
                        note='Метадані змінилися; повторіть сканування';continue
                    if private.get('catalog_provider') and not driver_status.same_vendor(private['catalog_provider'],meta.get('provider')):
                        note='Виробник змінився; повторіть сканування';continue
                    if comparable and current and offered and driver_status.same_vendor(device.get('Provider'),meta.get('provider')) and offered<=current:
                        not_newer.append(meta['version'])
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
                    if result and engine.version_tuple(result['version'])!=offered:
                        result=None;note='Версія INF відрізняється від картки Microsoft; пакет відхилено'
                    log('Microsoft Catalog · '+row['name']+' · '+note)
                    if result and result['status'] in ('outdated','missing','current'):
                        with LOCK:
                            private['url']=url;private['updateid']=candidate['id']
                        return result,note
                    if probe.downloaded>=probe.max_download:break
                if not attempted and not_newer:
                    newest=max(not_newer,key=lambda v:engine.version_tuple(v) or ())
                    return {'version':newest,'status':'catalog-current','provider':'Microsoft Catalog'},(
                        'Збіг за ОС, AMD64 і Hardware ID у каталозі. Серед перевірених записів новішої версії немає; '
                        'встановлено '+str(device.get('Version'))+', знайдено '+newest+'. CAB не завантажувався.')
                return None,note
            files,note=probe.files(private['url'],private['source'])
            if private.get('catalog_inf'):
                files=[p for p in files if p.name.casefold()==private['catalog_inf'].casefold()]
                if not files and not note:note='INF з індексу відсутній у завантаженому ZIP'
            result=None
            if not note:result,note=driver_status.choose(device,files)
            if result and private.get('catalog_version') and engine.version_tuple(result['version'])!=engine.version_tuple(private['catalog_version']):
                return None,'Версія INF відрізняється від метаданих каталогу; автоматичне встановлення заблоковано'
            return result,note
        if private['source']=='torrent':
            import torrentpack
            def charge(n):
                if STOP.is_set():raise RuntimeError('Зупинено')
                if shared_probe is not None:
                    if shared_probe.downloaded+n>shared_probe.max_download:raise torrentpack.BudgetExceeded('Пакет перевищує залишок ліміту групи; перевірте окремо')
                    shared_probe.downloaded+=n
            def torrent_phase(msg):
                change(phase=msg+' · '+row['name'],detail=None);log(msg)
            prepared,package_root,inf=torrentpack.prepare(private['torrent_meta'],STOP.is_set,charge,torrent_phase)
            result,note=driver_status.choose(device,[inf])
            if result and engine.version_tuple(result['version'])!=engine.version_tuple(private['catalog_version']):
                result=None;note='Версія INF з torrent не відповідає GitHub-індексу'
        elif shared_probe is not None:
            result,note=inspect(shared_probe)
        else:
            with tempfile.TemporaryDirectory(prefix='driverfinder-check-',ignore_cleanup_errors=True) as td:
                probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=512*1024**2,max_download=512*1024**2,full=True)
                result,note=inspect(probe)
        d=next((d for d in STATE['devices'] if d.get('Instance')==private['instance']),None)
        if result and d and result['status']!='catalog-current':
            previous=d.get('DriverStatus')
            if previous not in ('outdated','current') or result['status']=='outdated' and (
                    previous!='outdated' or (engine.version_tuple(result['version']) or ())>(engine.version_tuple(d.get('AvailableVersion')) or ())):
                mark_device(d,result['status'],result['version'],row['source'],note)
        eligible=bool(result and result['status'] in ('outdated','missing') and not STOP.is_set())
        if eligible:
            with LOCK:
                private['expected_version']=result['version']
                if result.get('provider'):private['expected_provider']=result['provider']
                if prepared is not None:
                    private['torrent_temp']=prepared;private['torrent_root']=str(package_root);private['torrent_inf']=str(inf);prepared=None
        outcome='ready' if eligible else 'current' if result and result['status'] in ('current','catalog-current') else 'review'
        row_status(key,status=outcome,allowed=eligible,canCheck=False,
                   version=str(device.get('Version') or '—')+' → '+(result['version'] if result else 'не підтверджено'),message=note)
        log(row['source']+' · '+row['name']+': '+note)
    except Exception as e:
        row_status(key,status='review',allowed=False,canCheck=(type(e).__name__=='BudgetExceeded' and not STOP.is_set()),message=str(e)[:400])
        log(row['name']+': '+str(e))
    finally:
        if prepared is not None:prepared.cleanup()
        if finish:change(phase='Перевірку пакета завершено',percent=100,detail=None)

def verify_batch(keys,limit=768*1024**2):
    # One hardware snapshot for the whole batch instead of a WMI scan per package.
    devices=catalog.scan_devices()
    with tempfile.TemporaryDirectory(prefix='driverfinder-batch-',ignore_cleanup_errors=True) as td:
        probe=driver_status.Probe(td,STOP.is_set,lambda n:change(detail=n),max_archive=512*1024**2,max_download=limit,full=True)
        for i,key in enumerate(keys):
            if STOP.is_set():break
            with LOCK:
                row=next((r for r in STATE['rows'] if r['key']==key),None)
                can_check=bool(row and row.get('canCheck') and row['status']=='review' and PRIVATE.get(key,{}).get('source') in ('dp','mscab','torrent'))
            if can_check:
                if probe.downloaded>=probe.max_download:
                    row_status(key,message='Ліміт завантаження вичерпано; натисніть «Перевірити», щоб перевірити окремо');continue
                check_package(key,probe,False,devices)
            change(percent=round(100*(i+1)/max(1,len(keys))),detail=None)

def update_all_verified(keys,allow_without):
    verify_batch(keys)
    if STOP.is_set():
        change(phase='Оновлення зупинено до встановлення')
        return
    with LOCK:
        ready=[r['key'] for r in STATE['rows'] if r['key'] in keys and r.get('allowed') and r['status']=='ready']
    if not ready:
        change(phase='Немає підтверджених оновлень',percent=100,detail=None)
        return
    install(ready,allow_without)

def install(keys,allow_without):
    if not engine.is_admin():raise RuntimeError('Перезапустіть EXE звичайним кліком і підтвердьте UAC.')
    change(phase='Створення точки відновлення',percent=None,detail=None,done=0,total=len(keys),reboot=False)
    try:
        r=engine.ps('restore');change(restore='Створено №'+str(r.get('sequence')));log('Точку відновлення підтверджено')
    except Exception as e:
        change(restore='Не вдалося створити');log('Точка відновлення: '+str(e))
        if not allow_without:raise RuntimeError('Встановлення зупинено: точку відновлення не створено. Увімкніть захист системи або явно дозвольте продовження без неї.')
    keys=sorted(keys,key=lambda k:PRIVATE[k]['source']!='wu');total=len(keys);processed=0
    for key in keys:
        if STOP.is_set() or STATE['reboot']:break
        private=PRIVATE[key];row=next(r for r in STATE['rows'] if r['key']==key);name=row['name'];row_status(key,status='working',message='Виконується')
        def emit(phase,detail=None):change(phase=phase+' · '+name,detail=detail);row_status(key,message=phase)
        try:
            if private['source']=='wu':
                emit('Перевірка пакета'); result=engine.ps('apply','-UpdateID',private['id'],'-Revision',private['revision'],phase=lambda p:emit({'download':'Завантаження через Windows Update','install':'Встановлення через Windows Update'}.get(p,p)))
            else:result=engine.install_dp(private,emit)
            outcome=result.get('outcome','error');message=result.get('message','Невідомий результат');row_status(key,status=outcome,message=message,allowed=False);log(name+': '+message)
            if result.get('reboot'):change(reboot=True)
        except Exception as e:row_status(key,status='error',message=str(e)[:400],allowed=False);log(name+': '+str(e))
        finally:
            prepared=private.pop('torrent_temp',None)
            if prepared is not None:prepared.cleanup()
        processed+=1;change(done=processed,percent=round(100*processed/total),detail=None)
    change(phase='Потрібне перезавантаження' if STATE['reboot'] else 'Зупинено після поточного пакета' if STOP.is_set() else 'Операцію завершено',scanned=False);log(STATE['phase'])
def start(kind,fn,*args):
    with LOCK:
        if STATE['busy']:raise ValueError('Операція вже виконується')
        STOP.clear();change(busy=True,kind=kind,error='',percent=None,detail=None,phase='Підготовка')
        def work():
            try:fn(*args)
            except Exception as e:change(error=str(e)[:700],phase='Операцію перервано');log(str(e))
            finally:change(busy=False,detail=None)
        threading.Thread(target=work,daemon=True).start()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,body,mime='application/json; charset=utf-8'):
        if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY');self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'");self.end_headers();self.wfile.write(body)
    def host(self):return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def do_GET(self):
        if not self.host() or self.path!=f'/{TOKEN}/':return self.send(404,{'error':'Not found'})
        self.send(200,(ROOT/'DriverFinderByFilonenko.html').read_bytes(),'text/html; charset=utf-8')
    def do_POST(self):
        if not self.host() or self.headers.get('Origin')!=f'http://127.0.0.1:{self.server.server_port}' or self.headers.get('X-DriverFinder')!='1' or not self.path.startswith(f'/{TOKEN}/'):return self.send(403,{'error':'Forbidden'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            limit=16*1024*1024 if self.path==f'/{TOKEN}/browser-result' else 65536
            if not 0<n<=limit:raise ValueError('Некоректний запит')
            data=json.loads(self.rfile.read(n));action=self.path[len(TOKEN)+2:]
            if not isinstance(data,dict):raise ValueError('Некоректний запит')
            if action=='state':
                with LOCK:
                    # Only a same-origin authenticated browser state poll counts as
                    # UI activity. The Python supervisor's own probes do not count.
                    if self.headers.get('User-Agent','').startswith('Mozilla/'):
                        STATE['uiTicks'] = STATE.get('uiTicks',0)+1
                    return self.send(200,dict(STATE,admin=engine.is_admin(),supported=engine.supported(),os=catalog.default_os() if engine.supported() else ''))
            if action=='stop':STOP.set();return self.send(200,{'ok':True})
            if action in ('browser-approve','browser-wait','browser-result','browser-view','browser-open'):
                global BROWSER_REPLY
                with LOCK:
                    task=STATE.get('browserTask')
                    if not BROWSER_ENABLED or not task or data.get('id')!=task['id']:raise ValueError('Перевірка вже завершена')
                    if action=='browser-open':
                        if not task['verify'] or task['openRequested']:raise ValueError('Відкриття каталогу не очікується')
                        change(browserTask=dict(task,openRequested=True,view='loading'),phase='DriverFinder · відкриття каталогу за підтвердженням')
                    elif action=='browser-approve':
                        if not task['verify'] or not task['openRequested']:raise ValueError('Спочатку відкрийте каталог')
                        change(browserTask=dict(task,approved=task['approved']+1))
                    elif action=='browser-wait':
                        change(browserTask=dict(task,verify=True,view='challenge'),phase='DriverFinder · підтвердьте перевірку у вікні каталогу')
                    elif action=='browser-view':
                        view=data.get('view')
                        if view not in ('loading','challenge','catalog','not_found','unknown','denied','wrong','invalid'):
                            raise ValueError('Некоректний стан сторінки')
                        detail=str(data.get('detail') or '')[:500] if view=='wrong' else ''
                        if task['view']!=view or task.get('viewNote','')!=detail:
                            change(browserTask=dict(task,view=view,viewNote=detail))
                            if view=='wrong' and detail:
                                log('Каталог: '+detail)
                            if view=='not_found':
                                log('Каталог: драйвер для цього Hardware ID відсутній; CAPTCHA не показано.')
                            elif view=='catalog':
                                log('Каталог: звичайна сторінка відкрита; CAPTCHA не показано.')
                            elif view=='challenge':
                                log('Каталог: потрібна ручна перевірка Cloudflare.')
                    else:
                        if BROWSER_REPLY is not None:raise ValueError('Відповідь уже отримано')
                        if data.get('status')=='catalog':
                            if task['verify'] and (not task['openRequested'] or not task['approved']):raise ValueError('Потрібне ручне підтвердження')
                            status=browserflow.page_status(data.get('html'),task['url'],data.get('url'))
                            if status!='catalog':
                                reason=browserflow.mismatch_reason(task['url'],data.get('url'),data.get('html')) or ('Стан сторінки: '+status)
                                log('Каталог: '+reason)
                                raise ValueError(reason)
                            ident=browserflow.page_identity(task['url'])
                            links,_=catalog.parse_page(data['html'],ident[0])
                            log('Каталог: Hardware ID та ОС підтверджено; ZIP-посилань: '+str(len(links)))
                            BROWSER_REPLY={'status':'catalog','html':data['html']}
                        else:BROWSER_REPLY={'status':'error','message':str(data.get('message','Доступ не підтверджено'))[:300]}
                return self.send(200,{'ok':True})
            if not engine.supported():raise ValueError('Потрібна Windows 10/11 x64')
            with LOCK:
                if action=='scan':start('scan',scan,data.get('dp') is True,data.get('turbo') is True,data.get('ms') is True,True,data.get('torrent') is True)
                elif action=='check-package':
                    key=data.get('key')
                    if not STATE['scanned'] or not isinstance(key,str) or not any(r['key']==key and r.get('canCheck') and r['status']=='review' for r in STATE['rows']) or PRIVATE.get(key,{}).get('source') not in ('dp','mscab','torrent'):
                        raise ValueError('Пакет недоступний для перевірки')
                    start('check',check_package,key)
                elif action in ('verify-batch','update-all'):
                    keys=data.get('keys')
                    available={r['key'] for r in STATE['rows'] if (r.get('allowed') and r['status']=='ready') or (r.get('canCheck') and r['status']=='review' and PRIVATE.get(r['key'],{}).get('source') in ('dp','mscab','torrent'))}
                    if not STATE['scanned'] or not isinstance(keys,list) or not keys or len(keys)!=len(set(keys)) or not set(keys)<=available or data.get('confirmed') is not True:raise ValueError('Потрібне підтвердження пакетів')
                    if action=='update-all':
                        if not engine.is_admin():raise ValueError('Потрібні права адміністратора')
                        start('install',update_all_verified,keys,data.get('withoutRestore') is True)
                    else:start('check',verify_batch,keys)
                elif action=='install':
                    keys=data.get('keys');available={r['key'] for r in STATE['rows'] if r['allowed'] and r['status']=='ready'}
                    if not STATE['scanned'] or not isinstance(keys,list) or not keys or len(keys)!=len(set(keys)) or not set(keys)<=available or data.get('confirmed') is not True:raise ValueError('Спочатку виберіть доступні пакети та підтвердьте встановлення')
                    if not engine.is_admin():raise ValueError('Потрібні права адміністратора')
                    start('install',install,keys,data.get('withoutRestore') is True)
                else:return self.send(404,{'error':'Not found'})
            self.send(200,{'ok':True})
        except Exception as e:self.send(400,{'error':str(e)[:700]})
def main():
    if os.name=='nt' and not engine.is_admin() and '--no-elevate' not in sys.argv:
        code=ctypes.windll.shell32.ShellExecuteW(None,'runas',sys.executable,subprocess.list2cmdline([str(Path(__file__).resolve()),'--no-elevate']),str(ROOT),1)
        if code>32:return
        print('UAC declined: read-only mode.',flush=True)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        url=f'http://127.0.0.1:{server.server_port}/{TOKEN}/';print('Driver finder by Filonenko v2: '+url+'\nKeep this window open until installation ends.',flush=True)
        threading.Timer(.4,lambda:webbrowser.open(url)).start()
        try:server.serve_forever()
        except KeyboardInterrupt:pass
if __name__=='__main__':main()
