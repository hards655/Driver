import unittest
from unittest.mock import patch, MagicMock
import json
import drp_api

ID=r'PCI\VEN_8086&DEV_0412'
TARGET='windows-10-x64'
DEV={'Ids':[ID],'Instance':ID+r'\private-serial','ClassGuid':'{test}','Code':28}
LINK='/Video_Intel/Intel/10x64/test-drp.zip'

class DeloreanTests(unittest.TestCase):
    def setUp(self):
        self.q=drp_api.make_query([DEV],TARGET,19045)
        self.driver={'rank':3,'deviceId':ID,'systems':['10.0x64'],
                     'version':'20.19.15.5171','inf':'igdlh64.inf',
                     'manufacturer':'Intel','link':LINK}
    def response(self, **changes):
        d=dict(self.driver,**changes)
        return [{'deviceId':self.q['devices'][0]['deviceId'],'drivers':[d]}]
    def test_payload(self):
        self.assertEqual(self.q['windows'],{'ver':'10.0','arch':'64','build':19045})
        self.assertEqual(self.q['devices'][0]['hardwareId'],[ID])
        self.assertNotIn('private-serial',json.dumps(self.q))
        self.assertEqual(self.q['markers'],['hooks','dependencies'])
    def test_transport(self):
        opener=MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value=json.dumps({'data':self.response()}).encode()
        with patch.object(drp_api,'build_opener',return_value=opener):
            self.assertEqual(drp_api.select(self.q),self.response())
        req=opener.open.call_args.args[0]
        self.assertEqual(req.full_url,drp_api.ENDPOINT)
        self.assertEqual(req.get_method(),'POST')
        self.assertEqual(json.loads(req.data),self.q)
    def test_valid_metadata(self):
        result=drp_api.candidates(self.q,self.response(),[DEV],TARGET)
        rows,meta=result[DEV['Instance']]
        self.assertEqual(rows[0][2],drp_api.CDN+LINK)
        self.assertEqual(meta['version'],self.driver['version'])
        self.assertIn('not yet verified',meta['origin'])
    def test_reject_mismatch_and_hooks(self):
        for changes in ({'rank':0},{'systems':['10.0x86']},{'deviceId':'OTHER'},
                        {'link':'https://evil.example/driver.zip'},{'installationHooks':['bad']},
                        {'dependencies':['other']},{'inf':'../bad.inf'},{'link':'/../bad.zip'}):
            with self.subTest(changes=changes):
                self.assertEqual(drp_api.candidates(self.q,self.response(**changes),[DEV],TARGET),{})
    def test_reject_unexpected_row(self):
        r=self.response()
        r[0]['deviceId']='other'
        self.assertEqual(drp_api.candidates(self.q,r,[DEV],TARGET),{})
        with self.assertRaises(ValueError):
            drp_api.candidates(self.q,[],[DEV],TARGET)
    def test_paths(self):
        for link in ('//evil.example/a.zip','/%2e%2e/a.zip','/a.exe','/a.zip?x=1','/a%5cb.zip'):
            self.assertIsNone(drp_api.package_url(link))

    def test_batch_64_64_2(self):
        from types import SimpleNamespace
        rows=[dict(DEV,Instance=str(i)) for i in range(130)]
        sizes=[]
        def select(query):
            sizes.append(len(query['devices']))
            return [{'deviceId':d['deviceId'],'drivers':[]} for d in query['devices']]
        with patch.object(drp_api.sys,'platform','win32'),patch.object(drp_api.sys,'getwindowsversion',return_value=SimpleNamespace(build=19045),create=True),patch.object(drp_api,'select',side_effect=select):
            self.assertEqual(drp_api.lookup(rows,TARGET),{})
        self.assertEqual(sizes,[64,64,2])
