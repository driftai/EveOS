"""DEX-4B: exact-object and Python definition overlap, not semantic redundancy."""
import argparse
import ast
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
from awareness import read_reason, BUDGET
from ledger_genesis import canonical
from snapshot import snapshot

SCHEMA = 'eveos.dex.structural-measurement.v1'
MIN_NODES = 30
MAX_AST_NODES = 100000
SOURCE = {'source-candidate', 'source-fragment', 'script-candidate', 'git-hook'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def partition(row):
    if row['category'] in SOURCE:
        return 'source'
    if row['category'] == 'test-candidate':
        return 'test'
    return None


def definitions(text):
    """Nonoverlapping top-level definitions; no name or literal normalization."""
    tree = ast.parse(text, type_comments=True)
    return tree_definitions(tree,sum(1 for _ in ast.walk(tree)))


def tree_definitions(tree, count):
    if count > MAX_AST_NODES:
        raise OverflowError('AST budget exceeded')
    units = []
    for ordinal, node in enumerate(tree.body):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        size = sum(1 for _ in ast.walk(node))
        if size < MIN_NODES:
            continue
        units.append(dict(ordinal=ordinal, kind=type(node).__name__, startLine=min(
            [node.lineno]+[x.lineno for x in node.decorator_list]), endLine=node.end_lineno,
            astNodes=size, fingerprint=sha(ast.dump(node, include_attributes=False).encode('utf-8'))))
    return units


def advisory_shapes(tree, count):
    """Separate exact top-level shapes from three consecutive simple statements in one suite."""
    units = tree_definitions(tree, count)
    windows = []
    for owner in ast.walk(tree):
        for _, suite in ast.iter_fields(owner):
            if not isinstance(suite, list) or len(suite)<3 or not isinstance(suite[0], ast.stmt):
                continue
            prior = []
            for stmt in suite:
                if (not isinstance(stmt, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Raise,
                                          ast.Assert, ast.Expr, ast.Delete))
                        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))):
                    prior.clear()
                    continue
                prior.append([stmt,None,None])
                if len(prior)<3:
                    continue
                for member in prior:
                    if member[1] is None:
                        member[1] = sum(1 for _ in ast.walk(member[0]))
                size = sum(n for _,n,_ in prior)
                first = prior[0][0]
                if size>=MIN_NODES:
                    for member in prior:
                        if member[2] is None:
                            member[2] = sha(ast.dump(member[0]).encode())
                    windows.append(dict(line=first.lineno,column=first.col_offset,endLine=stmt.end_lineno,
                                        endColumn=stmt.end_col_offset,astNodes=size,
                                        fingerprint=sha(''.join(h for _,_,h in prior).encode())))
                prior.pop(0)
    return dict(definitions=units, pythonStatementWindows=windows)


def boolean_forwarder_comparison(left, right, owners):
    """Interpret only closed Boolean forwarding in an isolated, fixed import model.

    The supported state witness is an append to a privately initialized list.
    No application module is imported or executed by this evaluator.
    """
    def tree(raw):
        if len(raw)>4096:
            raise ValueError('Source exceeds the bounded model')
        node=ast.parse(raw)
        if sum(1 for _ in ast.walk(node))>128:
            raise ValueError('AST exceeds the bounded model')
        return node

    def forwarding(raw):
        node=tree(raw)
        binding=node.body[0]
        if not isinstance(binding,ast.ImportFrom) or binding.level or not binding.module:
            raise ValueError('Unresolved exact helper binding')
        name=binding.module
        if not name.isascii() or not name.isidentifier() or name not in owners:
            raise ValueError('Unresolved exact helper binding')
        expected=ast.parse(f'from {name} import normalize\n'
            'def quote(flag):\n'
            '    if type(flag) is not bool: raise TypeError\n'
            '    return normalize(flag)\n')
        if ast.dump(node)!=ast.dump(expected):
            raise ValueError('Wrapper is outside the closed model')
        helper=ast.dump(tree(owners[name]))
        pure='def normalize(flag):\n    return not flag\n'
        stateful='history=[]\ndef normalize(flag):\n    history.append(flag)\n    return not flag\n'
        if helper==ast.dump(ast.parse(pure)):
            return name,False
        if helper==ast.dump(ast.parse(stateful)):
            return name,True
        raise ValueError('Helper effects cannot be established')

    try:
        a,b=forwarding(left),forwarding(right)
    except (ValueError,IndexError,SyntaxError,RecursionError):
        return dict(state='UNKNOWN',reason='Exact helper closure or supported behavior is missing.')
    if a[1]!=b[1]:
        return dict(state='DISTINGUISHED',bindings=[a[0],b[0]],
                    counterexample=dict(argument=False,returns=[True,True],appends=[a[1],b[1]]))
    if a==b and not a[1]:
        return dict(state='EQUIVALENT_WITHIN_MODEL',bindings=[a[0],b[0]])
    return dict(state='UNKNOWN',reason='Different owners or effects are not qualified for equivalence.')

def retained_route_observation(repo, root, proofs, path, expected, old, new, obligations, commit, tree, parser):
    """Corroborate one declared retained path against exact source without executing it."""
    import json
    from types import SimpleNamespace
    from advisory_source import SourceInventory
    from cell_review import read_bounded, require, sha, unique_fields
    from snapshot import git

    matches=[p for p in proofs if p['path']==path]
    if not matches:
        return dict(state='UNKNOWN',reason='ROUTE_OBSERVATION_MISSING')
    require(len(matches)==1,'Retained route observation must have one exact proof')
    proof=matches[0]
    raw=read_bounded(root/proof['path'])
    require(sha(raw)==proof['sha256'],'Retained route observation digest differs')
    data=json.loads(raw,object_pairs_hook=unique_fields)
    fields={'schema','commit','tree','bindings','obligation','cases'}
    require(isinstance(data,dict) and data.keys()==fields
            and data['schema']=='eveos.dex.retained-route-observation.v1',
            'Retained route observation format differs')
    require(all(isinstance(data[key],str) and len(data[key]) in (40,64)
                and all(char in '0123456789abcdef' for char in data[key]) for key in ('commit','tree')),
            'Invalid retained route snapshot identity')
    current=(data['commit'],data['tree'])==(commit,tree)
    bindings=data['bindings']
    require(isinstance(bindings,dict) and bindings.keys()=={'predecessor','successor','consumer'},
            'Retained route needs three exact source roles')
    require(all(isinstance(b,dict) and b.keys()=={'path','revision','symbol'}
                and all(isinstance(value,str) for value in b.values()) for b in bindings.values()),
            'Invalid retained route source binding')
    before,after,caller=(bindings[key] for key in ('predecessor','successor','consumer'))
    require((before['path'],after['path'])==(old,new) and len({b['path'] for b in bindings.values()})==3,
            'Retained route roles differ from the declared supersession scope')
    obligation=data['obligation']
    require(isinstance(obligation,str) and obligation in obligations and
            obligations[obligation]['consumer']==caller['path'],'Retained route does not bind its claimed consumer')
    if any(expected.get(b['path'])!=b['revision'] for b in bindings.values()):
        return dict(state='UNKNOWN' if current else 'HISTORICAL_UNREVIEWED',
                    reason='ROUTE_SOURCE_REVISION_DIFFERS',evidence=proof)
    paths=[':(literal)'+b['path'] for b in bindings.values()]
    def source_objects(ref):
        raw=git(repo,'ls-tree','-r','-l','-z',ref,'--',*paths)
        return {name.decode():head.decode().split() for head,name in
                (row.split(b'\t',1) for row in raw.split(b'\0') if row)}
    if not current:
        git(repo,'merge-base','--is-ancestor',data['commit'],commit)
        require(git(repo,'rev-parse',data['commit']+'^{tree}').decode().strip()==data['tree'],
                'Retained route observation tree differs')
    historical=source_objects(data['commit'])
    objects=historical if current else source_objects(commit)
    if historical!=objects or any(path not in objects or objects[path][2]!=expected[path]
                                  for path in (b['path'] for b in bindings.values())):
        return dict(state='UNKNOWN',reason='ROUTE_SOURCE_OBJECT_DIFFERS',evidence=proof)
    if not parser:
        return dict(state='UNKNOWN',reason='PINNED_ROUTE_PARSER_REQUIRED',evidence=proof)
    if data['cases']!={'both':'delegated','successorMissing':'facade-empty','predecessorMissing':'caller-fallback'}:
        return dict(state='UNKNOWN',reason='ROUTE_CONTRAST_NOT_ESTABLISHED',evidence=proof)
    facts={}
    with SourceInventory(parser) as inventory:
        for role,b in bindings.items():
            path=b['path']
            mode,kind,oid,size=objects[path]
            if (mode not in ('100644','100755') or kind!='blob' or int(size)>256*1024 or not path.endswith('.js')):
                return dict(state='UNKNOWN',reason='ROUTE_SOURCE_UNSUPPORTED',evidence=proof)
            try: source=git(repo,'cat-file','blob',oid).decode('utf-8')
            except UnicodeDecodeError:
                return dict(state='UNKNOWN',reason='ROUTE_SOURCE_UNSUPPORTED',evidence=proof)
            inventory.observe(role,SimpleNamespace(path=path),{},source,())
            cell=inventory.cells[role]
            matches=[s for s in cell['symbols'] if s['name']==b['symbol']]
            if cell.get('symbolsOmitted') or len(matches)!=1:
                return dict(state='UNKNOWN',reason='ROUTE_DECLARATION_UNRESOLVED',evidence=proof)
            facts[role]=matches[0]
    def has_route(role,target,fallback):
        route=facts[role].get('ownerRoute',{})
        return (route.get('target'),route.get('fallback'))==(target,fallback)
    if (not facts['predecessor'].get('topLevelMember') or not facts['successor'].get('topLevelMember')
            or not has_route('predecessor',after['symbol'],'empty-array')
            or not has_route('consumer',before['symbol'],'distinct-call')):
        return dict(state='UNKNOWN',reason='WRITTEN_ROUTE_CONTRAST_NOT_CORROBORATED',evidence=proof)
    return dict(state='SOURCE_CORROBORATED',obligation=obligation,evidence=proof,
                observationCommit=data['commit'],sameSnapshot=current,
                reportedFixtureExecution='NOT_INDEPENDENTLY_REPLAYED',currentActivation='UNVERIFIED',
                consumerClosure='UNPROVEN',wholeClauseClosed=False)


def completion_signal_observation(cases, *, same_operation=False):
    """Interpret exact observed phases, not a guessed binding or a whole contract."""
    expected={'pending':(True,False),'completed':(True,True),'refused':(False,False),'failed':(True,False),'missing':(None,False)}
    if same_operation is not True or not isinstance(cases,dict):
        return dict(state='UNKNOWN',reason='Producer, consumer and postcondition must bind the same operation.')
    seen={}
    if not cases.keys()<=expected.keys():
        return dict(state='UNKNOWN',reason='An unrecognized observation phase cannot establish this completion contract.')
    for stage,values in expected.items():
        if stage not in cases:
            continue
        row=cases[stage]
        if (not isinstance(row,dict) or row.get('acknowledged',object()) is not values[0]
                or row.get('postcondition') is not values[1] or type(row.get('completionClaim')) is not bool):
            return dict(state='UNKNOWN',reason='A supplied phase does not bind the required observed outcome.')
        seen[stage]=row['completionClaim']
    for stage in ('pending','refused','failed','missing'):
        if seen.get(stage) is True:
            return dict(state='BOUNDED_DIVERGENCE',counterexample=stage,meaning='Completion was claimed before or without its postcondition.')
    if seen.keys()!=expected.keys():
        return dict(state='UNKNOWN',reason='Compatibility requires every exact control phase.')
    if not seen['completed']:
        return dict(state='UNKNOWN',reason='The completed positive control did not exercise the completion claim.')
    return dict(state='COMPATIBLE_WITHIN_OBSERVED_PHASES',wholeContractEstablished=False)


def canonical_json_representation(raw, name):
    """Recognize exact sorted compact JSON + LF + UTF-8 forms without importing code."""
    if len(raw)>1024*1024:
        return None
    try:
        tree=ast.parse(raw)
    except (SyntaxError, ValueError, RecursionError):
        return None
    targets=[node for node in tree.body
             if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and node.name==name]
    if len(targets)!=1 or not isinstance(targets[0],ast.FunctionDef):
        return None
    actual=targets[0]
    if actual.decorator_list or len(actual.args.args)!=1 or len(actual.body)!=1:
        return None
    if not any(isinstance(node,ast.Import) and any(a.name=='json' and a.asname is None for a in node.names)
               for node in tree.body):
        return None
    for statement in tree.body:
        if isinstance(statement,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            if statement.name=='json':
                return None
            continue
        for node in ast.walk(statement):
            if isinstance(node,ast.Name) and node.id=='json' and isinstance(node.ctx,(ast.Store,ast.Del)):
                return None
            if isinstance(node,ast.Attribute) and isinstance(node.value,ast.Name) and node.value.id=='json' \
                    and isinstance(node.ctx,(ast.Store,ast.Del)):
                return None
            if isinstance(node,(ast.Import,ast.ImportFrom)) and any(
                    (alias.asname or alias.name.split('.')[0])=='json'
                    and not (isinstance(node,ast.Import) and alias.name=='json' and alias.asname is None)
                    for alias in node.names):
                return None
    statement=actual.body[0]
    if not isinstance(statement,ast.Return) or not isinstance(statement.value,ast.Call):
        return None
    value=statement.value
    if not isinstance(value.func,ast.Attribute) or not isinstance(value.func.value,ast.BinOp):
        return None
    dumps=value.func.value.left
    if not isinstance(dumps,ast.Call) or any(k.arg is None for k in dumps.keywords):
        return None
    dumps.keywords.sort(key=lambda k:k.arg)
    param=actual.args.args[0].arg
    if param=='json' or not name.isascii() or not param.isascii() or not name.isidentifier() or not param.isidentifier():
        return None
    for escape in (True,False):
        for encoding in ('','"utf-8"'):
            reference=ast.parse(f'def {name}({param}):\n'
                f'    return (json.dumps({param},ensure_ascii={escape},separators=(",",":"),sort_keys=True)'
                f'+"\\n").encode({encoding})\n').body[0]
            if ast.dump(actual)==ast.dump(reference):
                return escape
    return None


def canonical_json_byte_contract(forms, domain, relationship):
    witness=None
    if None in forms or relationship=='unknown' or domain=='unknown':
        result='UNKNOWN'
    elif relationship=='separate-protocols':
        result='NO_SHARED_BYTE_CONTRACT'
    elif domain=='printable-ascii-json' or forms[0]==forms[1]:
        result='COMPATIBLE_IN_MODEL'
    else:
        result='BYTE_DIVERGENCE'
        value={'label':'\x7f' if domain=='ascii-json' else '\u00e9'}
        outputs=[(json.dumps(value,ensure_ascii=flag,separators=(',',':'),sort_keys=True)+'\n').encode()
                 for flag in forms]
        witness=dict(input=value,bytesHex=[raw.hex() for raw in outputs],sha256=[sha(raw) for raw in outputs])
    return dict(result=result,counterexample=witness)


def validate_rows(rows, entries, fingerprint):
    bypath = {r['path']:r for r in rows}
    if len(bypath)!=len(rows) or len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Duplicate observation identity or path')
    if set(bypath)!={e.path for e in entries}:
        raise ValueError('Observation coverage mismatch')
    for e in entries:
        r=bypath[e.path]
        if (r['revision'],r['mode'],r['evidenceFingerprint'])!=(e.oid,e.mode,fingerprint):
            raise ValueError('Observation revision/evidence mismatch')
        if r['qualification']!='NOT_QUALIFIED' or any(c['score'] is not None for c in r['clauses'].values()):
            raise ValueError('Unexpected prior qualification')
    return bypath


def measure(root, rows, prior, *, ref='HEAD'):
    commit,tree,entries=snapshot(root,ref)
    if (commit,tree,len(entries))!=(prior['commit'],prior['tree'],prior['records']):
        raise ValueError('Snapshot mismatch')
    bypath=validate_rows(rows,entries,prior['evidenceFingerprint'])
    profiles={}; exact=defaultdict(list); structural=defaultdict(list); used=0
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1')
    with subprocess.Popen(['git','-C',str(root),'cat-file','--batch'],env=env,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        try:
            for e in entries:
                r=bypath[e.path]; lane=partition(r); reason=read_reason(e,r)
                p=dict(id=r['id'],path=e.path,revision=e.oid,mode=e.mode,category=r['category'],
                       partition=lane,exactObjectState='NOT_APPLICABLE',pythonState='NOT_APPLICABLE',units=[])
                profiles[r['id']]=p
                if not lane:continue
                if reason or r['coverage']!='candidate-analysis':
                    p.update(exactObjectState='NOT_MEASURED',pythonState='NOT_MEASURED',limitation=reason or r['coverage']);continue
                if not e.size:
                    p.update(exactObjectState='EMPTY_NOT_MEASURED',pythonState='EMPTY_NOT_MEASURED');continue
                p['exactObjectState']='MEASURED';exact[(lane,e.oid)].append(r['id'])
                if PurePosixPath(e.path).suffix.lower()!='.py':continue
                if used+e.size>BUDGET:
                    p['pythonState']='BYTE_BUDGET';continue
                proc.stdin.write(e.oid.encode('ascii')+b'\n');proc.stdin.flush()
                if proc.stdout.readline().decode('ascii').split()!=[e.oid,'blob',str(e.size)]:raise ValueError('Git blob header mismatch')
                data=proc.stdout.read(e.size)
                if len(data)!=e.size or proc.stdout.read(1)!=b'\n':raise ValueError('Truncated Git blob')
                used+=len(data)
                try:
                    if b'\0' in data:raise UnicodeError('Binary content')
                    units=definitions(data.decode('utf-8-sig'))
                except (UnicodeError,SyntaxError,ValueError,RecursionError,OverflowError):
                    p['pythonState']='PARSE_OR_BUDGET_UNAVAILABLE';continue
                p.update(pythonState='MEASURED' if units else 'NO_ELIGIBLE_DEFINITIONS',units=units)
                for u in units:structural[(lane,u['fingerprint'])].append((r['id'],u['ordinal']))
            proc.stdin.close()
            if proc.wait():raise ValueError('Git reader failed')
        except BaseException:
            proc.kill();raise
    groups=[]; matched=defaultdict(set); exact_ids=set()
    for (lane,key),ids in sorted(exact.items()):
        if len(ids)>1:
            groups.append(dict(kind='exact-object',partition=lane,key=key,ids=sorted(ids)));exact_ids.update(ids)
    for (lane,key),members in sorted(structural.items()):
        if len({i for i,_ in members})<2:continue
        groups.append(dict(kind='python-exact-ast',partition=lane,key=key,
                           members=[dict(id=i,ordinal=o) for i,o in sorted(members)]))
        for i,o in members:matched[i].add(o)
    analyzer=sha(canonical(dict(policy=SCHEMA,python=list(sys.version_info[:3]),minNodes=MIN_NODES,
        files={n:sha(Path(__file__).with_name(n).read_bytes()) for n in ('structural_measurement.py','awareness.py','snapshot.py','ledger_genesis.py')})))
    fingerprint=sha(canonical(dict(analyzer=analyzer,prior=prior['evidenceFingerprint'],tree=tree,
        observations=sha(b''.join(canonical(r) for r in rows)))))
    for i,p in profiles.items():
        count=len(p['units']);hits=len(matched[i]);p.update(evidenceFingerprint=fingerprint,
            exactObjectPeer=(i in exact_ids) if p['exactObjectState']=='MEASURED' else None,
            eligiblePythonDefinitions=count,matchedPythonDefinitions=hits,
            structuralOverlapPercent=round(100*hits/count,4) if count else None,
            redundancyScore=None,freshnessScore=None,outdatedScore=None,qualification='NOT_QUALIFIED')
    records=sorted(profiles.values(),key=lambda r:r['id'])
    summary=dict(schema=SCHEMA,status='DEX04B_STRUCTURAL_MEASUREMENT_PASS',commit=commit,tree=tree,
        records=len(records),priorEvidenceFingerprint=prior['evidenceFingerprint'],evidenceFingerprint=fingerprint,
        analyzerFingerprint=analyzer,pythonVersion=list(sys.version_info[:3]),bytesRead=used,
        exactObjectStates=dict(Counter(p['exactObjectState'] for p in records)),
        pythonStates=dict(Counter(p['pythonState'] for p in records)),
        groups=dict(Counter(g['kind'] for g in groups)),exactObjectPeerCells=len(exact_ids),
        structuralPeerCells=sum(bool(v) for v in matched.values()),eligiblePythonDefinitions=sum(p['eligiblePythonDefinitions'] for p in records),
        matchedPythonDefinitions=sum(p['matchedPythonDefinitions'] for p in records),
        semanticCompleteness='UNPROVEN',healthScore=None,healthScoresIssued=0,qualification='NOT_QUALIFIED')
    return records,groups,summary


def run(repo, observations, summary, out):
    raw=observations.read_bytes();prior=json.loads(summary.read_bytes())
    if sha(raw)!=prior['artifactHashes']['observations.jsonl'] or prior['schema']!='eveos.dex.assessment-observations.v1':
        raise ValueError('Prior observations hash/schema mismatch')
    rows=[json.loads(x) for x in raw.splitlines()]
    records,groups,report=measure(repo,rows,prior)
    payload={'measurements.jsonl':b''.join(canonical(r) for r in records),'clone-groups.json':canonical(groups)}
    report.update(inputHashes={'observations.jsonl':sha(raw),'summary.json':sha(summary.read_bytes())},
                  artifactHashes={n:sha(b) for n,b in payload.items()})
    out.mkdir(parents=True,exist_ok=False)
    for n,b in payload.items():(out/n).write_bytes(b)
    (out/'summary.json').write_bytes(canonical(report))
    print(report['status'],json.dumps(report,sort_keys=True));return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','observations','summary','out'):parser.add_argument('--'+n,type=Path,required=True)
    a=parser.parse_args();run(a.repo,a.observations,a.summary,a.out)
