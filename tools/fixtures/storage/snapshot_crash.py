"""Qualification-only abrupt-process snapshot matrix; no live data or network."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types

PHASES=('intent','staged','prepared','old-moved','new-promoted','verified','complete')
PROMOTED={'new-promoted','verified','complete'}
EXIT=87


sys.path.insert(0,str(Path(__file__).resolve().parent))
from storage_support import install,facade,fixture,need,dump

def fingerprint(tx,path):return tx.snapshot(path)


def child(source,case,operation,phase,action,synthetic):
    need(Path.cwd().resolve()==case and source not in case.parents and case not in source.parents,'Disposable child required')
    install(source)
    from server_modules.eve_state_store_transaction import Transaction, root_lock, StaleGeneration
    from server_modules.eve_state_store_snapshot import backup_snapshot,restore_snapshot
    from server_modules.eve_state_store_transaction_service import REVISION_MARKER,format_generation
    root=case/'data'/'modular-state';backup=case/'backup';journal=case/'witness.json'
    f=facade(case,synthetic);need(f.ready().root==root,'Facade root mismatch')
    active=Transaction(root);external=Transaction(backup)
    token=lambda:f.load()[1]['generation']
    settings=lambda: f.settings.read_bytes().hex() if f.settings.exists() else None
    if action=='crash':
        need(f.save(fixture('initial'),expected=token())['ok'],'Initial save failed')
        (root/'opaque.bin').write_bytes(b'unknown\x00bytes')
        (root/'unknown.json').write_text('{"futureField":true}',encoding='utf8')
        initial=active.snapshot(root)
        if operation=='restore':
            fp=backup_snapshot(f,str(backup),expected=token())['sourceFingerprint'];need(fp==format_generation(initial),'Backup baseline mismatch')
            need(f.save(fixture('changed'),expected=token())['ok'],'Changed save failed')
            (root/'current-only.bin').write_bytes(b'current')
        old=active.snapshot(root);source_fp=external.snapshot(backup);old_token=token();before_settings=settings()
        target=external if operation=='backup' else active
        def checkpoint(p):
            if p!=phase:return
            plan=json.loads(target.plan.read_text(encoding='utf8')) if target.plan.exists() else None
            dump(journal,dict(operation=operation,phase=p,initial=initial,old=old,source=source_fp,oldToken=old_token,settings=before_settings,plan=plan,activeAtExit=active.snapshot(root),backupAtExit=external.snapshot(backup),stageAtExit=target.snapshot(target.stage),savedMarker=(root/REVISION_MARKER).read_text(encoding='utf8') if root.exists() and (root/REVISION_MARKER).exists() else None))
            os._exit(EXIT)
        if operation=='backup':backup_snapshot(f,str(backup),expected=old_token,checkpoint=checkpoint)
        else:restore_snapshot(f,str(backup),expected=old_token,source_fingerprint=format_generation(source_fp),checkpoint=checkpoint)
        raise AssertionError('Checkpoint not reached')
    w=json.loads(journal.read_text(encoding='utf8'));promoted=phase in PROMOTED
    need(w['operation']==operation and w['phase']==phase,'Incorrect crash witness')
    need(settings()==w['settings'],'Settings changed')
    if operation=='backup':
        need(active.snapshot(root)==w['old'],'Active store changed during backup')
        if phase!='complete':
            need(external.control.exists(),'Interrupted backup journal missing')
            before=external.snapshot(external.control)
            try:backup_snapshot(f,str(backup),expected=token())
            except ValueError:pass
            else:raise AssertionError('External journal should hold backup')
            need(external.snapshot(external.control)==before,'Held journal altered')
        with root_lock(backup,timeout=5):
            verdict=external.recover();need(external.recover()=='NO_TRANSACTION','Repeated backup recovery not stable')
        need(verdict==('NO_TRANSACTION' if phase=='complete' else 'NEW_COMMITTED' if promoted else 'OLD_PRESERVED'),'Unexpected backup recovery '+verdict)
        need(external.snapshot(backup)==(w['initial'] if promoted else None),'Backup recovery fingerprint mismatch')
        need(active.snapshot(root)==w['old'],'Backup recovery changed source')
        expected_label='initial'
    else:
        # Fresh facade startup must recover the active journal automatically.
        need(not active.control.exists(),'Active journal not retired by startup')
        expected=w['activeAtExit'] if promoted else w['old']
        need(active.snapshot(root)==expected,'Restore recovery fingerprint mismatch')
        need(external.snapshot(backup)==w['source']==w['initial'],'Restore source changed')
        if promoted:
            files=lambda r:{p.relative_to(r).as_posix():p.read_bytes() for p in r.rglob('*') if p.is_file() and p.relative_to(r).as_posix()!=REVISION_MARKER}
            need(files(root)==files(backup),'Restored non-marker bytes differ')
            need((root/REVISION_MARKER).read_bytes()!=(backup/REVISION_MARKER).read_bytes(),'Restored revision reused')
        expected_label='initial' if promoted else 'changed';verdict='NEW_RECOVERED' if promoted else 'OLD_RECOVERED'
        with root_lock(root,timeout=5):need(active.recover()=='NO_TRANSACTION','Repeated active recovery not stable')
    state,status=f.load();need(state['bookmarks']['config']['marker']==expected_label and len(state['bookmarks']['links'])==2,'Recovered logical state mismatch')
    after=active.snapshot(root);need(settings()==w['settings'],'Recovery changed settings')
    # Epoch changes on restart even when underlying content does not.
    need(status['generation']!=w['oldToken'],'Restart reused old token')
    try:f.save(fixture('unexpected'),expected=w['oldToken'])
    except StaleGeneration:pass
    else:raise AssertionError('Pre-crash token accepted after restart')
    need(active.snapshot(root)==after and not active.control.exists() and not external.control.exists(),'Final recovery state changed')
    dump(case/'result.json',dict(operation=operation,phase=phase,verdict=verdict,expectedLabel=expected_label,active=after,backup=external.snapshot(backup),settingsPreserved=True,preCrashTokenRejected=True,sourcePreserved=True,controlRetired=True,processExit=EXIT))


def matrix(source,out,synthetic):
    out.mkdir(parents=True,exist_ok=False)
    env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL'}}
    script=Path(__file__).resolve();results=[]
    with tempfile.TemporaryDirectory(prefix='eveos-fixture-snapshot-') as d:
        for operation in ('backup','restore'):
            for phase in PHASES:
                name=operation+'-'+phase;case=Path(d).resolve()/name;case.mkdir()
                for action in ('crash','recover'):
                    cmd=[sys.executable,'-I','-B',str(script),'--source',str(source),'--child',str(case),'--operation',operation,'--phase',phase,'--action',action]
                    if synthetic:cmd+=['--synthetic']
                    p=subprocess.run(cmd,cwd=case,env=env,capture_output=True,timeout=90)
                    (out/(name+'-'+action+'.log')).write_bytes(p.stdout+b'\n'+p.stderr)
                    need(p.returncode==(EXIT if action=='crash' else 0),name+' '+action+' returned '+str(p.returncode)+' '+p.stderr.decode(errors='replace')[-1200:])
                for filename in ('witness.json','result.json'):(out/(name+'-'+filename)).write_bytes((case/filename).read_bytes())
                results.append(json.loads((case/'result.json').read_text(encoding='utf8')));print('SNAPSHOT_CRASH_PASS '+name,flush=True)
    dump(out/'summary.json',dict(status='PASS',fixture='synthetic' if synthetic else 'actual-storage',cases=results,count=len(results)))


if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('--source',type=Path,required=True);a.add_argument('--out',type=Path);a.add_argument('--child',type=Path);a.add_argument('--operation');a.add_argument('--phase');a.add_argument('--action');a.add_argument('--synthetic',action='store_true');q=a.parse_args()
    if q.child:child(q.source.resolve(),q.child.resolve(),q.operation,q.phase,q.action,q.synthetic)
    else:matrix(q.source.resolve(),q.out.resolve(),q.synthetic)
