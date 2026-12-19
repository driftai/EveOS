from pathlib import Path
import hashlib,json,os,subprocess as sp,sys,time
root=Path(__file__).resolve().parents[2]
out=Path(sys.argv[1]).resolve()
assert root not in out.parents and out not in root.parents and out!=root
out.mkdir(exist_ok=False)
case=out/'case';case.mkdir()
def git(*args):return sp.check_output(['git',*args],cwd=root).decode().strip()
head,tree=git('rev-parse','HEAD'),git('rev-parse','HEAD^{tree}')
assert not git('status','--porcelain')
ready=out/'ready.json'
keys={'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA',
      'HOME','SYSTEMDRIVE','LANG','LC_ALL','PLAYWRIGHT_BROWSERS_PATH','NODE_PATH'}
env={k:v for k,v in os.environ.items() if k.upper() in keys}
with (out/'server.log').open('wb') as log:
    fixture=root/'tools/fixtures/storage/server.py'
    child=sp.Popen([sys.executable,'-I','-B',str(fixture),str(root),str(case),str(ready),'selection-native'],
                   cwd=case,env=env,stdout=log,stderr=sp.STDOUT)
    try:
        deadline=time.monotonic()+25
        while not ready.exists():
            if child.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Fixture unavailable')
            time.sleep(.1)
        port=json.loads(ready.read_bytes())['port']
        assert type(port) is int and 0<port<65536 and port!=8765
        print(f'Owned disposable fixture port {port}',flush=True)
        probe=root/'tools/fixtures/storage/detached-card-intent-browser.cjs'
        result=sp.run(['node',str(probe),str(root),f'http://127.0.0.1:{port}/',str(out/'profile')],
                      cwd=case,env=env,capture_output=True,timeout=100)
        stdout=out/'browser-report.json';stdout.write_bytes(result.stdout)
        (out/'browser-errors.log').write_bytes(result.stderr)
        unchanged=git('rev-parse','HEAD')==head and git('rev-parse','HEAD^{tree}')==tree and not git('status','--porcelain')
        evidence={'commit':head,'tree':tree,'sourceUnchanged':unchanged,'browserReportSha256':hashlib.sha256(result.stdout).hexdigest(),
                  'browserExit':result.returncode,'fixturePort':port,'scope':'focused-held-card-intent-only'}
        (out/'receipt.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8')
        print(result.stdout.decode('utf-8',errors='replace'));print(result.stderr.decode('utf-8',errors='replace'))
        sys.exit(0 if result.returncode==0 and unchanged else 1)
    finally:
        child.terminate()
        try:child.wait(timeout=10)
        except sp.TimeoutExpired:child.kill();child.wait()
