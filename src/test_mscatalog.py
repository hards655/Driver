import unittest
from urllib.parse import urlsplit,parse_qs
import mscatalog
BASE=r'PCI\VEN_8086&DEV_0412'
FULL=BASE+r'&SUBSYS_04121849&REV_06'
GUID='8fdc8256-e39c-4706-aa14-ca85037e378d'
class MicrosoftTests(unittest.TestCase):
    def test_query_and_original_compatible(self):
        url=mscatalog.search_url(BASE)
        self.assertIn('%5C',url)
        self.assertIn('%26',url)
        self.assertEqual(parse_qs(urlsplit(url).query)['q'],[BASE])
        self.assertTrue(mscatalog.valid_url(url,BASE))
        self.assertFalse(mscatalog.valid_url(url.replace('microsoft.com','microsoft.com.example'),BASE))
        d={'Ids':[FULL],'CompatibleIds':[BASE]}
        self.assertEqual(mscatalog.device_ids(d)[0],BASE)
        self.assertTrue(mscatalog.exact_windows_match(d,BASE.lower()))
        self.assertFalse(mscatalog.exact_windows_match({'Ids':[FULL]},BASE))
    def test_results_and_unknown(self):
        raw='<table id="ctl00_catalogBody_updateMatches"><tr><td></td><td><a id="'+GUID+'_link">Intel Corporation - Display</a></td><td>Windows 10</td><td>Drivers (Video)</td><td>10/16/2017</td><td>n/a</td><td>100 MB</td></tr></table>'
        self.assertEqual(mscatalog.parse(raw)[0]['id'],GUID)
        self.assertEqual(mscatalog.parse('<span id="ctl00_catalogBody_noResultText">No results</span>'),[])
        with self.assertRaises(ValueError):mscatalog.parse('<html>Access denied</html>')
