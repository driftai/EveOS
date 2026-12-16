"""DEX-4C: candidate JS definition overlap from immutable blobs, not redundancy."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from awareness import read_reason, BUDGET
from ledger_genesis import canonical
from snapshot import snapshot

SCHEMA = 'eveos.dex.js-measurement.v1'
PARSER_SHA = 'fdb08546776ec6228b03e8d02b40d4ab3255bae5f401adba7ff5dad927ac5c9c'
EXTENSIONS = {'.js', '.mjs', '.cjs'}
SENSOR = Path(__file__).with_name('js_ast_sensor.cjs')


def sha(data):return hashlib.sha256(data).hexdigest()


def decode_bound_response(request, line, error):
    reply = json.loads(line)
    if not isinstance(reply,dict) or reply.get('requestSha256') != sha(request.removesuffix(b'\n')) or 'result' not in reply:
        raise ValueError(error)
    return reply['result']


def verified_flow_parser(value):
    """Resolve the supplied local parser and verify its canonical pinned bytes."""
    try:
        parser=Path(value).expanduser().resolve(strict=True)
        if not parser.is_file():
            raise ValueError('DEX parser file is unavailable')
        with parser.open('rb') as stream:
            data=stream.read(1024*1024+1)
    except (OSError,RuntimeError):
        raise ValueError('DEX parser file is unavailable') from None
    if sha(data)!=PARSER_SHA:
        raise ValueError('DEX parser hash mismatch')
    return parser


def validate_rows(rows, entries, prior):
    bypath = {r['path']: r for r in rows}
    if len(bypath) != len(rows) or len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate measurement path or identity')
    if set(bypath) != {e.path for e in entries}:raise ValueError('Coverage mismatch')
    for e in entries:
        r = bypath[e.path]
        if (r['revision'],r['mode'],r['evidenceFingerprint']) != (e.oid,e.mode,prior['evidenceFingerprint']):
            raise ValueError('Revision mismatch')
        if r['qualification'] != 'NOT_QUALIFIED' or any(r[k] is not None for k in ('redundancyScore','freshnessScore','outdatedScore')):
            raise ValueError('Unexpected health score')
        expected = 'source' if r['category'] in {'source-candidate','source-fragment','script-candidate','git-hook'} else 'test' if r['category']=='test-candidate' else None
        if r['partition'] != expected:raise ValueError('Partition mismatch')
    return bypath


def inspect_result(result):
    states = {'MEASURED','NO_ELIGIBLE_DEFINITIONS','EMPTY_NOT_MEASURED','PARSE_OR_BUDGET_UNAVAILABLE'}
    if result['state'] not in states or bool(result['units']) != (result['state']=='MEASURED'):
        raise ValueError('Invalid parser result')
    for ordinal,u in enumerate(result['units']):
        if u['ordinal'] != ordinal or u['astNodes'] < 30 or not 1 <= u['startLine'] <= u['endLine'] or not re.fullmatch('[0-9a-f]{64}',u['fingerprint']):
            raise ValueError('Invalid parser unit')
    return result


def measure(root, rows, prior, parser, *, ref='HEAD', node='node'):
    parser=verified_flow_parser(parser)
    commit,tree,entries = snapshot(root,ref)
    if (commit,tree,len(entries)) != (prior['commit'],prior['tree'],prior['records']):raise ValueError('Snapshot mismatch')
    bypath = validate_rows(rows,entries,prior)
    profiles = {}; structural = defaultdict(list); used = 0
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_') and k.upper() not in ('NODE_OPTIONS','NODE_PATH')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1')
    version = subprocess.check_output([node,'--version'],env=env).decode('ascii').strip()
    with subprocess.Popen(['git','-C',str(root),'cat-file','--batch'],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as blobs, \
         subprocess.Popen([node,str(SENSOR),str(parser.resolve()),PARSER_SHA],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as worker:
        try:
            for e in entries:
                r = bypath[e.path]; ext = PurePosixPath(e.path).suffix.lower()
                p = dict(id=r['id'],path=e.path,revision=e.oid,mode=e.mode,category=r['category'],partition=r['partition'],jsState='NOT_APPLICABLE',units=[])
                profiles[r['id']] = p
                if ext not in EXTENSIONS or not r['partition']:continue
                reason = read_reason(e,r)
                if reason or r['exactObjectState'] not in ('MEASURED','EMPTY_NOT_MEASURED'):
                    p.update(jsState='NOT_MEASURED',limitation=reason or r['exactObjectState']);continue
                if not e.size:p['jsState']='EMPTY_NOT_MEASURED';continue
                if used+e.size>BUDGET:p['jsState']='BYTE_BUDGET';continue
                blobs.stdin.write(e.oid.encode('ascii')+b'\n');blobs.stdin.flush()
                if blobs.stdout.readline().decode('ascii').split()!=[e.oid,'blob',str(e.size)]:raise ValueError('Git blob header mismatch')
                data=blobs.stdout.read(e.size)
                if len(data)!=e.size or blobs.stdout.read(1)!=b'\n':raise ValueError('Truncated Git blob')
                used+=len(data)
                try:
                    if b'\0' in data:raise UnicodeError('Binary')
                    source=data.decode('utf-8-sig')
                except UnicodeError:p['jsState']='NON_TEXT';continue
                request=canonical(dict(source=source,extension=ext,boundSourcePath=e.path))
                worker.stdin.write(request);worker.stdin.flush()
                result=inspect_result(decode_bound_response(request,worker.stdout.readline(),'JavaScript measurement response binding mismatch'))
                p.update(jsState=result['state'],units=result['units'])
                for u in p['units']:structural[(p['partition'],u['fingerprint'])].append((r['id'],u['ordinal']))
            blobs.stdin.close();worker.stdin.close()
            if blobs.wait() or worker.wait():raise ValueError('Reader or parser failed')
        except BaseException:
            for proc in (blobs,worker):
                if proc.poll() is None:proc.kill()
            raise
    groups=[];matched=defaultdict(set)
    for (lane,key),members in sorted(structural.items()):
        if len({i for i,_ in members})<2:continue
        groups.append(dict(kind='javascript-exact-ast-candidate',partition=lane,key=key,members=[dict(id=i,ordinal=o) for i,o in sorted(members)]))
        for i,o in members:matched[i].add(o)
    analyzer=sha(canonical(dict(schema=SCHEMA,parser=PARSER_SHA,node=version,
        files={n:sha(Path(__file__).with_name(n).read_bytes()) for n in ('js_ast_sensor.cjs','js_callable_analysis.cjs','flow_sensor.cjs','js_measurement.py','awareness.py','snapshot.py','ledger_genesis.py')})))
    fp=sha(canonical(dict(analyzer=analyzer,tree=tree,prior=prior['evidenceFingerprint'],measurements=sha(b''.join(canonical(r) for r in rows)))))
    for i,p in profiles.items():
        count=len(p['units']);hits=len(matched[i]);p.update(evidenceFingerprint=fp,eligibleJSDefinitions=count,matchedJSDefinitions=hits,
            jsStructuralOverlapPercent=round(100*hits/count,4) if count else None,
            redundancyScore=None,freshnessScore=None,outdatedScore=None,qualification='NOT_QUALIFIED')
    records=sorted(profiles.values(),key=lambda r:r['id'])
    report=dict(schema=SCHEMA,status='DEX04C_JS_MEASUREMENT_PASS',commit=commit,tree=tree,records=len(records),
        priorEvidenceFingerprint=prior['evidenceFingerprint'],evidenceFingerprint=fp,analyzerFingerprint=analyzer,
        parserVersion='8.15.0',parserSha256=PARSER_SHA,nodeVersion=version,bytesRead=used,
        jsStates=dict(Counter(p['jsState'] for p in records)),groups=len(groups),structuralPeerCells=sum(bool(v) for v in matched.values()),
        eligibleJSDefinitions=sum(p['eligibleJSDefinitions'] for p in records),matchedJSDefinitions=sum(p['matchedJSDefinitions'] for p in records),
        semanticCompleteness='UNPROVEN',healthScore=None,healthScoresIssued=0,qualification='NOT_QUALIFIED')
    return records,groups,report


def run(repo,measurements,summary,parser,out):
    raw=measurements.read_bytes();prior=json.loads(summary.read_bytes())
    if prior['schema']!='eveos.dex.structural-measurement.v1' or sha(raw)!=prior['artifactHashes']['measurements.jsonl']:
        raise ValueError('Prior measurements hash/schema mismatch')
    records,groups,report=measure(repo,[json.loads(x) for x in raw.splitlines()],prior,parser)
    payload={'js-measurements.jsonl':b''.join(canonical(r) for r in records),'js-clone-groups.json':canonical(groups)}
    report.update(inputHashes={'measurements.jsonl':sha(raw),'summary.json':sha(summary.read_bytes())},artifactHashes={n:sha(b) for n,b in payload.items()})
    out.mkdir(parents=True,exist_ok=False)
    for n,b in payload.items():(out/n).write_bytes(b)
    (out/'summary.json').write_bytes(canonical(report))
    print(report['status'],json.dumps(report,sort_keys=True));return report


if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','measurements','summary','parser','out'):a.add_argument('--'+n,type=Path,required=True)
    x=a.parse_args();run(x.repo,x.measurements,x.summary,x.parser,x.out)

def markdown_flow_roles(repo, entries, groups, parser):
    from snapshot import git
    eligible={e.path:e for e in entries if e.mode in ('100644','100755') and e.kind=='blob' and e.size is not None}
    sensor=Path(__file__).with_name('flow_sensor.cjs')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('NODE_OPTIONS','NODE_PATH')}
    requests, selected, results, budget=[],[],{},1024*1024
    for path,spans in groups.items():
        entry=eligible.get(path)
        extension=PurePosixPath(path).suffix.lower()
        if extension not in EXTENSIONS or not entry or entry.size>min(262144,budget): continue
        data=git(repo,'cat-file','blob',entry.oid)
        try: source=data.decode('utf-8')
        except UnicodeError: continue
        if '\0' in source: continue
        budget-=len(data); selected.append(path)
        requests.append(canonical(dict(source=source,extension=extension,commentSpans=spans,boundSourcePath=path)))
    if requests:
        try:
            worker=subprocess.run(['node',str(sensor),str(parser),PARSER_SHA],input=b''.join(requests),
                                  capture_output=True,env=env,timeout=30,check=True)
            replies=[decode_bound_response(request,line,'Markdown comment sensor response binding mismatch')
                     for request,line in zip(requests,worker.stdout.splitlines(),strict=True)]
        except (OSError,subprocess.SubprocessError,ValueError):
            replies=[]
        if len(replies)==len(selected):
            for path,rows in zip(selected,replies,strict=True):
                if isinstance(rows,list) and len(rows)==len(groups[path]) and all(x in ('PARSED_COMMENT_ONLY','UNKNOWN') for x in rows):
                    results[path]=rows
    return [(path,spans,results.get(path,['UNKNOWN']*len(spans))) for path,spans in sorted(groups.items())]
