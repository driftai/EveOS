"""Native fixture catalog and isolated runner. No live data, archive or chat dependency."""
import argparse
import hashlib
import json
import os
import platform
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
STORAGE = HERE / 'storage'
sys.path.insert(0,str(HERE))
try:
    from fixture_catalog_reader import decode_fixture_catalog, read_fixture_catalog
finally:
    sys.path.pop(0)
ENV_KEYS = {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL','PLAYWRIGHT_BROWSERS_PATH'}
ENV = {k:v for k,v in os.environ.items() if k.upper() in ENV_KEYS}
ENV.update(PYTHONDONTWRITEBYTECODE='1', GIT_NO_REPLACE_OBJECTS='1', GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')


def need(value, code):
    if not value:
        raise ValueError(code)


def read(path):
    return json.loads(path.read_bytes())


def dump(path, data):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2)+'\n', encoding='utf-8')
    tmp.replace(path)


def catalog(path=HERE/'catalog.json', *, raw=None):
    data = read_fixture_catalog(path) if raw is None else decode_fixture_catalog(raw)
    need(data['schema']==1, 'UNSUPPORTED_CATALOG')
    rows = data['fixtures']
    ids = {row['id']:row for row in rows}
    need(len(ids)==len(rows), 'DUPLICATE_FIXTURE_ID')
    for name,row in ids.items():
        need(re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+',name) is not None, 'INVALID_FIXTURE_ID')
        need(name.startswith(row['family']+'.') and row['family'] in data['families'], 'INVALID_FAMILY')
        need(row['adapter'] in ('browser','crash','selection','profile','inventory','context-inventory'), 'UNKNOWN_ADAPTER')
        need(row['cost'] in ('normal','heavy') and row['capabilities'], 'INVALID_CAPABILITY')
        need(row.get('qualification') in ('strict','characterization'), 'INVALID_QUALIFICATION_ROLE')
        need(row['qualification']==('characterization' if row.get('policy')=='observed-gap' else 'strict'), 'QUALIFICATION_ROLE_DRIFT')
        need(row['adapter']!='browser' or row.get('lane') in ('synthetic','store','store-apply','backup','restore','settings','selection','selection-store','core-persist','selection-native'), 'INVALID_BROWSER_LANE')
        need(row['adapter']!='selection' or row.get('policy') in ('observed-gap','conditional','review','commit'), 'INVALID_SELECTION_POLICY')
        need(row['adapter']!='profile' or row.get('count') in (120,13200), 'INVALID_PROFILE_SIZE')
        need(row['adapter']!='profile' or (row['count']==13200)==(row['cost']=='heavy'), 'INVALID_HEAVY_POLICY')
    for profile, members in data['profiles'].items():
        need(members and len(members)==len(set(members)) and set(members)<=set(ids), 'INVALID_PROFILE')
    need(set(data['profiles']['all'])=={name for name,row in ids.items() if row['qualification']=='strict'}, 'ALL_PROFILE_COVERAGE')
    return data,ids


def plan(data, ids, profile=None, names=(), capabilities=()):
    need(not profile or profile in data['profiles'], 'UNKNOWN_PROFILE')
    picked = list(data['profiles'][profile]) if profile else []
    for name in names:
        need(name in ids, 'UNKNOWN_FIXTURE')
        if name not in picked: picked.append(name)
    for capability in capabilities:
        matches = [name for name,row in ids.items() if capability in row['capabilities']]
        need(matches, 'UNKNOWN_CAPABILITY')
        for name in matches:
            if name not in picked: picked.append(name)
    need(picked, 'EMPTY_PLAN')
    return [ids[name] for name in picked]


def git(source,*args):
    result = subprocess.run(['git','-c','core.fsmonitor=false','-C',str(source),*args], env=ENV, capture_output=True, timeout=60)
    need(result.returncode==0, 'GIT_SOURCE_CHECK_FAILED')
    return result.stdout


def witness(source):
    need(Path(os.fsdecode(git(source,'rev-parse','--show-toplevel')).strip()).resolve()==source, 'SOURCE_NOT_REPO_ROOT')
    need(not git(source,'status','--porcelain=v1','-z','--untracked-files=all'), 'SOURCE_NOT_CLEAN_USE_ISOLATED_CANDIDATE')
    return {'commit':git(source,'rev-parse','HEAD').decode().strip(), 'tree':git(source,'rev-parse','HEAD^{tree}').decode().strip()}


def external_output(source, output, browser_repo=None):
    output=output.resolve()
    for protected in (source, browser_repo):
        if protected:
            need(output!=protected and protected not in output.parents and output not in protected.parents, 'OUTPUT_MUST_BE_EXTERNAL')
    need(not output.exists(), 'OUTPUT_ALREADY_EXISTS')
    need(output.parent.is_dir(), 'OUTPUT_PARENT_MISSING')
    return output


def child(script, args, case, log, timeout, *, announce=False):
    with log.open('xb') as fp:
        result=subprocess.run([sys.executable,'-I','-B',str(STORAGE/script),*map(str,args)],cwd=case,env=ENV,
                              stdout=fp,stderr=None if announce else subprocess.STDOUT,timeout=timeout)
    need(result.returncode==0, 'FIXTURE_CHILD_FAILED')


def run_fixture(row, source, browser_repo, scratch, evidence, identity, *, statement_execution=False):
    adapter=row['adapter']; name=row['id']; case=scratch/name; case.mkdir()
    out=evidence/name; out.mkdir()
    sys.path.insert(0,str(STORAGE)) if str(STORAGE) not in sys.path else None
    if adapter=='browser':
        need(browser_repo is not None,'BROWSER_DEPENDENCIES_REQUIRED')
        from drive import run_lane
        from eveos_storage_fixture_inputs import bind_browser_inputs
        binding = bind_browser_inputs(source,identity['commit'],row['lane'],git)
        result=run_lane(browser_repo,source,case,out,row['lane'],statement_execution=statement_execution)
        count=len(result['rows'])+sum(len(result[k]['rows']) for k in ('reload','secondTab') if result.get(k))
        count+=sum(len(report['rows']) for report in result.get('hydration',{}).values())
        need(count==row['expected'],'BROWSER_COVERAGE_DRIFT')
        recorded={'status':'PASS','observations':count,'directInputs':binding,
                'environment':{'python':sys.version.split()[0],'platform':platform.platform(),
                               'node':result['node'],'playwright':result['playwright'],'chromium':result['chromium']}}
        # Seal the named browser outcomes in the ordinary lightweight run.
        recorded['browserReportSha256']=hashlib.sha256((out/(row['lane']+'-browser.json')).read_bytes()).hexdigest()
        if statement_execution:
            need(result.get('statementExecution',{}).get('schema')==1,'BROWSER_EXECUTION_WITNESS_MISSING')
            recorded['executionReportSha256']=recorded['browserReportSha256']
        return recorded
    if adapter=='context-inventory':
        from context_inventory import inventory_from_tree
        value=inventory_from_tree(git(source,'ls-tree','-r','-z',identity['commit'],'--','docs','tools','tests','AGENTS.md','README.md'),identity['commit'])
        need(all(value['counts'].values()),'CONTEXT_SURFACES_MISSING')
        dump(out/'inventory.json',value)
        return {'status':'PASS','counts':value['counts']}
    if adapter=='inventory':
        from inventory import inventory
        value=inventory(source,identity['commit']);dump(out/'inventory.json',value)
        return {'status':'PASS','literalHits':value['literalHits'],'apiSymbolHits':value['apiSymbolHits']}
    result_path=out/'result.json';args=['--source',source,'--out',result_path]
    if adapter=='selection':
        child('selection_probe.py',args+['--case',case,'--policy',row['policy']],case,out/'child.log',120,announce=True)
        result=read(result_path); expected='CHARACTERIZED' if row['policy']=='observed-gap' else 'PASS'
        need(result['status']==expected and len(result['rows'])==row['expected'] and all(r['pass'] is True for r in result['rows']), 'SELECTION_EVIDENCE_INCOMPLETE')
        need(len(result['findings'])==(2 if expected=='CHARACTERIZED' else 0),'SELECTION_FINDING_DRIFT')
        return {'status':expected,'observations':len(result['rows']),'unresolvedFindings':result['findings']}
    if adapter=='profile':
        child('facade_profile.py',args+['--child',case,'--count',row['count']],case,out/'child.log',1800)
        from facade_profile import BASE,SCOPED
        from profile_evidence import profile_valid
        value=profile_valid(read(result_path),row['count'],list(BASE+SCOPED))
        need(len(value['operations'])==row['expected'],'PROFILE_COVERAGE_DRIFT')
        return {'status':'PASS','observations':len(value['operations']),'bookmarks':row['count'],'seconds':round(sum(x['wallSeconds'] for x in value['operations']),6)}
    if adapter=='crash':
        dest=out/'matrix';child('snapshot_crash.py',['--source',source,'--out',dest],case,out/'child.log',1400)
        value=read(dest/'summary.json');need(value['status']=='PASS' and value['count']==row['expected']==len(value['cases']),'CRASH_COVERAGE_DRIFT')
        need(all(all(v[key] is True for key in ('settingsPreserved','preCrashTokenRejected','sourcePreserved','controlRetired')) for v in value['cases']),'CRASH_WITNESS_INCOMPLETE')
        return {'status':'PASS','observations':value['count']}
    raise ValueError('UNKNOWN_ADAPTER')


def execute(request, output, browser_repo, allow_heavy, source=ROOT, *, statement_execution=False):
    source=source.resolve();identity=witness(source)
    catalog_object=git(source,'show',identity['commit']+':tools/fixtures/catalog.json')
    data,ids=catalog(raw=catalog_object)
    rows=plan(data,ids,*request)
    need(allow_heavy or not any(r['cost']=='heavy' for r in rows),'HEAVY_OPT_IN_REQUIRED')
    if browser_repo:
        browser_repo=browser_repo.resolve()
    output=external_output(source,output,browser_repo)
    output.mkdir(exist_ok=False);results={}
    with tempfile.TemporaryDirectory(prefix='eveos-fixtures-') as tmp:
        scratch=Path(tmp).resolve()
        need(source not in scratch.parents and scratch not in source.parents,'SCRATCH_NOT_EXTERNAL')
        for row in rows:
            name=row['id'];start=time.monotonic()
            print('RUN '+name,flush=True)
            try:
                results[name]=run_fixture(row,source,browser_repo,scratch,output,identity,
                                          statement_execution=statement_execution)
            except Exception as exc:
                results[name]={'status':'FAILED','reason':type(exc).__name__,'detail':str(exc)[:500]}
            results[name]['elapsedSeconds']=round(time.monotonic()-start,3)
            print(results[name]['status']+' '+name,flush=True)
            dump(output/'summary.json',{'status':'RUNNING','source':identity,'results':results})
    unchanged=witness(source)==identity
    states={x['status'] for x in results.values()}
    status='FAILED' if 'FAILED' in states or not unchanged else 'CHARACTERIZED' if 'CHARACTERIZED' in states else 'PASS'
    dump(output/'summary.json',{'schema':1,'status':status,'source':identity,'sourceUnchanged':unchanged,
                               'catalogSha256':hashlib.sha256(catalog_object).hexdigest(),'results':results})
    print('FIXTURE_BATCH_'+status,flush=True)
    return 1 if status=='FAILED' else 3 if status=='CHARACTERIZED' else 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('list','plan','run'))
    parser.add_argument('--profile');parser.add_argument('--fixture',action='append',default=[])
    parser.add_argument('--capability',action='append',default=[])
    parser.add_argument('--out',type=Path);parser.add_argument('--browser-repo',type=Path)
    parser.add_argument('--allow-heavy',action='store_true')
    parser.add_argument('--statement-execution',action='store_true',help='Collect exact Chromium statement ranges in browser fixtures')
    args=parser.parse_args()
    request=(args.profile,args.fixture,args.capability)
    if args.command=='run':
        need(args.out is not None,'EXPLICIT_EXTERNAL_OUTPUT_REQUIRED')
        return execute(request,args.out,args.browser_repo,args.allow_heavy,statement_execution=args.statement_execution)
    data,ids=catalog()
    if args.command=='list':
        print(json.dumps(data,indent=2));return 0
    rows=plan(data,ids,*request)
    print(json.dumps({'fixtures':rows,'heavyOptInRequired':any(r['cost']=='heavy' for r in rows)},indent=2));return 0

if __name__=='__main__':
    try:sys.exit(main())
    except Exception as exc:print('FIXTURE_BLOCKED: '+str(exc),file=sys.stderr);sys.exit(1)
