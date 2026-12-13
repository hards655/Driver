import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import dp_select


class SelectionTests(unittest.TestCase):
    def test_binding_and_partial_failure(self):
        devices = [dict(Instance=f'private-{n}', Ids=[f'PCI\\VEN_8086&DEV_{n:04X}']) for n in range(65)]
        def reply(req, timeout):
            data = json.loads(req.data)
            self.assertNotIn('private-', req.data.decode())
            if len(data['devices']) == 1:
                raise HTTPError(req.full_url, 403, 'Forbidden', {}, None)
            rows = [dict(d, drivers=[dict(rank=1, link='/net/x64/test.zip'),dict(rank=1, link='//other/file.zip')]) for d in data['devices']]
            return io.BytesIO(json.dumps(dict(data=rows)).encode())
        with patch.object(dp_select, 'build_opener') as client:
            client.return_value.open.side_effect = reply
            results,error = dp_select.select(devices,22631,lambda:False)
        self.assertEqual(error, 'HTTP 403')
        self.assertEqual(len(results),64)
        self.assertEqual(results['private-0'][1],[dp_select.BASE+'/net/x64/test.zip'])
    def test_unrelated_reply_is_rejected(self):
        with patch.object(dp_select,'build_opener') as client:
            client.return_value.open.return_value=io.BytesIO(b'{"data":[{"deviceId":"unrelated"}]}')
            results,error=dp_select.select([dict(Instance='a',Ids=[r'USB\VID_1234&PID_5678'])],22631,lambda:False)
        self.assertFalse(results)
        self.assertTrue(error)
