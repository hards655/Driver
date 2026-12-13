import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog

FULL=r'PCI\VEN_8086&DEV_0412&SUBSYS_04121849&REV_06'
NO_REV=r'PCI\VEN_8086&DEV_0412&SUBSYS_04121849'
BASE=r'PCI\VEN_8086&DEV_0412'
OS='windows-10-x64'
ZIP='https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip'

class LookupTests(unittest.TestCase):
    def test_alias_order_and_dedup(self):
        self.assertEqual(catalog.lookup_ids([FULL]),[BASE,NO_REV,FULL])
        self.assertEqual(catalog.lookup_ids([BASE,NO_REV,FULL]),[BASE,NO_REV,FULL])
        self.assertEqual(catalog.lookup_ids([r'USB\VID_1234&PID_5678&MI_01']),[r'USB\VID_1234&PID_5678&MI_01'])
    def test_not_found_then_base_success(self):
        calls=[];events=[]
        def page(url):
            calls.append(url)
            hwid=[x for x in (FULL,NO_REV,BASE) if catalog.catalog_url(x,OS)==url][0]
            text=hwid.replace('&','&amp;')
            if hwid!=FULL:
                return '<h1>'+text+'</h1><p>The drivers were not found in the catalog.</p>'
            return '<h1>'+text+'</h1><p>Windows 10 x64</p><a href="'+ZIP+'">Download ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([FULL],OS,page_reader=page,on_lookup=lambda *x:events.append(x))
        self.assertEqual(calls,[catalog.catalog_url(x,OS) for x in (BASE,NO_REV,FULL)])
        self.assertEqual(rows,[(FULL,catalog.catalog_url(FULL,OS),ZIP)])
        self.assertEqual(note,'')
        self.assertEqual([x[1] for x in events],['search','not_found','search','not_found','search','found'])
    def test_short_id_success_never_queries_full_id(self):
        calls=[]
        def page(url):
            calls.append(url)
            return '<h1>'+BASE.replace('&','&amp;')+'</h1><a href="'+ZIP+'">Download ZIP</a>'
        with patch.object(catalog.time,'sleep'):
            rows,note=catalog.fetch_candidates([FULL],OS,page_reader=page)
        self.assertEqual(calls,[catalog.catalog_url(BASE,OS)])
        self.assertEqual(rows,[(BASE,catalog.catalog_url(BASE,OS),ZIP)])
        self.assertEqual(note,'')
    def test_rate_limit_stops_alias_search(self):
        with patch.object(catalog.time,'sleep'),patch.object(catalog,'request',side_effect=HTTPError('url',429,'Rate limit',{},None)) as request:
            rows,note=catalog.fetch_candidates([FULL],OS)
        self.assertEqual(rows,[])
        self.assertIn('HTTP 429',note)
        self.assertEqual(request.call_count,1)
