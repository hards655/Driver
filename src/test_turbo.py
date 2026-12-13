import threading,time,unittest
from unittest.mock import patch
from urllib.error import HTTPError
import catalog,server,turbo

class Response:
    class Headers:
        def get_content_charset(self):return 'utf-8'
    headers=Headers()
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return b'page'

class TurboTests(unittest.TestCase):
    def test_overlapping_and_dedup(self):
        gate=threading.Barrier(3,timeout=3)
        calls=[]
        def request(url):
            calls.append(url);gate.wait();return Response()
        with patch.object(catalog,'request',side_effect=request):
            with turbo.Prefetch(lambda:False,interval=0) as p:
                p.prime(['a','a','b','c'])
                self.assertEqual([p.read(x) for x in ('a','b','c')],['page']*3)
        self.assertCountEqual(calls,['a','b','c'])
    def test_rate_limit_stops_new_network(self):
        with patch.object(catalog,'request',side_effect=HTTPError('a',429,'limited',{},None)) as request:
            with turbo.Prefetch(lambda:False,interval=0) as p:
                with self.assertRaises(HTTPError):p.read('a')
                p.prime(['b','c'])
                with self.assertRaises(HTTPError):p.read('b')
                self.assertEqual(request.call_count,1)
    def test_forbidden_stops_direct_prefetch(self):
        with patch.object(catalog,'request',side_effect=HTTPError('a',403,'blocked',{},None)) as request:
            with turbo.Prefetch(lambda:False,interval=0) as p:
                with self.assertRaises(HTTPError):p.read('a')
                p.prime(['b'])
                with self.assertRaises(HTTPError):p.read('b')
                self.assertEqual(request.call_count,1)
    def test_batch_only_installs_verified(self):
        server.STOP.clear()
        server.change(rows=[{'key':'yes','allowed':True,'status':'ready'},{'key':'no','allowed':False,'status':'review'}])
        with patch.object(server,'verify_batch'),patch.object(server,'install') as install:
            server.update_all_verified(['yes','no'],False)
            install.assert_called_once_with(['yes'],False)
