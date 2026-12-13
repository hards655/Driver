import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import aria_download
import catalog
import cabpackage
import device_ids


class IdentityTests(unittest.TestCase):
    def test_ids_survive_incomplete_inventory(self):
        wmi = [dict(Instance='PCI\\A', Ids=[], CompatibleIds=['OLD'], Version='1.2')]
        native = [dict(Instance='pci\\a', Ids=['A1', 'A2'], CompatibleIds=[]),
                  dict(Instance='USB\\B', Ids=[], CompatibleIds=['B'])]
        result = device_ids.merge_ids(wmi, native)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]['Version'], '1.2')
        self.assertEqual(result[0]['Ids'], ['A1', 'A2'])
        self.assertEqual(result[0]['CompatibleIds'], ['OLD'])
        self.assertEqual(result[1]['Ids'], [])

    @unittest.skipUnless(os.name == 'nt', 'requires Windows SetupAPI')
    def test_present_devices(self):
        devices = device_ids.read_devices()
        self.assertTrue(all(d['Instance'] for d in devices))
        self.assertTrue(any(d['Ids'] for d in devices))


class AriaTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('DRIVERFINDER_TEST_ARIA2'), 'requires an aria2 test binary')
    def test_real_client_downloads_zip(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('device.inf', 'fixture')
        payload = data.getvalue()

        def response(*args):
            body = io.BytesIO(payload)
            body.status = 200
            body.headers = {'Content-Length': str(len(payload))}
            return body

        binary = Path(os.environ['DRIVERFINDER_TEST_ARIA2']).resolve()
        with tempfile.TemporaryDirectory() as folder, patch.object(aria_download, 'CLIENT', binary), patch.object(catalog, 'request', side_effect=response) as upstream:
            dest = Path(folder) / 'device.zip'
            catalog.download_zip('https://dl.driverpack.io/driverpacks/repack/test.zip', dest)
            self.assertEqual(dest.read_bytes(), payload)
            self.assertTrue(upstream.called)

            cab_data = b'MSCF' + bytes(64)
            def cab_reply(*args, **kwargs):
                body = io.BytesIO(cab_data)
                body.status = 200
                body.headers = {'Content-Length': str(len(cab_data))}
                return body
            with patch.object(cabpackage, 'build_opener') as cab:
                cab.return_value.open.side_effect = cab_reply
                target = Path(folder) / 'device.cab'
                cabpackage.download('https://download.windowsupdate.com/device.cab', target, lambda *_: None)
                self.assertEqual(target.read_bytes(), cab_data)
