"""v0.7.20: localized per-package DriverPack parser and verified public Realtek listing."""
from pathlib import Path
import json,sys
root=Path(sys.argv[1])
def replace(file,before,after):
    p=root/file;s=p.read_text(encoding='utf-8')
    if s.count(before)!=1:raise RuntimeError("Unexpected source "+file+": "+before[:140])
    p.write_text(s.replace(before,after),encoding='utf-8')

# Public link and fields observed on the exact HWID listing, retrieved through
# TinyFish. No freshness or install compatibility claim is made.
replace('catalog.py',"PUBLIC_ZIPS={",r'''PUBLIC_ZIPS={
    (r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892','windows-10-x64'): {
        'url':'https://dl.driverpack.io/driverpacks/repack/Sounds_Realtek/Realtek/FORCED/10x64/9273_Conexant/Realtek-FORCED-10x64-9273_Conexant-drp.zip',
        'version':'6.0.9273.1','date':'25.11.2021','provider':'Realtek',
        'inf':'HDXRT.inf','os':'Windows 10 x64','section':'AzaliaManufacturerID.NTamd64.6.0',
        'origin':'Збережене публічне посилання; перевірена сторінка /ru/hwids, актуальність не підтверджена',
        'listing':'https://driverpack.io/ru/hwids/HDAUDIO%5CFUNC_01%26VEN_10EC%26DEV_0892',
    },''')
# Keep existing English search URL and no automatic alternate request after
# access denial. Accept ordinary localized listing redirects only.
replace('catalog.py',"    return u.hostname == 'driverpack.io' and u.path.startswith('/en/hwids/')",r'''    m=re.fullmatch(r'/[a-z]{2}(?:-[a-z0-9]{2,3})?/hwids/([^/]+)/?',u.path,re.I)
    if u.hostname!='driverpack.io' or not m or not ID_RE.fullmatch(unquote(m[1])):return False
    return not u.query or any(u.query=='os='+target for target in OS_CHOICES)''')

replace('catalog.py','def page_metadata(raw,hwid,target):','def _legacy_page_metadata(raw,hwid,target):')
replace('catalog.py','def preferred_links(links,meta):',r'''class PackageText(Visible):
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

def preferred_links(links,meta):''')
replace('catalog.py',"                meta=page_metadata(raw,hwid,target)\n                if cache is not None:","""                meta=page_metadata(raw,hwid,target)
                # When cards exist, never infer a version-to-archive link
                # from the entire page or from the ZIP filename alone.
                records,structured=package_records(raw,hwid,target)
                if structured:
                    links=[meta['zip']] if meta.get('zip') and meta['zip'] in links else []
                if cache is not None:""")
# Report sources explicitly. Keep the existing automatic scan stop on 403/429.
replace('server.py',"log('DriverFinder: повторні запити зупинено; локальна база порожня. Microsoft Catalog доступний для ручного пошуку.')","""log('DriverFinder: прямий пошук обмежено; збережені ZIP та окремий Microsoft Catalog доступні. Інші пристрої не перевірено онлайн.')""")
replace('server.py',"""                    log(f'{name}: каталог повідомляє версію {meta["version"]}; {meta.get("provider") or ""}; {meta.get("inf") or ""}')""","""                    log(f'{name}: каталог повідомляє версію {meta["version"]}; {meta.get("provider") or ""}; {meta.get("inf") or ""}; {meta.get("origin") or "онлайн-картка"}')""")
replace('DriverFinderByFilonenko.html','Версія 0.7.19 TURBO · Windows x64','Версія 0.7.20 TURBO · Windows x64')

(root/'test_localized_driverpack.py').write_text(r'''import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog
ID=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
OS='windows-10-x64'
ZIP='https://dl.driverpack.io/driverpacks/repack/Sounds_Realtek/Realtek/FORCED/10x64/9273_Conexant/Realtek-FORCED-10x64-9273_Conexant-drp.zip'
OLD=ZIP.replace('9273','9239')
X86=ZIP.replace('10x64','10x86').replace('9273','9300')
def card(version,os,inf,section,url,hwid=ID,recommended=False):
    return (f'<div><p>Версия: {version}'+(' (рекомендуемая)' if recommended else '')+'</p>'
            f'<p>Дата: 25.11.2021</p><p>Тип устройства: звуковая карта</p><p>Производитель: Realtek</p>'
            f'<p>Операционные системы: {os}</p><p>DeviceID: {hwid}</p><p>Файл *.inf: {inf}</p>'
            f'<p>Раздел: {section}</p><a href="{url}">Скачать драйвер</a></div>')
RAW='<h1>'+ID+'</h1>'+card('6.0.9300.1','Windows 10 x86','HDARt.inf','AzaliaManufacturerID.NTX86.6.0',X86)+card('6.0.9273.1','Windows 10 x64','HDXRT.inf','AzaliaManufacturerID.NTamd64.6.0',ZIP,recommended=True)+card('6.0.9239.1','Windows 7 x64, Windows 10 x64','HDXRT.inf','AzaliaManufacturerID.NTamd64.6.0',OLD)
class LocalizedTests(unittest.TestCase):
    def test_localized_cards(self):
        rows,structured=catalog.package_records(RAW,ID,OS)
        self.assertTrue(structured)
        self.assertEqual([r['version'] for r in rows],['6.0.9273.1','6.0.9239.1'])
        self.assertEqual(catalog.page_metadata(RAW,ID,OS)['zip'],ZIP)
        with patch.object(catalog.time,'sleep'):
            found,note=catalog.fetch_candidates([ID],OS,{},page_reader=lambda url:RAW)
        self.assertEqual(found,[(ID,catalog.catalog_url(ID,OS),ZIP)])
    def test_realtek_seed_never_needs_catalog_access(self):
        events=[]
        with patch.object(catalog,'request',side_effect=AssertionError('network unnecessary')):
            found,note=catalog.fetch_candidates([ID+r'&SUBSYS_1849C892&REV_1003'],OS,catalog.public_index(OS),on_metadata=lambda *x:events.append(x))
        self.assertEqual(found,[(ID,catalog.catalog_url(ID,OS),ZIP)])
        self.assertEqual(events[0][1]['inf'],'HDXRT.inf')
        self.assertNotIn(catalog.catalog_url(ID,'windows-10-x86'),catalog.public_index('windows-10-x86'))
    def test_no_cross_card_association(self):
        raw='<h1>'+ID+'</h1>'+card('6.0.9273.1','Windows 10 x64','HDXRT.inf','AzaliaManufacturerID.NTamd64.6.0','https://example.org/a.exe')+card('6.0.9239.1','Windows 10 x64','HDXRT.inf','AzaliaManufacturerID.NTamd64.6.0',OLD,hwid=ID+'&SUBSYS_DEADBEEF')
        with patch.object(catalog.time,'sleep'):
            found,note=catalog.fetch_candidates([ID],OS,{},page_reader=lambda url:raw)
        self.assertFalse(found)
    def test_localized_url_allowlist(self):
        url=catalog.catalog_url(ID,OS).replace('/en/','/ru/')
        self.assertTrue(catalog.allowed(url))
        self.assertTrue(catalog.allowed(url.split('?')[0]))
        self.assertFalse(catalog.allowed(url.replace('driverpack.io','driverpack.io.evil')))
        self.assertFalse(catalog.allowed(url+'&other=1'))
''',encoding='utf-8')
p=root/'native/versioninfo.json';v=json.loads(p.read_text(encoding='utf-8'))
for key in ('FileVersion','ProductVersion'):
    v['FixedFileInfo'][key]['Patch']=20
    v['StringFileInfo'][key]='0.7.20.0'
p.write_text(json.dumps(v,indent=2),encoding='utf-8')
print('v0.7.20: localized DriverPack card parsing and public Realtek ZIP index.')
