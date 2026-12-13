"""Independent Microsoft metadata discovery. No CAB/ZIP downloads here."""
from urllib.error import HTTPError
import time
import catalog,mscatalog,metadata_compare,engine

class MicrosoftLookup:
    def __init__(self,stop,emit,search_limit=64,detail_limit=160,interval=.8):
        self.stop=stop
        self.emit=emit
        self.search_limit=search_limit
        self.detail_limit=detail_limit
        self.interval=interval
        self.searches=self.details_count=self.errors=0
        self.blocked=self.exhausted=False
        self.search_cache={}
        self.detail_cache={}
        self.next_start=0

    def _get(self,key,cache,kind,fn):
        if key in cache:return cache[key]
        if self.stop() or self.blocked:return None
        counter='searches' if kind=='search' else 'details_count'
        limit=self.search_limit if kind=='search' else self.detail_limit
        if getattr(self,counter)>=limit:
            self.exhausted=True
            return None
        while not self.stop() and time.monotonic()<self.next_start:
            time.sleep(min(.1,max(0,self.next_start-time.monotonic())))
        if self.stop():return None
        self.next_start=time.monotonic()+self.interval
        setattr(self,counter,getattr(self,counter)+1)
        try:
            cache[key]=fn(key)
        except HTTPError as exc:
            self.errors+=1
            if exc.code in (403,429):self.blocked=True
            self.emit(f'Microsoft Catalog {kind}: HTTP {exc.code}')
            cache[key]=None
        except Exception as exc:
            self.errors+=1
            self.emit(f'Microsoft Catalog {kind}: {str(exc)[:150]}')
            cache[key]=None
        return cache[key]

    def lookup(self,d,target):
        result={'lookups':[],'rows':[],'candidate':None,'note':'Немає підтвердженої версії серед перевірених записів'}
        if target not in ('windows-10-x64','windows-11-x64'):return result
        # Try specific hardware IDs (SUBSYS / interface) first, then base IDs.
        # Exact original hardware/compatible IDs are required in detail pages.
        ids=mscatalog.device_ids(d)
        ids=sorted(ids,key=lambda h:('&SUBSYS_' not in h and '&MI_' not in h,'&REV_' in h,-len(h)))
        seen=set(); inspected=0; all_rows=[]; options=[]
        for hwid in ids:
            if self.stop() or self.blocked:break
            rows=self._get(hwid,self.search_cache,'search',mscatalog.search)
            result['lookups'].append({'id':hwid,'count':len(rows) if rows is not None else None})
            if rows is None:continue
            all_rows.extend(rows)
            compatible=[r for r in rows if mscatalog.os_supported(r.get('products'),target)]
            per_alias=0
            for row in compatible:
                guid=row['id']
                if guid in seen:continue
                if self.stop() or self.blocked or inspected>=12 or per_alias>=4:break
                seen.add(guid);inspected+=1;per_alias+=1
                meta=self._get(guid,self.detail_cache,'details',mscatalog.details)
                if not meta or mscatalog.preflight(d,meta,target):continue
                verdict,note=metadata_compare.verdict(d,meta)
                options.append((row,meta,verdict,note))
            # An older or wrong-vendor candidate does not end alias search.
            if any(x[2] in ('newer','missing','vendor') for x in options) or inspected>=12:break
        result['rows']=list({r['id']:r for r in all_rows}.values())
        if options:
            # Same-vendor newer packages first. For generic Microsoft drivers
            # vendor replacement is preliminary, not a numeric upgrade.
            priority={'newer':4,'missing':3,'vendor':2,'not_newer':1,'unknown':0}
            result['candidate']=max(options,key=lambda x:(priority[x[2]],engine.version_tuple(x[1]['version']) or ()))
        elif self.blocked:result['note']='Доступ до Microsoft Catalog обмежено'
        elif self.exhausted:result['note']='Ліміт перевірки метаданих вичерпано'
        return result
