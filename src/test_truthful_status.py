import unittest
from unittest.mock import patch
import catalog,server
ID=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
OS='windows-10-x64'
class TruthfulStatusTests(unittest.TestCase):
    def test_primary_public_listing(self):
        url=catalog.catalog_url(ID,OS)
        self.assertEqual(catalog.public_listing_url(url),'https://driverpack.io/ru/hwids/HDAUDIO%5CFUNC_01%26VEN_10EC%26DEV_0892')
        with patch.object(catalog,'build_opener') as opener:
            catalog.request(url)
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url,catalog.public_listing_url(url))
        with self.assertRaises(ValueError):catalog.public_listing_url('https://driverpack.io.evil/ru/hwids/test')
    def test_skip_only_healthy_virtuals(self):
        d={'Name':'Microsoft Kernel Debug Network Adapter','Instance':r'ROOT\KDNIC\0000','Ids':[r'ROOT\KDNIC'],'Code':0,'Class':'Net'}
        self.assertTrue(server.inbox_device(d))
        self.assertFalse(server.inbox_device(dict(d,Code=28)))
        self.assertTrue(server.inbox_device({'Name':'WAN Miniport (PPTP)','Code':0,'Ids':[]}))
        self.assertFalse(server.inbox_device({'Name':'Qualcomm Atheros','Code':0,'Class':'Net','Ids':[r'PCI\VEN_1969&DEV_10A1']}))
