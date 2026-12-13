"""Reassemble the exact release ZIP from verified, ordered binary parts."""
import hashlib
import json
import sys
from pathlib import Path

EXPECTED_SIZE = 204378103
EXPECTED_SHA256 = '775e86ddcd6fdc9565f7c2e228925b1acbc352fcadbe02bd5bf530078a2d6ada'
NAME = 'DriverFinder_3.0_index.zip'


def assemble(source, output):
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    parts = manifest['parts']
    if (manifest['name'], manifest['size'], manifest['sha256']) != (NAME, EXPECTED_SIZE, EXPECTED_SHA256):
        raise ValueError('Manifest does not match the pinned database')
    expected_names = [f'{NAME}.part{i:02d}' for i in range(1, 10)]
    if [p['name'] for p in parts] != expected_names or sum(p['size'] for p in parts) != EXPECTED_SIZE:
        raise ValueError('Invalid part order, count or sizes')
    missing = [name for name in expected_names if not (source / name).is_file()]
    if missing:
        print('Missing parts: ' + ', '.join(missing))
        return 3
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + '.tmp')
    digest = hashlib.sha256()
    try:
        with tmp.open('wb') as dest:
            for p in parts:
                path = source / p['name']
                if path.stat().st_size != p['size']:
                    raise ValueError(f'Invalid part size: {path.name}')
                part_digest = hashlib.sha256()
                with path.open('rb') as src:
                    for block in iter(lambda: src.read(1024 * 1024), b''):
                        part_digest.update(block)
                        digest.update(block)
                        dest.write(block)
                if part_digest.hexdigest() != p['sha256']:
                    raise ValueError(f'Invalid part SHA256: {path.name}')
                print('Verified: ' + path.name)
        if tmp.stat().st_size != EXPECTED_SIZE or digest.hexdigest() != EXPECTED_SHA256:
            raise ValueError('Reassembled ZIP does not match pinned database')
        tmp.replace(output)
        print(f'Assembled {output.name}: {EXPECTED_SIZE} bytes; SHA256 {EXPECTED_SHA256}')
        return 0
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    raise SystemExit(assemble(Path(sys.argv[1]), Path(sys.argv[2])))
