"""Safely unpack the exact nine-part release archive and use the pinned assembler."""
import shutil
import stat
import sys
import tempfile
import zipfile
import json
from pathlib import Path
from assemble import assemble, NAME, EXPECTED_SIZE, EXPECTED_SHA256

MANIFEST = Path(__file__).resolve().parent / 'parts' / 'manifest.json'

def assemble_archive(archive_path, output):
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    parts = manifest['parts']
    expected = {p['name']: p['size'] for p in parts}
    names = [f'{NAME}.part{i:02d}' for i in range(1, 10)]
    if (manifest['name'], manifest['size'], manifest['sha256']) != (NAME, EXPECTED_SIZE, EXPECTED_SHA256):
        raise ValueError('Manifest does not match the pinned database')
    if list(expected) != names or len(parts) != 9 or sum(expected.values()) != EXPECTED_SIZE:
        raise ValueError('Invalid manifest parts')
    with tempfile.TemporaryDirectory(prefix='driverpack-parts-') as temp, zipfile.ZipFile(archive_path) as archive:
        source = Path(temp)
        entries = archive.infolist()
        if len(entries) != 9 or sorted(i.filename for i in entries) != sorted(expected):
            raise ValueError('ZIP must contain exactly nine named parts at its root')
        for entry in entries:
            mode = (entry.external_attr >> 16) & 0xffff
            if entry.is_dir() or stat.S_ISLNK(mode) or entry.flag_bits & 1 or entry.file_size != expected[entry.filename]:
                raise ValueError('Invalid ZIP entry: ' + entry.filename)
            count = 0
            with archive.open(entry) as src, (source / entry.filename).open('xb') as dest:
                for block in iter(lambda: src.read(1024 * 1024), b''):
                    count += len(block)
                    if count > expected[entry.filename]:
                        raise ValueError('Part exceeds pinned size')
                    dest.write(block)
            if count != expected[entry.filename]:
                raise ValueError('Incomplete part')
        shutil.copyfile(MANIFEST, source / 'manifest.json')
        return assemble(source, output)

if __name__ == '__main__':
    raise SystemExit(assemble_archive(Path(sys.argv[1]), Path(sys.argv[2])))
