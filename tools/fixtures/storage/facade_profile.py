"""Disposable exact-tree performance characterization; no live data."""
import argparse,copy,json,shutil,subprocess,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from storage_support import install,facade,fixture,need,dump
SIZES=(120,13200)
BASE=('initial-save','load','poll-cold','poll-warm-1','poll-warm-2','backup','replacement-save','restore','restored-load','stale-reject')
SCOPED=('card-select','card-load','card-save','full-select','full-load-after-card')

def child(source,case,out,count,synthetic):
    need(Path.cwd().resolve()==case and source not in case.parents and case not in source.parents and not any(case.iterdir()),'Disposable empty child required')
    install(source)
    from server_modules import eve_state_store_transaction as core
    from server_modules.eve_state_store_transaction_service import format_generation
    from server_modules.eve_state_store_snapshot import backup_snapshot,restore_snapshot
    f=facade(case,synthetic);root=case/'data'/'modular-state';backup=case/'snapshot';need(f.ready().root==root,'Root mismatch')
    if synthetic:
        original=f.write_raw
        def writer(target,state,progress):
            result=original(target,state,progress);entries=target/'tabs'/'entries';entries.mkdir()
            for link in state['bookmarks']['links']:(entries/(link['id']+'.json')).write_text(json.dumps(link),encoding='utf8')
            return result
        f.write_raw=writer;f.service.write_raw=writer
    def data(label):
        s=fixture(label);s['bookmarks']['links']=[dict(id=f'link-{i:05d}',title=f'{label} {i:05d}',url=f'https://example.invalid/{i}',workspace='main' if i%2==0 else 'other',category=f'Card {i%12}') for i in range(count)]
        s['knowledge']['scopedStorage']['dex-large']='x'*(3*1024**2);return s
    def projection(s):return sorted(tuple(x.get(k) for k in ('id','title','url','workspace','category')) for x in s['bookmarks']['links'])
    def check(state,wanted):
        need(projection(state)==projection(wanted),'Bookmark projection mismatch');need(state['knowledge']==wanted['knowledge'] and state['audioflix']==wanted['audioflix'],'Global sections changed')
    initial=data('initial');changed=data('changed');metrics={};busy=set();results=[]
    def timed(name,fn):
        def wrap(*a,**kw):
            if name in busy:return fn(*a,**kw)
            busy.add(name);start=time.perf_counter()
            try:return fn(*a,**kw)
            finally:
                busy.remove(name);m=metrics.setdefault(name,dict(calls=0,seconds=0.));m['calls']+=1;m['seconds']+=time.perf_counter()-start
        return wrap
    # Timings overlap (raw writer and copy can contain other timed work).
    f.read_raw=timed('raw_read',f.read_raw);f.write_raw=timed('raw_write',f.write_raw);f.service.write_raw=f.write_raw
    def measure(name,fn):
        metrics.clear();start=time.perf_counter();value=fn();wall=time.perf_counter()-start
        results.append(dict(operation=name,wallSeconds=round(wall,6),phases={k:dict(calls=v['calls'],seconds=round(v['seconds'],6)) for k,v in metrics.items()}))
        dump(out,dict(status='RUNNING',bookmarks=count,operations=results));print('PROFILE PASS '+str(count)+' '+name+' '+str(round(wall,3)),flush=True);return value
    tx=core.Transaction(root);token=f.load()[1]['generation']
    with patch.object(core,'scan',timed('content_scan',core.scan)),patch.object(shutil,'copytree',timed('copy_tree',shutil.copytree)):
        saved=measure('initial-save',lambda:f.save(initial,expected=token));token=saved['status']['generation'];first=tx.snapshot(root);need(first['count']>=count,'Too few fixture files')
        state,status=measure('load',f.load);check(state,initial);need(status['generation']==token and tx.snapshot(root)==first,'Load changed active root')
        cold=measure('poll-cold',f.poll);need(cold['integrity']=='AUDITED','Expected audited poll')
        for name in ('poll-warm-1','poll-warm-2'):
            warm=measure(name,f.poll);need(warm['changeHint']==cold['changeHint'] and warm['integrity']=='ADVISORY_CACHED' and 'generation' not in warm,'Warm observation mismatch')
        saved_backup=measure('backup',lambda:backup_snapshot(f,str(backup),expected=token));need(saved_backup['sourceFingerprint']==format_generation(first) and tx.snapshot(backup)==first,'Backup mismatch')
        saved=measure('replacement-save',lambda:f.save(changed,expected=token));newtoken=saved['status']['generation'];need(newtoken!=token,'Generation reused')
        restored=measure('restore',lambda:restore_snapshot(f,str(backup),expected=newtoken,source_fingerprint=saved_backup['sourceFingerprint']));restored_token=restored['status']['generation'];need(restored_token not in (token,newtoken) and tx.snapshot(backup)==first,'Restore identity/source mismatch')
        state,status=measure('restored-load',f.load);check(state,initial);need(status['generation']==restored_token,'Restored token mismatch');active=tx.snapshot(root)
        def stale():
            try:f.save(changed,expected=newtoken)
            except core.StaleGeneration:return
            raise AssertionError('Stale save accepted')
        measure('stale-reject',stale);need(tx.snapshot(root)==active,'Rejected save changed root')
        if not synthetic:
            card=next(p.parent for p in root.rglob('card.json') if (lambda m:m.get('workspaceId')=='main' and m.get('categoryName')=='Card 0')(json.loads(p.read_text(encoding='utf8'))))
            measure('card-select',lambda:f.switch(card));scoped,ss=measure('card-load',f.load);need(len(scoped['bookmarks']['links'])==(count+11)//12 and all(x['workspace']=='main' and x['category']=='Card 0' for x in scoped['bookmarks']['links']),'Scoped projection mismatch');need(tx.snapshot(root)==active,'Scope selection changed datapack')
            target=scoped['bookmarks']['links'][0];wanted=copy.deepcopy(initial);target['title']='Scoped edit';next(x for x in wanted['bookmarks']['links'] if x['id']==target['id'])['title']='Scoped edit'
            measure('card-save',lambda:f.save(scoped,expected=ss['generation']));measure('full-select',lambda:f.switch(root));state,status=measure('full-load-after-card',f.load);check(state,wanted)
    need(not tx.control.exists() and not core.Transaction(backup).control.exists(),'Journal remained')
    dump(out,dict(status='PASS',fixture='synthetic-storage' if synthetic else 'actual-storage',bookmarks=count,initialFiles=first['count'],operations=results,sourcePreserved=True,staleRejected=True,journalRetired=True,logicalProjectionMatches=True))

def matrix(source,out,synthetic):
    out.mkdir(parents=True,exist_ok=False);results=[]
    with tempfile.TemporaryDirectory(prefix='eveos-fixture-profile-') as tmp:
        for count in ((120,1200) if synthetic else SIZES):
            case=Path(tmp).resolve()/str(count);case.mkdir();result=out/(str(count)+'.json')
            args=[sys.executable,'-I','-B',str(Path(__file__).resolve()),'--source',str(source),'--out',str(result),'--child',str(case),'--count',str(count)]
            if synthetic:args.append('--synthetic')
            proc=subprocess.run(args,cwd=case,capture_output=True,timeout=1800);(out/(str(count)+'.log')).write_bytes(proc.stdout+b'\n'+proc.stderr)
            need(proc.returncode==0,'Profile failed '+str(count)+' '+proc.stderr.decode(errors='replace')[-1500:]);r=json.loads(result.read_text());need(r['status']=='PASS','Profile incomplete');results.append(r)
    dump(out/'summary.json',dict(status='PASS',fixture='synthetic-storage' if synthetic else 'actual-storage',results=results))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--child',type=Path);p.add_argument('--count',type=int);p.add_argument('--synthetic',action='store_true');a=p.parse_args()
    if a.child:
        need(a.count in (120,1200,13200),"Unsupported fixture size")
        child(a.source.resolve(),a.child.resolve(),a.out.resolve(),a.count,a.synthetic)
    else:matrix(a.source.resolve(),a.out.resolve(),a.synthetic)
