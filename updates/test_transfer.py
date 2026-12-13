import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import zipfile

import cabpackage
import catalog
from transfer import ShortDownload


class Reply(io.BytesIO):
    def __init__(self, data, size):
        super().__init__(data)
        self.headers = {'Content-Length': str(size)}


class DownloadTests(unittest.TestCase):
    def test_restart_and_verify_each_format(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('device.inf', 'driver')
        for kind, data in [('zip', archive.getvalue()), ('cab', b'MSCFfixture')]:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as td:
                dest = Path(td) / ('driver.' + kind)
                if kind == 'zip':
                    download = catalog.download_zip
                    url = 'https://dl.driverpack.io/driverpacks/repack/X.zip'
                    opener = patch('catalog.request')
                else:
                    download = cabpackage.download
                    url = 'https://download.windowsupdate.com/package.cab'
                    opener = patch('cabpackage.build_opener')
                with opener as mock, patch('transfer.time.sleep'):
                    request = mock if kind == 'zip' else mock.return_value.open
                    request.side_effect = [Reply(data[:5], len(data)), Reply(data, len(data))]
                    download(url, dest, lambda *_: None)
                    self.assertEqual(dest.read_bytes(), data)
                    self.assertEqual(request.call_count, 2)
                    dest.unlink()
                    request.side_effect = [Reply(data[:2], len(data)) for _ in range(3)]
                    with self.assertRaises(ShortDownload):
                        download(url, dest, lambda *_: None)
                    self.assertEqual(list(Path(td).iterdir()), [])

    def test_access_denied_is_final(self):
        with tempfile.TemporaryDirectory() as td, patch('catalog.request') as request:
            request.side_effect = HTTPError('url', 403, 'Denied', {}, None)
            with self.assertRaises(HTTPError):
                catalog.download_zip('url', Path(td) / 'driver.zip')
            self.assertEqual(request.call_count, 1)
