import unittest
from unittest.mock import patch
import catalog,browserflow
ID=r'PCI\VEN_8086&DEV_0412'
OS='windows-10-x64'
URL=catalog.catalog_url(ID,OS)
ZIP='https://dl.driverpack.io/driverpacks/repack/Video_Intel-NT/Intel/FORCED/10x64/RTM/HD5000_20.19.15.5171/Intel-FORCED-10x64-RTM-HD5000_20.19.15.5171-drp.zip'
# Representative markup using the public catalog fields shown for this ID.
RAW='<h1>'+ID+'</h1><p>Version: <b>20.19.15.5171</b> (recommended)</p><p>Date: 04.11.2020</p><p>Manufacturer: Intel Corporation</p><p>Operating Systems: Windows 10 x64</p><p>Device ID: '+ID+'</p><p>File *.inf: igdlh64.inf</p><a href="'+ZIP+'">Download ZIP</a><a href="https://driverpack.io/install.exe">Install drivers automatically</a>'
class MetadataTests(unittest.TestCase):
    def test_visible_fields_and_zip(self):
        m=catalog.page_metadata(RAW,ID,OS)
        self.assertEqual(m['version'],'20.19.15.5171')
        self.assertEqual(m['provider'],'Intel Corporation')
        self.assertEqual(m['inf'],'igdlh64.inf')
        self.assertEqual(m['date'],'04.11.2020')
        self.assertEqual(catalog.parse_page(RAW,ID)[0],[ZIP])
        self.assertEqual(catalog.page_metadata(RAW,ID,'windows-10-x86'),{})
        self.assertEqual(catalog.page_metadata(RAW,ID.replace('0412','0416'),OS),{})
    def test_metadata_without_zip_and_cache(self):
        events=[];cache={}
        raw=RAW.replace(ZIP,'https://example.com/driver.zip')
        with patch.object(catalog.time,'sleep'):
            for _ in range(2):
                rows,note=catalog.fetch_candidates([ID],OS,cache,page_reader=lambda url:raw,on_metadata=lambda *x:events.append(x))
                self.assertEqual(rows,[])
        self.assertEqual(len(events),2)
        self.assertEqual(events[0][1]['version'],'20.19.15.5171')
    def test_missing_query_requires_explicit_package_os(self):
        actual=URL.split('?')[0]
        self.assertEqual(browserflow.page_status(RAW,URL,actual),'catalog')
        self.assertEqual(browserflow.page_status(RAW.replace('Windows 10 x64','Windows 10 x86'),URL,actual),'wrong')
        self.assertEqual(browserflow.page_status(RAW,URL,actual+'?os=windows-10-x86'),'wrong')
    def test_prefer_exact_catalog_version(self):
        old=ZIP.replace('20.19.15.5171','20.19.15.5166')
        self.assertEqual(catalog.preferred_links([old,ZIP],{'version':'20.19.15.5171'}),[ZIP])
