"""Conservative direct-suite control-flow evidence; not a deletion or health verdict."""
import argparse
import ast
from collections import Counter
import json
import os
import re
from pathlib import Path, PurePosixPath
import subprocess
import sys
import warnings
from awareness import read_reason, BUDGET
from snapshot import snapshot
from clause_evidence import canonical, sha, require, read_bundle, KEYS
from js_measurement import PARSER_SHA, EXTENSIONS

SCHEMA = 'eveos.dex.direct-flow.v1'
TERMINATORS = (ast.Return, ast.Raise, ast.Break, ast.Continue)
EXCLUDED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal, ast.Pass)
LANES = {'source-candidate','source-fragment','script-candidate','git-hook','test-candidate'}
MAX_NODES = 100000


def written_function_span(source, name):
    """One undecorated written function or direct class method; no runtime binding."""
    parts=name.split('.')
    if not 1<=len(parts)<=2:
        return None
    try:
        body=ast.parse(source).body
    except (ValueError,SyntaxError,RecursionError):
        return None
    if len(parts)==2:
        owners=[node for node in body if isinstance(node,ast.ClassDef) and node.name==parts[0]]
        if len(owners)!=1 or owners[0].decorator_list:
            return None
        body=owners[0].body
    matches=[node for node in body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==parts[-1]]
    if len(matches)!=1 or matches[0].decorator_list:
        return None
    return matches[0].lineno,matches[0].end_lineno


def written_rejection_operand(stmt):
    """A written unittest rejection around one direct call or one named callable."""
    if isinstance(stmt,ast.With) and len(stmt.items)==1 and len(stmt.body)==1:
        item,=stmt.items
        if item.optional_vars is not None:
            return None
        ctx=item.context_expr
        body,=stmt.body
        if not isinstance(body,ast.Expr) or not isinstance(body.value,ast.Call):
            return None
        target,form=body.value,'context'
    elif isinstance(stmt,ast.Expr):
        ctx=stmt.value
        target,form=None,'callable'
    else:
        return None
    if (not isinstance(ctx,ast.Call) or not isinstance(ctx.func,ast.Attribute)
            or not isinstance(ctx.func.value,ast.Name) or ctx.func.value.id!='self'
            or ctx.func.attr not in {'assertRaises','assertRaisesRegex'}):
        return None
    count=2 if ctx.func.attr=='assertRaisesRegex' else 1
    if (len(ctx.args)<count or not isinstance(ctx.args[0],ast.Name)
            or ctx.args[0].id in {'BaseException','Exception'}):
        return None
    if form=='context':
        if len(ctx.args)!=count or ctx.keywords:
            return None
    else:
        reserved={None,'self','expected_exception'}|({'expected_regex'} if count==2 else set())
        if (len(ctx.args)<=count or not isinstance(target:=ctx.args[count],ast.Name)
                or any(kw.arg in reserved for kw in ctx.keywords)):
            return None
    name=ctx.args[0].id
    if ctx.func.attr=='assertRaisesRegex':
        pattern=ctx.args[1]
        if not isinstance(pattern,ast.Constant) or not isinstance(pattern.value,str) or not 0<len(pattern.value)<=160:
            return None
        try:
            re.compile(pattern.value)
        except (re.error,OverflowError,RecursionError):
            return None
        label=f'assertRaisesRegex({name}, {pattern.value!r})'
    else:
        label=f'assertRaises({name})'
    return target,name,label if form=='context' else f'{label} callable'


def written_local_result_operands(tree, cases):
    """Bind an adjacent local assignment to an assertion's literal actual operand."""
    from collections import defaultdict

    operands=defaultdict(list)
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef):
            continue
        for method in cls.body:
            if not isinstance(method,ast.FunctionDef) or f'{cls.name}.{method.name}' not in cases:
                continue
            external={name for node in ast.walk(method) if isinstance(node,(ast.Global,ast.Nonlocal))
                      for name in node.names}
            for assign,assertion in zip(method.body,method.body[1:]):
                if (not isinstance(assign,ast.Assign) or len(assign.targets)!=1
                        or not isinstance(target:=assign.targets[0],ast.Name) or target.id in external
                        or not isinstance(call:=assign.value,ast.Call) or not isinstance(assertion,ast.Expr)
                        or not isinstance(check:=assertion.value,ast.Call) or not check.args):
                    continue
                actual=check.args[0]
                if isinstance(actual,ast.Name) and actual.id==target.id:
                    selector='whole binding'
                elif (isinstance(actual,ast.Subscript) and isinstance(actual.value,ast.Name)
                        and actual.value.id==target.id and isinstance(actual.slice,ast.Constant)
                        and type(key:=actual.slice.value) in (str,int) and len(repr(key))<=42):
                    selector=f'literal field {key!r}'
                else:
                    continue
                operands[call.lineno,call.col_offset].append((assertion.lineno,None,f'local {selector}'))
    return operands


def written_reexports(owner_raw, path, exact, sizes, read):
    """Resolve a single unaliased sibling import on demand, without executing it."""
    import ast
    import copy
    from functools import lru_cache
    from pathlib import PurePosixPath
    from advisory_source import written_python_function
    from relationships import python_binding_obscured, resolve

    try:
        tree=ast.parse(owner_raw.decode('utf-8-sig'))
    except (ValueError,SyntaxError,UnicodeError,RecursionError):
        return lambda name: None
    path=PurePosixPath(path)
    siblings={}
    for node in tree.body:
        if (isinstance(node,ast.ImportFrom) and not node.level and node.module
                and node.module.isidentifier() and node.module!=path.stem):
            for alias in node.names:
                if alias.asname is None and alias.name!='*':
                    siblings[alias.name]=node
    sources={}

    @lru_cache(maxsize=64)
    def lookup(name):
        node=siblings.get(name)
        if (node is None or any(a.name=='*' for a in node.names)
                or sum((a.asname or a.name)==name for a in node.names)!=1
                or python_binding_obscured(tree,name,node)):
            return None
        target=str(path.with_name(node.module+'.py'))
        if (resolve(exact,str(path),node.module)!=[target]
                or exact[target].get('mode') not in ('100644','100755')
                or sizes.get(target,262145)>262144):
            return None
        if target not in sources:
            if len(sources)>=8:
                return None
            raw=read(exact[target]['oid'])
            try:
                text=raw.decode('utf-8-sig')
                module=ast.parse(text)
            except (ValueError,SyntaxError,UnicodeError,RecursionError):
                return None
            sources[target]=text,module
        text,module=sources[target]
        if not written_python_function(text,name):
            return None
        # Ignore only the selected definition's own binding, never other stores.
        definition=next(n for n in module.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
        remaining=ast.Module(body=[n for n in module.body if n is not definition],type_ignores=[])
        body=copy.copy(definition)
        body.name=''
        if python_binding_obscured(remaining,name) or python_binding_obscured(body,name):
            return None
        return target,node.lineno,definition.lineno

    return lookup


def written_target_assertions(owner_raw, test_raw, module, *, reexport=None):
    """Attribute only an exact written actual operand, never execution or sensitivity."""
    import ast
    from advisory_source import written_python_function, written_unittest_assertion
    from relationships import explicit_python_calls, explicit_unittest_methods, python_binding_obscured
    if max(len(owner_raw),len(test_raw))>262144:
        return ()
    try:
        owner=owner_raw.decode('utf-8-sig')
        source=test_raw.decode('utf-8-sig')
        body=ast.parse(source)
    except (ValueError,SyntaxError,UnicodeError,RecursionError):
        return ()
    checks={'assertEqual','assertNotEqual','assertTrue','assertFalse','assertIsNone','assertIsNotNone',
            'assertIn','assertNotIn','assertIs','assertIsNot'}
    protected_checks=checks|{'assertRaises','assertRaisesRegex'}
    materializers={name for name in ('list','tuple') if not python_binding_obscured(body,name)}
    cases={f'{cls}.{name}' for cls,name,_ in explicit_unittest_methods(test_raw)}
    lines=source.splitlines()
    operands=written_local_result_operands(body,cases)
    for node in ast.walk(body):
        if (isinstance(node,ast.Attribute) and node.attr in protected_checks and isinstance(node.ctx,(ast.Store,ast.Del))
                or isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name in protected_checks
                or isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in {'setattr','delattr'}
                and len(node.args)>=2 and isinstance(node.args[1],ast.Constant) and isinstance(node.args[1].value,str)
                and node.args[1].value in protected_checks):
            return ()
        if rejection:=written_rejection_operand(node):
            call,_,label=rejection
            operands[call.lineno,call.col_offset].append((node.lineno,label,None))
        elif isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and node.value.args:
            value=node.value.args[0]
            materializer=None
            if (isinstance(value,ast.Call) and isinstance(value.func,ast.Name) and value.func.id in materializers
                    and not value.keywords and len(value.args)==1 and isinstance(value.args[0],ast.Call)):
                materializer,value=value.func.id,value.args[0]
            if isinstance(value,ast.Call):
                operands[value.lineno,value.col_offset].append((node.lineno,None,materializer))
    facts=([],[],[],[])
    for test,symbol,call_line,column,import_line in explicit_python_calls(test_raw,module,class_methods=True,
                                                                        expression_sites=True,with_site=True,context_operand=written_rejection_operand):
        sites=operands[call_line,column]
        if test not in cases or len(sites)!=1:
            continue
        (line,rejection,materializer),=sites
        context=written_rejection_operand if rejection else None
        proof=written_unittest_assertion(source,test,line,lines[line-1].strip(),context_operand=context)
        assertion=proof['assertion'] if proof else None
        if (assertion in checks or rejection and assertion==rejection) and (
                written_python_function(owner,symbol) or reexport and reexport(symbol)):
            group=facts[3 if materializer and materializer.startswith('local ') else 2 if materializer else bool(rejection)]
            if len(group)<8:
                group.append((test,symbol,line,f'{assertion} via {materializer}' if materializer else assertion,import_line,call_line,column))
            if all(len(group)==8 for group in facts):
                break
    return tuple(item for group in facts for item in group)


def entry_expression(stmt):
    # Source spans for evaluations that establish entry into their statement.
    # A first protected statement also proves entry into its own try suite.
    if isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name):
        # The RHS is evaluated before storing to this name, even when evaluation raises.
        return stmt.value
    if isinstance(stmt, (ast.If, ast.While)):
        test = stmt.test
        # Boolean evaluation starts in the first operand. The compiler can
        # branch directly on that operand, without a range on the operator.
        while True:
            if isinstance(test,ast.BoolOp):
                test = test.values[0]
            elif isinstance(test,ast.UnaryOp) and isinstance(test.op,ast.Not):
                test = test.operand
            else:
                return test
    if isinstance(stmt, (ast.For, ast.AsyncFor)):
        return stmt.iter
    if isinstance(stmt, (ast.With, ast.AsyncWith)):
        return stmt.items[0].context_expr
    if isinstance(stmt, ast.Match):
        return stmt.subject
    if isinstance(stmt, ast.Return):
        return stmt.value
    if isinstance(stmt, ast.Try):
        return stmt.body[0]
    return None


def python_sites(source, *, include_units=False):
    try:
        tree = ast.parse(source, type_comments=True)
        count = sum(1 for _ in ast.walk(tree))
    except (SyntaxError, ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
        return dict(state='PARSE_OR_BUDGET_UNAVAILABLE',sites=0,witnesses=[])
    return python_tree_sites(tree,count,include_units=include_units)


def python_tree_sites(tree, count, *, include_units=False):
    # This path is for an AST and count computed together from the same source.
    try:
        if count > MAX_NODES:
            raise OverflowError('AST budget')
        # ast.parse alone accepts some illegal break/return/nonlocal locations.
        # Compile for syntax/scope validity only; never execute the result.
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', SyntaxWarning)
            compile(tree, '<dex-static>', 'exec', dont_inherit=True)
        witnesses = []; sites = 0; units = []
        for node in ast.walk(tree):
            for _, suite in ast.iter_fields(node):
                if not isinstance(suite, list) or not suite or not all(isinstance(s, ast.stmt) for s in suite):
                    continue
                terminator = None
                for stmt in suite:
                    if isinstance(stmt, EXCLUDED) or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)):
                        continue
                    sites += 1
                    if include_units or terminator is not None:
                        position = dict(line=stmt.lineno, column=stmt.col_offset, endLine=stmt.end_lineno,
                                        endColumn=stmt.end_col_offset, kind=type(stmt).__name__)
                        if include_units:
                            expr = entry_expression(stmt)
                            span = [expr.lineno,expr.col_offset,expr.end_lineno,expr.end_col_offset] if expr is not None else None
                            units.append(dict(position,entryExpression=span) if span else position)
                    if terminator is not None:
                        witnesses.append(dict(**position, terminatorLine=terminator.lineno,
                                              terminatorKind=type(terminator).__name__))
                    elif isinstance(stmt, TERMINATORS):
                        terminator = stmt
        def source_order(unit):
            return unit['line'],unit['column'],unit['endLine'],unit['endColumn']
        result = dict(state='MEASURED' if sites else 'NO_ELIGIBLE_SITES',sites=sites,witnesses=sorted(witnesses,key=source_order))
        if include_units:
            result['units'] = sorted(units,key=source_order)
        return result
    except (SyntaxError, ValueError, TypeError, RecursionError, OverflowError, UnicodeError):
        return dict(state='PARSE_OR_BUDGET_UNAVAILABLE',sites=0,witnesses=[])


def bounded(result):
    """One-sided proof: absence of a witness proves nothing about reachability."""
    state, total, hits = result['state'], result['sites'], result['witnesses']
    require(state in {'MEASURED','NO_ELIGIBLE_SITES','PARSE_OR_BUDGET_UNAVAILABLE','NOT_APPLICABLE','NOT_MEASURED'}, 'Invalid sensor state')
    require(type(total) is int and 0 <= len(hits) <= total and (total > 0)==(state=='MEASURED'), 'Invalid site count')
    require(len({canonical(w) for w in hits})==len(hits), 'Duplicate witness')
    require(all(type(w['line']) is int and type(w['terminatorLine']) is int and 1 <= w['terminatorLine'] <= w['line'] for w in hits), 'Invalid witness position')
    # Fractions are authoritative; decimal bounds use outward rounding.
    lower_dead = (1000000*len(hits)//total)/10000 if total else None
    return dict(state=state, scope='direct-suite-statement-sites', sites=total,
        provenUnreachableSites=len(hits), unknownSites=total-len(hits), provenReachableSites=0,
        minimumUnreachablePercent=lower_dead,
        possibleReachabilityPercent=[0, round(100-lower_dead,4)] if total else None,
        witnesses=hits, removableCodeConfirmed=False)


def empty(state):
    return dict(state=state,sites=0,witnesses=[])


def validate(prior, progress, clause_summary, clause_rows, entries):
    require((prior['commit'],prior['tree'],prior['records'])==(clause_summary['commit'],clause_summary['tree'],clause_summary['records']), 'Snapshot chain mismatch')
    require(prior['priorEvidenceFingerprint']==clause_summary['evidenceFingerprint'], 'Prior chain mismatch')
    bypath={r['path']:r for r in clause_rows}; byid={r['id']:r for r in progress}
    require(len(bypath)==len(clause_rows)==len(byid)==len(progress)==len(entries)==prior['records'], 'Inventory count mismatch')
    require(set(bypath)=={e.path for e in entries} and len({r['id'] for r in clause_rows})==len(bypath), 'Inventory identity mismatch')
    for e in entries:
        r=bypath[e.path]; p=byid.get(r['id'])
        require(p is not None and all(r[k]==p[k] for k in KEYS) and r['revision']==e.oid and r['mode']==e.mode, 'Identity/revision mismatch')
        require(sha(canonical(r['evidence']))==r['evidenceFingerprint']==p['cellEvidence'] and r['evidence']['snapshot']==prior['tree'] and r['evidence']['revision']==e.oid, 'Evidence mismatch')
        require(r['qualification']==p['qualification']=='NOT_QUALIFIED' and p['healthScore'] is None and p['redundancyScore'] is None and all(c['score'] is None for c in r['clauses'].values()), 'Unexpected qualification')
    return bypath


def measure(repo, prior, progress, clause_summary, clause_rows, parser, *, node='node', ref='HEAD'):
    require(sha(parser.read_bytes())==PARSER_SHA, 'Parser hash mismatch')
    commit,tree,entries=snapshot(repo,ref)
    require((commit,tree)==(prior['commit'],prior['tree']), 'Git snapshot mismatch')
    bypath=validate(prior,progress,clause_summary,clause_rows,entries)
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_') and k.upper() not in ('NODE_OPTIONS','NODE_PATH')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1')
    node_version=subprocess.check_output([node,'--version'],env=env).decode('ascii').strip()
    sensor=Path(__file__).with_name('flow_sensor.cjs')
    analyzer=sha(canonical(dict(schema=SCHEMA,python=list(sys.version_info[:3]),node=node_version,parser=PARSER_SHA,
        files={n:sha(Path(__file__).with_name(n).read_bytes()) for n in ('flow_evidence.py','flow_sensor.cjs','snapshot.py','awareness.py','clause_evidence.py','js_measurement.py')})))
    records=[]; used=0
    with subprocess.Popen(['git','-C',str(repo),'cat-file','--batch'],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as blobs, \
         subprocess.Popen([node,str(sensor),str(parser.resolve()),PARSER_SHA],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as worker:
        try:
            for e in entries:
                r=bypath[e.path]; ext=PurePosixPath(e.path).suffix.lower()
                lang='python' if ext=='.py' else 'javascript' if ext in EXTENSIONS else None
                result=empty('NOT_APPLICABLE'); limitation=None
                if lang and r['category'] in LANES:
                    limitation=read_reason(e,r)
                    if not limitation and used+e.size>BUDGET: limitation='aggregate-byte-budget'
                    if limitation: result=empty('NOT_MEASURED')
                    else:
                        blobs.stdin.write(e.oid.encode('ascii')+b'\n');blobs.stdin.flush()
                        require(blobs.stdout.readline().decode('ascii').split()==[e.oid,'blob',str(e.size)], 'Git object header mismatch')
                        data=blobs.stdout.read(e.size)
                        require(len(data)==e.size and blobs.stdout.read(1)==b'\n', 'Truncated Git object')
                        used+=len(data)
                        try:
                            if b'\0' in data: raise UnicodeError('Binary')
                            source=data.decode('utf-8-sig')
                        except UnicodeError: result=empty('NOT_MEASURED');limitation='nontext'
                        else:
                            if lang=='python': result=python_sites(source)
                            else:
                                worker.stdin.write(canonical(dict(source=source,extension=ext)));worker.stdin.flush()
                                result=json.loads(worker.stdout.readline())
                evidence=bounded(result)
                record=dict(**{k:r[k] for k in KEYS},language=lang,partition=r['partition'],flow=evidence,limitation=limitation,
                    priorCellEvidence=r['evidenceFingerprint'],analyzerFingerprint=analyzer,snapshot=tree,
                    healthScore=None,deadCodeScore=None,qualification='NOT_QUALIFIED')
                record['evidenceFingerprint']=sha(canonical(record));records.append(record)
            blobs.stdin.close();worker.stdin.close()
            require(blobs.wait()==0 and worker.wait()==0, 'Reader/parser failed')
        except BaseException:
            for p in (blobs,worker):
                if p.poll() is None:p.kill()
            raise
    records.sort(key=lambda r:r['id'])
    return records,dict(schema=SCHEMA,status='DEX04F_DIRECT_FLOW_PASS',commit=commit,tree=tree,records=len(records),
        analyzerFingerprint=analyzer,priorEvidenceFingerprint=prior['evidenceFingerprint'],parserSha256=PARSER_SHA,
        pythonVersion=list(sys.version_info[:3]),nodeVersion=node_version,bytesRead=used,
        states=dict(Counter(r['flow']['state'] for r in records)),
        populations={lane:{lang:dict(cells=sum(r['flow']['state']=='MEASURED' for r in records if r['partition']==lane and r['language']==lang),
                sites=sum(r['flow']['sites'] for r in records if r['partition']==lane and r['language']==lang),
                unreachable=sum(r['flow']['provenUnreachableSites'] for r in records if r['partition']==lane and r['language']==lang))
                for lang in ('python','javascript')} for lane in ('source','test')},
        witnessCells=sum(bool(r['flow']['witnesses']) for r in records),healthScore=None,healthScoresIssued=0,qualification='NOT_QUALIFIED')


def run(repo, prior_path, clause_path, parser, out):
    prior,_,progress=read_bundle(prior_path,'assessment/','cell-review-progress.jsonl','eveos.dex.review-workbench.v1')
    clause,_,rows=read_bundle(clause_path,'assessment/','clause-evidence.jsonl','eveos.dex.clause-evidence.v1')
    records,summary=measure(repo,prior,progress,clause,rows,parser)
    queue=[dict(id=r['id'],path=r['path'],revision=r['revision'],language=r['language'],partition=r['partition'],
        evidenceFingerprint=r['evidenceFingerprint'],flow=r['flow']) for r in records if r['flow']['witnesses']]
    files={'flow-evidence.jsonl':b''.join(canonical(r) for r in records),'unreachable-review.json':canonical(queue)}
    summary['artifactHashes']={n:sha(b) for n,b in files.items()};summary['evidenceFingerprint']=sha(canonical(summary))
    out.mkdir(parents=True,exist_ok=False)
    for n,b in files.items():(out/n).write_bytes(b)
    (out/'summary.json').write_bytes(canonical(summary));print(summary['status'],json.dumps(summary,sort_keys=True));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','prior','clause','parser','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.repo,a.prior,a.clause,a.parser,a.out)
