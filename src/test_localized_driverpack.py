import unittest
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
