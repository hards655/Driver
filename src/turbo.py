"""Bounded read-only public catalog prefetch. No challenge or browser automation."""
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
import threading,time
import catalog

class Prefetch:
    def __init__(self,stop,workers=3,interval=.8):
        self.stop=stop
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='catalog')
        self.workers=workers;self.interval=interval
        self.lock=threading.Lock();self.slots=threading.BoundedSemaphore(workers)
        self.pending={};self.code=0;self.next_start=0
    def __enter__(self):return self
    def __exit__(self,*args):
        self.pool.shutdown(wait=True,cancel_futures=True)
    def _read(self,url):
        with self.slots:
            return self._limited_read(url)
    def _limited_read(self,url):
        # Share the original minimum request interval across workers. Only
        # overlap response latency; never evade a rate or access restriction.
        with self.lock:
            while True:
                if self.stop():raise catalog.BrowserUnavailable('Пошук зупинено')
                if self.code:raise HTTPError(url,self.code,'Catalog restricted',{},None)
                delay=self.next_start-time.monotonic()
                if delay<=0:break
                time.sleep(min(delay,.1))
            self.next_start=time.monotonic()+self.interval
        try:
            with catalog.request(url) as response:
                raw=response.read(8*1024*1024+1)
                if len(raw)>8*1024*1024:raise ValueError('Завелика відповідь каталогу')
                return raw.decode(response.headers.get_content_charset() or 'utf-8',errors='replace')
        except HTTPError as e:
            if e.code in (403,429):
                with self.lock:
                    if self.code!=429:self.code=e.code
            raise
    def prime(self,urls):
        # Only a small rolling window, not a queue of all hardware IDs.
        if self.stop() or self.code:return
        for url in dict.fromkeys(urls):
            if self.code or self.stop() or len(self.pending)>=self.workers:break
            if url not in self.pending:self.pending[url]=self.pool.submit(self._read,url)
    def read(self,url):
        if self.stop():raise catalog.BrowserUnavailable('Пошук зупинено')
        if self.code==429:raise HTTPError(url,429,'Rate limited',{},None)
        f=self.pending.pop(url,None)
        if f is not None:return f.result()
        return self._read(url)
    def guard(self,url):
        if self.code==429:raise HTTPError(url,429,'Rate limited',{},None)
    def devices(self,devices,lookup_ids,target,cache):
        for i,d in enumerate(devices):
            if self.stop():return
            ahead=[]
            for item in devices[i:i+self.workers]:
                ids=lookup_ids(item)
                if ids:
                    u=catalog.catalog_url(ids[0],target)
                    if u not in cache:ahead.append(u)
            # Drop irrelevant prefetch results to bound retained HTML.
            for u in list(self.pending):
                if u not in ahead:
                    f=self.pending[u]
                    if f.done() or f.cancel():self.pending.pop(u,None)
            self.prime(ahead)
            yield d
