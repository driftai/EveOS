"""Run owned loopback fixture with a fresh browser; no live server or data."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
H=Path(__file__).resolve().parent

def check_browser_rows(report, names, error):
    observations = report.get('rows', [])
    if (report.get('status') != 'QUALIFIED' or [row.get('name') for row in observations] != names
            or any(row.get('pass') is not True for row in observations)):
        raise RuntimeError(error)


def check_native_request_containment(report):
    witness = report.get('requestContainment')
    if not isinstance(witness, dict):
        raise RuntimeError('Native request containment evidence missing')
    phases = witness.get('phases')
    coverage = report.get('statementExecution', {}).get('phases', [])
    labels = ['main', 'cold-restart', 'cold-knowledge-resume', 'cold-audio-interrupt',
              'cold-audio-resume', 'cold-archive-cold']
    minimum = 1 + len(report['initialization']['scriptOrder'])
    if (type(witness.get('schema')) is not int or witness['schema'] != 1
            or witness.get('scope') != 'intercepted-browser-http'
            or not isinstance(phases, list) or not all(isinstance(p, dict) for p in phases)
            or [p.get('label') for p in phases] != labels or [p.get('label') for p in coverage] != labels
            or any(type(p.get('continued')) is not int or p['continued'] < minimum
                   or type(p.get('blocked')) is not int or p['blocked'] != 0 for p in phases)):
        raise RuntimeError('Native request containment evidence incomplete or outside fixture origin')


def selection_fingerprint(root):
    files=[]
    if not root.is_dir():raise RuntimeError('Selection witness missing')
    for p in root.rglob('*'):
        if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Unexpected selection link')
        if p.is_file():files.append([p.relative_to(root).as_posix(),hashlib.sha256(p.read_bytes()).hexdigest()])
    files.sort();return str(len(files))+':'+hashlib.sha256(json.dumps(files,separators=(',',':')).encode()).hexdigest()


def run_lane(repo,clone,t,out,lane,*,statement_execution=False):
    from eveos_storage_fixture_inputs import unique_fields
    expected = json.loads((H/'browser-contracts.json').read_bytes(),object_pairs_hook=unique_fields)[lane]
    case=t/('http-case-'+lane);case.mkdir();ready=t/('server-ready-'+lane+'.json')
    env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL','PLAYWRIGHT_BROWSERS_PATH'}}
    env.update(PYTHONDONTWRITEBYTECODE='1')
    with (out/(lane+'-server.log')).open('wb') as log:
        child=subprocess.Popen([sys.executable,'-I','-B',str(H/'server.py'),str(clone),str(case),str(ready),lane],cwd=case,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+30
            while True:
                if child.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Isolated HTTP startup failed')
                try:
                    port=json.loads(ready.read_bytes())['port']
                    break
                except FileNotFoundError:
                    pass
                except PermissionError:
                    if os.name!='nt': raise
                time.sleep(.1)
            assert type(port) is int and 0<port<65536
            print(f'FIXTURE_SERVER {lane} | PID {child.pid} | 127.0.0.1:{port}',flush=True)
            options=[]
            if statement_execution:
                from eveos_storage_fixture_inputs import browser_scripts, read_inventory
                bindings=browser_scripts(read_inventory(clone),lane)
                spec=case/'statement-sources.json'
                spec.write_text(json.dumps({route:dict(path=path,sha256=hashlib.sha256((clone/path).read_bytes()).hexdigest())
                                            for route,path in bindings.items()}),encoding='utf-8')
                options.append(str(spec))
            with (out/(lane+'-browser.log')).open('wb') as b:
                result=subprocess.run(['node',str(H/'browser.cjs'),str(repo),f'http://127.0.0.1:{port}/',str(out/(lane+'-browser.json')),lane,*options],cwd=case,env=env,stdout=b,stderr=subprocess.STDOUT,timeout=200)
            if result.returncode:raise RuntimeError('Browser qualification exited '+str(result.returncode))
            data=json.loads((out/(lane+'-browser.json')).read_bytes())
            from eveos_storage_fixture_inputs import check_browser_initialization, read_inventory
            check_browser_initialization(read_inventory(clone),lane,data['initialization'])
            main_expected=expected[:-22] if lane=='selection-native' else expected
            if data.get('status')!='QUALIFIED' or [x.get('name') for x in data.get('rows',[])]!=main_expected or any(x.get('pass') is not True for x in data['rows']) or data.get('pageErrors')!=[]:raise RuntimeError('Browser evidence incomplete: '+lane)
            if lane=='store':
                for key in ('reload','secondTab'):
                    ev=data.get(key,{})
                    if ev.get('status')!='QUALIFIED' or [v.get('name') for v in ev.get('rows',[])]!=['reload-no-fixture-pending-reseed', 'reload-exact-pending-wire-recovered', 'reload-conflict-reacquired', 'reload-no-write', 'reload-winner-preserved', 'reload-journal-still-exact'] or any(v.get('pass') is not True for v in ev['rows']):raise RuntimeError('Journal reload/tab evidence incomplete: '+key)
            if lane=='core-persist':
                expected_reload=['core-reload-empty-globals', 'core-reload-idb-ready', 'core-reload-eveV22Data', 'core-reload-eveV22BookmarkFolders', 'core-reload-eveV22QuickPins', 'core-reload-eveV22ConstellationDetached', 'core-reload-eveV22Config', 'core-reload-no-fallback']+['boot-core-loader-ready', 'boot-core-ack', 'boot-links', 'boot-folders', 'boot-pins', 'boot-detached', 'boot-config-owned-values', 'boot-no-welcome', 'boot-core-raw-unchanged', 'boot-library-empty-before-hydrate', 'boot-library-hydrated', 'boot-connections-hydrated', 'boot-library-raw-unchanged', 'boot-connections-raw-unchanged', 'boot-knowledge-survives', 'boot-no-fallback','boot-owner-witness']
                for key in ('reload','secondTab'):
                    ev=data.get(key,{})
                    if ev.get('status')!='QUALIFIED' or [v.get('name') for v in ev.get('rows',[])]!=expected_reload or any(v.get('pass') is not True for v in ev['rows']):raise RuntimeError('Core durable readback evidence incomplete: '+key)
            if lane in ('selection','selection-store'):
                expected_reload=['selection-reload-durable-intent','selection-reload-authoritative-outcome','selection-reload-no-automatic-replay']
                if lane=='selection-store':
                    expected_reload=['integrated-fresh-empty-globals', 'real-selection-fresh-context-original-wire', 'real-selection-fresh-context-authority', 'integrated-fresh-raw-before', 'pending-selection-blocks-core-hydration', 'pending-selection-preserves-owners', 'mirror-fresh-raw-witness', 'mirror-fresh-stale-refused', 'legacy-fresh-raw-witness', 'pending-selection-blocks-mirror-hydration', 'combined-fresh-target-proven', 'combined-fresh-source-refused', 'real-selection-fresh-context-no-replay', 'real-selection-fresh-context-journal-preserved', 'pending-selection-preserves-exact-core']
                    expected_hydration=['clean-target-independent-empty-profile', 'clean-target-raw-and-terminal-state', 'integrated-fresh-core-hydration', 'integrated-fresh-config-hydration', 'integrated-fresh-library-hydration', 'integrated-fresh-connections-hydration', 'integrated-fresh-knowledge-hydration', 'replacement-fresh-config-absent', 'replacement-fresh-library-absent', 'replacement-fresh-knowledge-absent', 'integrated-fresh-raw-after', 'mirror-fresh-native-restore', 'combined-fresh-empty-restored', 'combined-fresh-no-source-topology']
                for key in ('reload','secondTab'):
                    check_browser_rows(data.get(key,{}),expected_reload,'Selection journal reload/tab evidence incomplete: '+key)
                    if lane=='selection-store':
                        check_browser_rows(data.get('hydration',{}).get(key,{}),expected_hydration,'Separate target hydration evidence incomplete: '+key)
                witness={'name':'selection-root-witness','sourceFingerprint':selection_fingerprint(case/'data/modular-state'),'targetFingerprint':selection_fingerprint(case/'snapshot-good')}
                expected_findings=[witness] if lane=='selection' else [{'name':'real-store-application-observation','applied':True,'equivalent':True,'conflict':'selection-application-pending','sourceOnlyPresent':False},witness]
                if data['findings']!=expected_findings or (case/'snapshot-dirty').exists():raise RuntimeError('Selection root byte witness mismatch')
                (out/'selection-byte-witness.json').write_text(json.dumps(witness,indent=2)+'\n',encoding='utf-8')
            if lane=='selection-native':
                check_browser_rows(data.get('reload',{}),expected[-22:],'Cold process-restart evidence incomplete')
                if statement_execution:
                    check_native_request_containment(data)
                source=selection_fingerprint(case/'data/modular-state')
                target=selection_fingerprint(case/'snapshot-good')
                entries=data['findings']
                if len(entries)!=1 or entries[0].get('name')!='native-warm-held' or entries[0].get('sourceFingerprint')!=source or entries[0].get('targetFingerprint')!=target:
                    raise RuntimeError('Native selection root byte witness mismatch')
                (out/'native-selection-byte-witness.json').write_text(json.dumps(dict(source=source,target=target),indent=2)+'\n',encoding='utf-8')
            if lane in ('backup','settings'):
                root=case/'snapshot-good';files=[]
                if not root.is_dir() or (case/'snapshot-dirty').exists() or (case/'snapshot-stale').exists():raise RuntimeError('Snapshot destination witness mismatch')
                for path in sorted(root.rglob('*')):
                    if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Unexpected snapshot link')
                    if path.is_file():files.append([path.relative_to(root).as_posix(),hashlib.sha256(path.read_bytes()).hexdigest()])
                files.sort();digest=hashlib.sha256(json.dumps(files,separators=(',',':')).encode()).hexdigest()
                fingerprint=str(len(files))+':'+digest
                if data['findings']!=[{'name':'exact-backup-fingerprint','fingerprint':fingerprint}]:raise RuntimeError('Snapshot bytes mismatch')
                (out/(lane+'-byte-witness.json')).write_text(json.dumps({'fingerprint':fingerprint,'files':len(files),'unintendedDestinations':0},indent=2)+'\n',encoding='utf-8')
            if lane=='restore':
                def fingerprint(root):
                    if not root.is_dir():raise RuntimeError('Missing restore witness directory')
                    files=[]
                    for path in sorted(root.rglob('*')):
                        if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Unexpected snapshot link')
                        if path.is_file():files.append([path.relative_to(root).as_posix(),hashlib.sha256(path.read_bytes()).hexdigest()])
                    files.sort()
                    return str(len(files))+':'+hashlib.sha256(json.dumps(files,separators=(',',':')).encode()).hexdigest()
                findings=data['findings']
                witnesses={'source':fingerprint(case/'snapshot-good'),'rollback':fingerprint(case/'snapshot-rollback'),'rejected':fingerprint(case/'snapshot-bad-fingerprint'),'lost':fingerprint(case/'snapshot-lost')}
                if findings!=[{'name':'restore-byte-witness','sourceFingerprint':witnesses['source'],'rollbackFingerprint':witnesses['rollback']},{'name':'rejected-restore-rollback-fingerprint','fingerprint':witnesses['rejected']},{'name':'lost-restore-rollback-fingerprint','fingerprint':witnesses['lost']}] or (case/'snapshot-dirty').exists():raise RuntimeError('Restore independent snapshot witness mismatch')
                def owned_bytes(root):
                    result={}
                    for path in root.rglob('*'):
                        if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Unexpected restored link')
                        if path.is_file() and path.relative_to(root).as_posix()!='.eve-generation.json':
                            result[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
                    return result
                source_files=owned_bytes(case/'snapshot-good');active_files=owned_bytes(case/'data/modular-state')
                if not source_files or source_files!=active_files:raise RuntimeError('Restored active file bytes differ from snapshot')
                witnesses['activeMatchesSourceExceptGeneration']=True
                witnesses['matchedOwnedFiles']=len(source_files)
                (out/'restore-byte-witness.json').write_text(json.dumps(witnesses,indent=2)+'\n',encoding='utf-8')
            return data
        finally:
            child.terminate()
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=10)

