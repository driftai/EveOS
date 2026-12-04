"""Characterize real selection HTTP boundaries on an empty disposable fixture."""
import argparse, json, os, sys, threading, copy, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

def run(source,case,out,policy):
    assert policy in ("observed-gap","conditional","review","commit")
    assert Path.cwd().resolve()==case and not any(case.iterdir()) and source not in case.parents and case not in source.parents
    sys.path.insert(0,str(source/'tools/smoke'))
    from modular_storage_facade_smoke import install_scope, payload, request_json
    install_scope(source)
    os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1';os.environ['EVEOS_STORAGE_SCOPED_GATE']='1'
    from server_modules import eve_state_store as api
    from server_modules.eve_state_store_transaction import Transaction
    root=case/'data'/'modular-state'; assert api.get_active_store_root()==root
    tx=Transaction(root); rows=[];findings=[];status='FAIL'
    def check(name,v):
        rows.append({'name':name,'pass':bool(v)}); assert v,name
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            url=urlsplit(self.path)
            if not api.handle_get_request(self,url.path,parse_qs(url.query)): self.send_error(404)
        def do_POST(self):
            if not api.handle_post_request(self,self.path):self.send_error(404)
    try:
        with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            print(f'SELECTION_FIXTURE_SERVER {policy} | PID {os.getpid()} | 127.0.0.1:{server.server_port}',
                  file=sys.stderr,flush=True)
            def req(path,body=None,token=None):return request_json(server.server_port,path,body,token)
            def expect(code,path,body=None,token=None):
                actual,value=req(path,body,token);assert actual==code,(path,actual,code);return value
            def select(path,token=None,create=False):return req('path',{'path':str(path),'createIfMissing':create},token)
            def load():return expect(200,'load')
            try:
                initial=load();token=initial['status']['generation'];check('absent-authoritative-generation',token.endswith(':absent'))
                if policy=='commit':
                    commit_cases(case,api,root,tx,req,expect,load,check,server,token,payload,request_json)
                    status='PASS';return
                if policy=='review':
                    review_cases(case,api,root,tx,req,expect,load,check,server,token,payload,request_json)
                    status='PASS';return
                seed=payload('selection-fixture');seed['bookmarks']['links'].append({'id':'sibling','title':'Sibling','url':'https://example.invalid/sibling','workspace':'main','category':'Sibling'})
                saved=expect(200,'save',seed,token);full=load();fulltoken=full['status']['generation'];before=tx.snapshot(root)
                check('seed-three-bookmarks',len(full['state']['bookmarks']['links'])==3 and saved['status']['generation']==fulltoken)
                tab=next(p.parent for p in root.rglob('tab.json') if json.loads(p.read_text(encoding='utf-8')).get('id')=='main')
                card=next(p.parent for p in tab.rglob('card.json') if json.loads(p.read_text(encoding='utf-8')).get('categoryName')=='Fixture')
                check('full-path-is-advisory',expect(200,'path')['selection']['layer']=='store' and expect(200,'status').get('savePrecondition') is False and 'generation' not in expect(200,'status'))
                code,switched=select(card,fulltoken);check('card-selection-observed',code==200 and switched['selection']['layer']=='card' and switched['status'].get('savePrecondition') is False)
                scoped=load();ct=scoped['status']['generation'];check('card-load-is-projection',len(scoped['state']['bookmarks']['links'])==1 and scoped['state']['metadata']['type']=='card' and ct[:67]!=fulltoken[:67])
                check('selection-does-not-change-datapack',tx.snapshot(root)==before)
                check('stale-full-save-rejected',req('save',full['state'],fulltoken)[0]==409 and tx.snapshot(root)==before)
                # Characterize the known selection admission gap, not a safety PASS.
                code,stale=select(tab,fulltoken)
                if policy=='observed-gap':
                    check('stale-path-request-observation',code==200 and stale['selection']['layer']=='tab')
                    findings.append({'name':'stale-generation-path-switch-accepted','httpStatus':code,'defect':True})
                else:
                    check('stale-path-request-rejected',code==409 and load()['status']['generation']==ct and tx.snapshot(root)==before)
                    code,stale=select(tab,ct);check('fresh-tab-selection-accepted',code==200 and stale['selection']['layer']=='tab')
                workspace=load();check('tab-projection-observed',workspace['state']['metadata']['type']=='workspace' and len(workspace['state']['bookmarks']['links'])==2)
                check('old-card-save-rejected-after-switch',req('save',scoped['state'],ct)[0]==409 and tx.snapshot(root)==before)
                code,again=select(root)
                if policy=='observed-gap':
                    check('missing-path-token-observation',code==200 and again['selection']['layer']=='store')
                    findings.append({'name':'missing-generation-path-switch-accepted','httpStatus':code,'defect':True})
                else:
                    wt=workspace['status']['generation'];check('missing-path-token-rejected',code==428 and load()['status']['generation']==wt and tx.snapshot(root)==before)
                    code,again=select(root,wt);check('fresh-full-selection-accepted',code==200 and again['selection']['layer']=='store')
                end=load();check('full-selection-epoch-rotated',end['status']['generation'][:67]!=fulltoken[:67] and end['state']['bookmarks']['links']==full['state']['bookmarks']['links'])
                missing=case/'never-created';check('implicit-root-creation-held',select(missing,end['status']['generation'],True)[0]==400 and not missing.exists())
                check('query-scoped-load-and-preview-held',req('load?layer=card&workspaceId=main&categoryName=Fixture')[0]==409 and req('path?layer=card&workspaceId=main&categoryName=Fixture')[0]==409)
                check('direct-unsupported-operations-held',all(req(route,{})[0]==409 for route in ('pick-folder','normalize-filenames','backup-layer','import-layer')))
                file=next(card.rglob('*.json'));check('file-selection-held',select(file,end['status']['generation'])[0]==400)
                check('all-selection-observations-preserved-root',tx.snapshot(root)==before and load()['status']['generation']==end['status']['generation'])
                if policy=='conditional':
                    et=end['status']['generation'];settings=api.STORE_SETTINGS_FILE;settings_bytes=settings.read_bytes()
                    check('malformed-selection-token-rejected',select(card,'malformed')[0]==400)
                    check('advisory-selection-token-rejected',select(card,expect(200,'status')['changeHint'])[0]==400)
                    check('duplicate-selection-token-rejected',request_json(server.server_port,'path',{'path':str(card)},et,True)[0]==400)
                    check('invalid-selection-payload-rejected',req('path',{'path':str(card),'createIfMissing':'false'},et)[0]==400)
                    check('invalid-request-settings-and-bytes-unchanged',settings.read_bytes()==settings_bytes and tx.snapshot(root)==before and load()['status']['generation']==et)
                    changed=copy.deepcopy(end['state']);changed['bookmarks']['links'][0]['title']='Changed content'
                    new=expect(200,'save',changed,et)['status']['generation'];updated=tx.snapshot(root)
                    check('stale-content-selection-rejected',select(card,et)[0]==409 and settings.read_bytes()==settings_bytes and tx.snapshot(root)==updated)
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        codes=list(pool.map(lambda path:select(path,new)[0],(tab,card)))
                    check('competing-selection-one-winner',sorted(codes)==[200,409])
                    check('competing-selection-preserves-datapack',tx.snapshot(root)==updated and load()['status']['generation'][:67]!=new[:67])
                status='CHARACTERIZED' if policy=='observed-gap' else 'PASS'
            finally:server.shutdown();thread.join(10);assert not thread.is_alive()
    finally:out.write_text(json.dumps({'status':status,'policy':policy,'rows':rows,'findings':findings},indent=2)+'\n',encoding='utf-8')
    print('SELECTION_FIXTURE_'+status,len(rows),flush=True)
def review_cases(case,api,root,tx,req,expect,load,check,server,token,payload,request_json):
    from server_modules.eve_state_store_transaction_service import format_generation
    from server_modules.eve_state_store_transaction import Transaction
    target=case/'review-target'; missing=case/'never-created'; settings=api.STORE_SETTINGS_FILE
    def body(path):return {'mode':'review-selection-v1','layer':'store','targetPath':str(path)}
    def review(path,gen=None):return req('selection-review',body(path),gen)
    check('absent-active-held',review(target,token)[0]==400 and not target.exists())
    seed=payload('review-source'); saved=expect(200,'save',seed,token)
    expect(200,'path',{'path':str(root),'createIfMissing':False},saved['status']['generation'])
    g=load()['status']['generation'];before=tx.snapshot(root); settings_before=settings.read_bytes()
    check('missing-token-held',review(target)[0]==428)
    check('malformed-token-held',review(target,'bad')[0]==400)
    check('duplicate-token-held',request_json(server.server_port,'selection-review',body(target),g,True)[0]==400)
    check('advisory-token-held',review(target,expect(200,'status')['changeHint'])[0]==400)
    check('stale-token-held-before-target-lock',review(missing,token)[0]==409 and not Transaction(missing).control.exists() and not missing.with_name('.'+missing.name+'.dex-lock').exists())
    check('missing-target-held',review(missing,g)[0]==400 and not missing.exists())
    check('active-root-held',review(root,g)[0]==400)
    check('nested-root-held',review(root/'tabs',g)[0]==400)
    check('relative-path-held',review('relative',g)[0]==400)
    check('extra-field-held',req('selection-review',dict(body(target),createIfMissing=True),g)[0]==400)
    check('wrong-mode-held',req('selection-review',dict(body(target),mode='exact-snapshot-v1'),g)[0]==409)
    check('scope-held',req('selection-review',dict(body(target),layer='card'),g)[0]==409)
    backup=expect(200,'backup-layer',{'mode':'exact-snapshot-v1','layer':'store','destinationPath':str(target),'overwrite':False},g)
    target_tx=Transaction(target); fingerprint=target_tx.snapshot(target)
    check('snapshot-established',backup['sourceFingerprint']==format_generation(fingerprint))
    response=expect(200,'selection-review',body(target),g)
    check('review-explicitly-nonmutating',response['reviewOnly'] is True and response['targetPath']==str(target) and response['activeGeneration']==g)
    check('review-target-fingerprint',response['targetFingerprint']==format_generation(fingerprint))
    check('review-summary',response['summary']=={'files':fingerprint['count'],'bookmarks':len(seed['bookmarks']['links']),'connections':len(seed['library']['connections'])})
    check('review-preserves-both-roots-and-settings',tx.snapshot(root)==before and target_tx.snapshot(target)==fingerprint and settings.read_bytes()==settings_before and load()['status']['generation']==g)
    (target/'opaque-review.txt').write_text('preserve me',encoding='utf8');changed=target_tx.snapshot(target)
    response=expect(200,'selection-review',body(target),g)
    check('changed-target-new-fingerprint',response['targetFingerprint']==format_generation(changed) and changed!=fingerprint)
    target_tx.control.mkdir();(target_tx.control/'unrecognized.txt').write_text('keep',encoding='utf8')
    check('external-journal-held-not-recovered',review(target,g)[0]==400 and (target_tx.control/'unrecognized.txt').read_text()=='keep' and target_tx.snapshot(target)==changed)
    check('review-never-selected-target',settings.read_bytes()==settings_before and api.get_active_store_root()==root and tx.snapshot(root)==before and load()['status']['generation']==g)

def commit_cases(case,api,root,tx,req,expect,load,check,server,token,payload,request_json):
    from server_modules.eve_state_store_transaction import Transaction
    from server_modules.eve_state_store_transaction_service import format_generation
    from unittest.mock import patch
    target=case/'reviewed-target'; target_tx=Transaction(target); settings=api.STORE_SETTINGS_FILE
    def review(path,g):return expect(200,'selection-review',{'mode':'review-selection-v1','layer':'store','targetPath':str(path)},g)
    def body(path,fp):return {'mode':'commit-selection-v1','layer':'store','targetPath':str(path),'targetFingerprint':fp,'confirmed':True}
    def commit(path,fp,g):return req('selection-commit',body(path,fp),g)
    seed=payload('destination'); g=expect(200,'save',seed,token)['status']['generation']
    expect(200,'path',{'path':str(root)},g); g=load()['status']['generation']
    expect(200,'backup-layer',{'mode':'exact-snapshot-v1','layer':'store','destinationPath':str(target),'overwrite':False},g)
    g=expect(200,'save',payload('original'),g)['status']['generation']; before=tx.snapshot(root); settings_before=settings.read_bytes()
    fp=review(target,g)['targetFingerprint']; target_before=target_tx.snapshot(target)
    check('distinct-roots',before!=target_before and fp==format_generation(target_before))
    check('missing-generation',commit(target,fp,None)[0]==428)
    check('malformed-generation',commit(target,fp,'bad')[0]==400)
    check('duplicate-generation',request_json(server.server_port,'selection-commit',body(target,fp),g,True)[0]==400)
    check('missing-confirmation',req('selection-commit',dict(body(target,fp),confirmed=False),g)[0]==400)
    check('extra-field',req('selection-commit',dict(body(target,fp),createIfMissing=True),g)[0]==400)
    check('invalid-fingerprint',commit(target,'bad',g)[0]==400 and commit(target,'absent',g)[0]==400)
    check('stale-active-generation',commit(target,fp,token)[0]==409)
    check('same-root-held',commit(root,format_generation(before),g)[0]==400)
    check('scoped-mode-held',req('selection-commit',dict(body(target,fp),layer='card'),g)[0]==409)
    (target/'opaque.txt').write_text('changed',encoding='utf8'); changed=target_tx.snapshot(target)
    check('changed-reviewed-fingerprint-held',commit(target,fp,g)[0]==409)
    check('rejections-preserve-selection',settings.read_bytes()==settings_before and tx.snapshot(root)==before and target_tx.snapshot(target)==changed and load()['status']['generation']==g)
    fp=review(target,g)['targetFingerprint']; target_tx.control.mkdir(); (target_tx.control/'unknown').write_text('keep',encoding='utf8')
    check('external-journal-held',commit(target,fp,g)[0]==400 and (target_tx.control/'unknown').read_text()=='keep')
    (target_tx.control/'unknown').unlink();target_tx.control.rmdir()
    result=expect(200,'selection-commit',body(target,fp),g)
    check('explicit-commit-result',result['selected'] is True and result['requiresLoad'] is True and result['targetFingerprint']==fp and result['rootPath']==str(target) and 'generation' not in result)
    loaded=load(); new=loaded['status']['generation']
    check('readback-target-state',loaded['state']['bookmarks']['config']['marker']=='destination' and new[:67]!=g[:67])
    check('exact-both-root-bytes',tx.snapshot(root)==before and target_tx.snapshot(target)==changed and settings.read_bytes()!=settings_before)
    check('old-save-held',req('save',payload('unsafe'),g)[0]==409 and target_tx.snapshot(target)==changed)
    check('lost-ack-retry-held',commit(target,fp,g)[0]==409 and load()['status']['generation']==new)
    back=review(root,new)['targetFingerprint'];check('inactive-default-review',back==format_generation(before))
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes=list(pool.map(lambda _:commit(root,back,new)[0],range(2)))
    check('competing-reviewed-commit-one-winner',sorted(codes)==[200,409])
    restored=load(); final=restored['status']['generation']
    check('return-default-exact',restored['state']['bookmarks']['config']['marker']=='original' and final[:67]!=g[:67] and tx.snapshot(root)==before and target_tx.snapshot(target)==changed)
    # Failure before persistence must hold rather than silently retry. Restart
    # explicitly reloads the durable selection, not a guessed browser state.
    facade=api._TRANSACTION_FACADE
    with patch.object(facade,'_persist',side_effect=OSError('fixture persist failure')):
        check('persist-failure-held',commit(target,fp,final)[0]==503 and req('load')[0]==503)
    facade.startup(); check('restart-preserves-durable-default',load()['state']['bookmarks']['config']['marker']=='original' and tx.snapshot(root)==before and target_tx.snapshot(target)==changed)
    final=load()['status']['generation']; settings_before=settings.read_bytes()
    original=facade._persist
    def after_replace(*args):
        original(*args);raise OSError('fixture ack failure after replace')
    with patch.object(facade,'_persist',side_effect=after_replace):
        check('post-replace-failure-held',commit(target,fp,final)[0]==503 and req('load')[0]==503 and settings.read_bytes()!=settings_before)
    facade.startup();check('restart-readback-target-no-replay',load()['state']['bookmarks']['config']['marker']=='destination' and tx.snapshot(root)==before and target_tx.snapshot(target)==changed)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--case',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--policy',choices=('observed-gap','conditional','review','commit'),required=True);a=p.parse_args()
    try:
        run(a.source.resolve(),a.case.resolve(),a.out.resolve(),a.policy)
    except Exception:
        traceback.print_exc(file=sys.stdout)
        raise SystemExit('SELECTION_FIXTURE_FAILED '+a.policy)
