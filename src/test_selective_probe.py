import tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import engine,driver_status,mscatalog,catalog

class ProbeTests(unittest.TestCase):
    def test_metadata_only_and_full_install_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);z=base/'sample.zip'
            with zipfile.ZipFile(z,'w',compression=zipfile.ZIP_DEFLATED) as f:
                f.writestr('gpu/test.inf','[Version]')
                f.writestr('gpu/test.cat',b'cat')
                f.writestr('gpu/payload.sys',b'0'*1024*1024)
            engine.safe_extract(z,base/'meta',suffixes={'.inf','.cat'},max_selected=64)
            self.assertTrue((base/'meta/gpu/test.cat').is_file())
            self.assertFalse((base/'meta/gpu/payload.sys').exists())
            engine.safe_extract(z,base/'full')
            self.assertTrue((base/'full/gpu/payload.sys').is_file())
            def download(url,dest,progress):dest.write_bytes(z.read_bytes())
            with patch.object(catalog,'download_zip',side_effect=download),patch.object(driver_status,'MAX_EXPANDED',64):
                probe=driver_status.Probe(base,lambda:False,lambda n:None)
                files,note=probe.files('example')
            self.assertEqual(note,'')
            self.assertEqual(len(files),1)
            self.assertFalse((files[0].parent/'payload.sys').exists())
    def test_reject_traversal_even_if_not_selected(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);z=base/'bad.zip'
            with zipfile.ZipFile(z,'w') as f:f.writestr('../unsafe.sys',b'x')
            with self.assertRaises(ValueError):
                engine.safe_extract(z,base/'meta',suffixes={'.inf','.cat'})
    def test_audio_and_numeric_sort(self):
        base=r'HDAUDIO\FUNC_01&VEN_10EC&DEV_0892'
        full=base+r'&SUBSYS_1849C892&REV_1003'
        self.assertEqual(mscatalog.device_ids({'Ids':[full]})[0],base)
        rows=mscatalog.sort_results([{'title':'Realtek - MEDIA - 6.0.99.1','date':'12/1/2025','version':'n/a'},{'title':'Realtek - MEDIA - 6.0.100.1','date':'1/1/2024','version':'n/a'}])
        self.assertEqual(rows[0]['driverVersion'],'6.0.100.1')
