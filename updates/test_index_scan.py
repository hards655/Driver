import unittest
from unittest.mock import patch

import catalog
import server
from test_direct_zip import FULL, ID, ZIP, OS


class IndexScanTests(unittest.TestCase):
    def test_default_scan_does_not_open_html_even_in_turbo(self):
        devices = [dict(Name='Intel GPU', Instance='gpu', Code=28, Class='Display', Ids=[FULL]),
                   dict(Name='Network', Instance='nic', Code=28, Class='Net', Ids=[r'PCI\VEN_10EC&DEV_8168'])]
        server.STOP.clear()
        server.change(error='')
        with patch.object(catalog, 'scan_devices', return_value=devices), patch.object(catalog, 'default_os', return_value=OS), patch.object(server.offline, 'build', return_value=({},0,0)), patch.object(catalog, 'request') as html, patch.object(server.engine, 'ps', return_value={'rows':[]}) as wu, patch.object(server, 'scan_microsoft_catalog') as ms, patch.object(server, 'auto_verify'):
            server.scan(True, turbo=True, ms=True)
        html.assert_not_called()
        wu.assert_called_once_with('scan')
        ms.assert_called_once()
        self.assertEqual(server.STATE['scanDone'], 2)
        self.assertEqual(server.STATE['scanErrors'], 0)
        self.assertEqual(server.STATE['rows'][0]['directZip'], ZIP)
        self.assertFalse(server.STATE['rows'][0]['allowed'])
