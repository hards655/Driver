"""Pinned, compressed hardware index fetched from GitHub into RAM only."""
import hashlib, json, re, struct, zlib
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit
from urllib.error import HTTPError

NAME='driver-index-26082.dfi'
URL='https://raw.githubusercontent.com/hards655/Driver/main/index/'+NAME
SIZE=12492678
SHA256='49f12fb6df737592fc79788aeb19e79a9df0d7f97f14032ebf3505a9675b2d53'
HEADER_SHA256='e99255a48ee26f168f19163163297f33d90bbc495c0c0d7752a6f9108a205da0'

class RestrictedRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        if u.scheme!='https' or u.hostname not in ('raw.githubusercontent.com','github.com','release-assets.githubusercontent.com','objects.githubusercontent.com') or u.username or u.password or u.port not in (None,443):
            raise HTTPError(req.full_url,code,'Blocked redirect',headers,fp)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(stop=lambda:False):
    request=Request(URL,headers={'User-Agent':'DriverFinder/3.0-alpha.4','Accept-Encoding':'identity'})
    data=bytearray()
    with build_opener(RestrictedRedirect()).open(request,timeout=12) as response:
        while True:
            if stop():raise RuntimeError('Сканування зупинено')
            block=response.read(128*1024)
            if not block:break
            data.extend(block)
            if len(data)>SIZE:raise ValueError('GitHub: індекс перевищує очікуваний розмір')
    if len(data)!=SIZE or hashlib.sha256(data).hexdigest()!=SHA256:
        raise ValueError('GitHub: розмір або SHA256 індексу не збігається')
    return bytes(data)

def shard_number(hwid):
    return int.from_bytes(hashlib.sha256(hwid.upper().encode('utf-8')).digest()[:2],'big')%1024

class Index:
    def __init__(self,data,header_hash=HEADER_SHA256):
        if len(data)<8 or data[:4]!=b'DFI1':raise ValueError('Некоректний формат індексу')
        length=struct.unpack('>I',data[4:8])[0]
        if not 0<length<=128*1024 or 8+length>len(data):raise ValueError('Некоректний заголовок індексу')
        header=data[8:8+length]
        if hashlib.sha256(header).hexdigest()!=header_hash:raise ValueError('SHA256 заголовка не збігається')
        parsed=json.loads(header)
        self.shards=parsed['shards']
        if parsed['format']!=1 or len(self.shards)!=1024:raise ValueError('Невідома версія індексу')
        self.data=data;self.start=8+length;self.cache={}
    def rows(self,hwid,build):
        hwid=hwid.upper();i=shard_number(hwid)
        if i not in self.cache:
            offset,length,digest=self.shards[i]
            if type(offset)!=int or type(length)!=int or offset<0 or not 0<length<=512*1024 or self.start+offset+length>len(self.data):
                raise ValueError('Некоректний блок індексу')
            block=self.data[self.start+offset:self.start+offset+length]
            if hashlib.sha256(block).hexdigest()!=digest:raise ValueError('SHA256 блоку не збігається')
            dec=zlib.decompressobj();raw=dec.decompress(block,8*1024**2+1)
            if len(raw)>8*1024**2 or not dec.eof or dec.unused_data or dec.unconsumed_tail:
                raise ValueError('Некоректне розпакування блоку')
            self.cache[i]=json.loads(raw)
        rows=[r for r in self.cache[i].get(hwid,[]) if len(r)==8 and type(r[6])==int and r[6]<=build]
        # Highest DriverPack ranking, then newest date and numeric version.
        def version(row):
            return tuple(map(int,row[1].split('.')))
        return sorted(rows,key=lambda r:(r[5],r[7],version(r)),reverse=True)

def lookup(devices,target,build,stop=lambda:False):
    if target not in ('windows-10-x64','windows-11-x64') or not devices or stop():return {}
    index=Index(fetch(stop));result={}
    from dp_index import repack_url
    for d in devices:
        if stop():break
        instance=d.get('Instance')
        if not instance:continue
        for h in d.get('Ids') or []:
            if not isinstance(h,str) or len(h)>512:continue
            rows=index.rows(h,build)
            for vendor,version,pack,directory,inf,rank,minimum,date in rows:
                if not re.fullmatch(r'DP_[A-Za-z0-9_-]+',pack or ''):continue
                if not re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}',version or ''):continue
                if not re.fullmatch(r'[^/\\:*?"<>|\x00-\x1f]+\.inf',inf or '',re.I):continue
                result[instance]={'hwid':h.upper(),'provider':vendor,'version':version,'pack':pack+'.7z',
                    'directory':directory,'inf':inf,'rank':rank,'zip':repack_url(pack,directory),
                    'origin':'GitHub index 26082 · metadata only'}
                break
            if instance in result:break
    return result
