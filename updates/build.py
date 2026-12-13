"""Build one distributable Windows x64 EXE. Run only on Windows x64."""
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parent
NAME='Driver finder by Filonenko.exe'

def run(*args, cwd=ROOT, env=None):
    subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=True)

def main():
    if os.name!='nt' or struct.calcsize('P')!=8 or os.environ.get('PROCESSOR_ARCHITECTURE','').upper()!='AMD64':
        raise SystemExit('Use Windows x64 with x64 Python 3.12.')
    go=shutil.which('go')
    if not go: raise SystemExit('Go is needed on the BUILD machine only: https://go.dev/dl/')
    run(sys.executable,'-m','unittest','discover','-v')
    run(go,'test','extract.go','extract_test.go',cwd=ROOT/'native')
    with tempfile.TemporaryDirectory(prefix='df-build-', ignore_cleanup_errors=True) as tmp:
        tmp=Path(tmp)
        release = 'aria2-1.37.0-win-64bit-build1'
        url = f'https://github.com/aria2/aria2/releases/download/release-1.37.0/{release}.zip'
        archive = tmp / 'aria2.zip'
        with urlopen(url, timeout=60) as response, archive.open('wb') as output:
            shutil.copyfileobj(response, output)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != '67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288':
            raise RuntimeError('aria2 archive checksum mismatch')
        with zipfile.ZipFile(archive) as bundle:
            for name in ('aria2c.exe', 'COPYING', 'LICENSE.OpenSSL', 'AUTHORS', 'README.mingw'):
                (tmp / name).write_bytes(bundle.read(release + '/' + name))
        run(sys.executable, '-m', 'unittest', 'test_native_transfer.AriaTests',
            env=dict(os.environ, DRIVERFINDER_TEST_ARIA2=str(tmp / 'aria2c.exe')))
        aria_files = ['--add-binary', str(tmp / 'aria2c.exe') + ':.']
        for name in ('COPYING', 'LICENSE.OpenSSL', 'AUTHORS', 'README.mingw'):
            aria_files.extend(['--add-data', str(tmp / name) + ':aria2-licenses'])
        run(sys.executable,'-m','PyInstaller',*aria_files,'--noconfirm','--clean','--onedir','--windowed','--noupx','--name','DriverFinderInternal','--icon',ROOT/'DriverFinder.ico','--distpath',tmp/'dist','--workpath',tmp/'work','--specpath',tmp,
            '--collect-all','webview','--collect-all','pythonnet','--collect-all','clr_loader','--hidden-import','clr',
            '--add-data',str(ROOT/'DriverFinderByFilonenko.html')+':.', '--add-data',str(ROOT/'windows.ps1')+':.', '--add-data',str(ROOT/'DriverFinder.ico')+':.',ROOT/'desktop.py')
        folder=tmp/'dist'/'DriverFinderInternal'
        ui=folder/'_internal'/'DriverFinderByFilonenko.html'
        assert ui.read_bytes()==(ROOT/'DriverFinderByFilonenko.html').read_bytes(), 'UI changed in build'
        native=tmp/'native';shutil.copytree(ROOT/'native',native)
        with zipfile.ZipFile(native/'payload.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            for p in sorted(folder.rglob('*')):
                if p.is_file():z.write(p,p.relative_to(folder).as_posix())
        out=ROOT/'dist';out.mkdir(exist_ok=True)
        env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0',GO111MODULE='off')
        # Embed actual Explorer/taskbar icon and publisher/version metadata.
        run(go,'run','github.com/josephspurrier/goversioninfo/cmd/goversioninfo@v1.7.0','-64','-icon='+str(ROOT/'DriverFinder.ico'),'-o=resource.syso','versioninfo.json',cwd=native,env=dict(os.environ,GO111MODULE='on'))
        # Build to a temporary name, then only publish if smoke test passes.
        exe=tmp/NAME
        run(go,'build','-trimpath','-ldflags=-s -w -H=windowsgui','-o',exe,'.',cwd=native,env=env)
        subprocess.run([str(exe),'--self-test'],check=True,timeout=180)
        subprocess.run([str(exe),'--startup-test'],check=True,timeout=180)
        gui_log=ROOT/'gui-smoke.log'
        try:
            subprocess.run([str(exe),'--gui-test'],check=True,timeout=180,
                           env=dict(os.environ,DF_GUI_TEST_LOG=str(gui_log)))
        finally:
            if gui_log.exists():
                print(gui_log.read_text(encoding='utf-8',errors='replace'))
        print('Packaged GUI recovery test passed (native outcome in GUI TEST log).')
        # Optional real Authenticode signing: certificate/private key must already be available
        # in the Windows certificate store. No fabricated certificate or key is distributed.
        thumb=os.environ.get('DF_SIGN_THUMBPRINT','').strip()
        if thumb:
            if len(thumb)!=40 or any(c not in '0123456789abcdefABCDEF' for c in thumb):
                raise RuntimeError('DF_SIGN_THUMBPRINT must be a certificate SHA-1 thumbprint.')
            signtool=os.environ.get('DF_SIGNTOOL') or shutil.which('signtool')
            if not signtool: raise RuntimeError('Install Windows SDK SignTool or set DF_SIGNTOOL.')
            run(signtool,'sign','/sha1',thumb,'/fd','SHA256','/tr','http://timestamp.digicert.com','/td','SHA256',exe)
            run(signtool,'verify','/pa','/v',exe)
        final=out/NAME;shutil.copy2(exe,final)
        digest=hashlib.sha256(final.read_bytes()).hexdigest()
        print('OUTPUT:',final,'\nSHA-256:',digest)

if __name__=='__main__':main()
