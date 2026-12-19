"""Written unittest assertion operands and conservative expected exception bindings."""
import ast
from collections import defaultdict
import re


def exception_identity(tree, name, line):
    """Classify a written expectation, never its runtime value or exception origin."""
    import builtins
    from relationships import python_binding_obscured

    local, dot, attr = name.partition('.')
    imports = [(node, alias.name) for node in tree.body
               if isinstance(node,(ast.Import,ast.ImportFrom))
               for alias in node.names if (alias.asname or alias.name.split('.')[0]) == local]
    if len(imports)>1:
        return 'UNKNOWN'
    origin, symbol = imports[0] if imports else (None,local)
    if python_binding_obscured(tree,local,origin):
        return 'UNKNOWN'
    if origin:
        if origin.lineno >= line or any(isinstance(n,ast.Name) and n.id==local and n.lineno<=origin.lineno
                                         for n in ast.walk(tree)):
            return 'UNKNOWN'
        if dot:
            if not isinstance(origin,ast.Import) or symbol!='builtins':
                return 'UNKNOWN'
            symbol = attr
        elif not isinstance(origin,ast.ImportFrom) or origin.level:
            return 'UNKNOWN'
        elif origin.module=='subprocess' and symbol==name=='CalledProcessError':
            return 'SPECIFIC'
        elif origin.module!='builtins':
            return 'UNKNOWN'
    elif dot:
        return 'UNKNOWN'
    if any((isinstance(n,ast.Attribute) and n.attr==symbol and not isinstance(n.ctx,ast.Load))
           or (isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ('setattr','delattr')
               and len(n.args)>1 and isinstance(n.args[1],ast.Constant) and n.args[1].value==symbol)
           for n in ast.walk(tree)):
        return 'UNKNOWN'
    if symbol in ('BaseException','Exception'):
        return 'BROAD'
    cls = vars(builtins).get(symbol)
    if not isinstance(cls, type) or not issubclass(cls, BaseException):
        return 'UNKNOWN'
    return 'SPECIFIC'


def exception_spelling(expr):
    if isinstance(expr,ast.Name):
        return expr.id
    if isinstance(expr,ast.Attribute) and isinstance(expr.value,ast.Name):
        return expr.value.id+'.'+expr.attr
    return None


def written_rejection_operand(stmt):
    """A written unittest rejection around one direct call or one named callable."""
    if isinstance(stmt,ast.With) and len(stmt.items)==1 and 1<=len(stmt.body)<=2:
        item,=stmt.items
        if item.optional_vars is not None:
            return None
        ctx=item.context_expr
        if len(stmt.body)==2:
            assign=stmt.body[0]
            if not (isinstance(assign,ast.Assign) and len(assign.targets)==1
                    and isinstance(assign.targets[0],ast.Name) and isinstance(assign.value,(ast.Name,ast.Constant))):
                return None
        body=stmt.body[-1]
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
    if len(ctx.args)<count or not (name:=exception_spelling(ctx.args[0])):
        return None
    if form=='context':
        if len(ctx.args)!=count or ctx.keywords:
            return None
    else:
        reserved={None,'self','expected_exception'}|({'expected_regex'} if count==2 else set())
        if (len(ctx.args)<=count or not isinstance(target:=ctx.args[count],ast.Name)
                or any(kw.arg in reserved for kw in ctx.keywords)):
            return None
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


def written_literal_result_projection(stmt):
    """Bind an actual operand to the direct call result selected by literal keys."""
    if not isinstance(stmt, ast.Expr) or not isinstance(check:=stmt.value, ast.Call) or not check.args:
        return None
    if (not isinstance(func:=check.func, ast.Attribute) or not isinstance(func.value, ast.Name)
            or func.value.id!='self' or not func.attr.startswith('assert')):
        return None
    actual, keys = check.args[0], []
    while isinstance(actual, ast.Subscript):
        key = actual.slice
        if (len(keys)==4 or not isinstance(key, ast.Constant)
                or type(key.value) not in (str,int) or len(repr(key.value))>42):
            return None
        keys.append(repr(key.value))
        actual = actual.value
    if keys and isinstance(actual, ast.Call) and isinstance(actual.func, ast.Name):
        return actual, 'literal return path'+''.join(f'[{key}]' for key in reversed(keys))
    return None


def fixture_written_anchors(raw, profiles=None):
    """Recognize different assertions through the same pinned sibling loader."""
    from relationships import explicit_unittest_methods, python_binding_obscured

    if len(raw)>65536:
        return ()
    try:
        body=ast.parse(raw)
    except (SyntaxError,ValueError,RecursionError):
        return ()
    loader = ast.parse("""
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fixture_runner', HERE / 'run.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
""").body
    bindings={
        'importlib':[n for n in body.body if isinstance(n,ast.Import)
                     and any(alias.name=='importlib.util' and not alias.asname for alias in n.names)],
        'Path':[n for n in body.body if isinstance(n,ast.ImportFrom) and n.module=='pathlib' and not n.level
                and any(alias.name=='Path' and not alias.asname for alias in n.names)],
    }
    if any(len(nodes)!=1 or python_binding_obscured(body,name,allowed=nodes[0]) for name,nodes in bindings.items()):
        return ()
    if any(isinstance(n,ast.Attribute) and isinstance(n.ctx,(ast.Store,ast.Del))
           and ast.unparse(n) in ('r.plan','importlib.util') for n in ast.walk(body)):
        return ()
    expected=list(map(ast.dump,loader))
    statements=list(map(ast.dump,body.body))
    if (sum(statements[i:i+len(expected)]==expected for i in range(len(statements)))!=1
            or python_binding_obscured(body,'len')
            or any(sum(isinstance(n,ast.Name) and n.id==name and isinstance(n.ctx,(ast.Store,ast.Del))
                       for n in ast.walk(body))!=1 for name in ('HERE','spec','r'))):
        return ()
    def dump(items):
        return tuple(ast.dump(item) for item in items)

    def ordered_operands(statements):
        match statements:
            case [ast.Expr(value=ast.Call(args=[ast.ListComp(generators=[ast.comprehension(target=ast.Name(id=var))]),ast.List()],keywords=[]))]:
                if not isinstance(profiles,dict) or len(profiles)>128: return None
                for profile,members in profiles.items():
                    if (type(profile) is not str or len(profile)>128 or type(members) is not list or not 0<len(members)<=128
                            or any(type(x) is not str or not 0<len(x)<=128 for x in members) or len(set(members))!=len(members)):
                        continue
                    expected=ast.parse(f"self.assertEqual([{var}['id'] for {var} in r.plan(self.data,self.ids,{profile!r})],{members!r})").body
                    if dump(statements)==dump(expected): return 'ordered-profile',(profile,tuple(members))
            case [ast.Assign(value=ast.Subscript(slice=ast.Constant(value=profile))),ast.Assign(value=ast.Constant(value=member)),_,_,_] if type(profile) is type(member) is str:
                members=(profiles or {}).get(profile)
                if not isinstance(members,list) or member not in members or len(members)>128: return None
                expected=ast.parse(f'''
expected = self.data['profiles'][{profile!r}]
overlap = {member!r}
self.assertIn(overlap, expected)
actual = r.plan(self.data, self.ids, {profile!r}, [overlap])
self.assertEqual([row['id'] for row in actual], expected)
''').body
                if dump(statements)==dump(expected): return 'ordered-overlap',(profile,member)
        return None
    recognized=set(explicit_unittest_methods(raw))
    facts=[]
    setup=dump(ast.parse("def setUp(self): self.data,self.ids=r.catalog()").body)
    for group in body.body:
        if not isinstance(group,ast.ClassDef):
            continue
        owned_setup=[n for n in group.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name=='setUp']
        for method in group.body:
            if not isinstance(method,ast.FunctionDef) or (group.name,method.name,method.lineno) not in recognized:
                continue
            if dump(owned_setup)==setup and (ordered:=ordered_operands(method.body)):
                facts.append((ordered[0],group.name,method.name,method.body[-1].lineno,ordered[1]))
            if len(method.body)!=1:
                continue
            expr=method.body[0]
            if not isinstance(expr,ast.Expr) or not isinstance(call:=expr.value,ast.Call):
                continue
            if ast.unparse(call.func)!='self.assertEqual' or call.keywords or len(call.args)!=2:
                continue
            counted,n=call.args
            if (isinstance(counted,ast.Call) and ast.unparse(counted.func)=='len' and not counted.keywords
                    and len(counted.args)==1 and isinstance(inner:=counted.args[0],ast.Call)
                    and ast.unparse(inner.func)=='r.plan' and type(getattr(n,'value',None)) is int and n.value>=0):
                facts.append(('cardinality',group.name,method.name,expr.lineno,n.value))
    return tuple(facts) if len(facts)<=8 else ()


def fixture_cardinality_anchors(raw):
    return tuple(row[1:] for row in fixture_written_anchors(raw) if row[0]=='cardinality')


def sealed_unittest_names(log, suite, expected):
    """Read one complete verbose unittest block; never infer assertion effectiveness."""
    if not 1<=len(expected)<=128 or len(set(expected))!=len(expected):
        return ()
    label=rb' \(' + re.escape(suite.encode('ascii')) + rb'\) \.\.\. '
    prefix=rb'(test_[A-Za-z0-9_]+)' + label
    lines=log.splitlines()
    names,indices=[],[]
    for i,line in enumerate(lines):
        if hit:=re.fullmatch(prefix+rb'(.*)',line):
            if hit[2]!=b'ok':
                return ()
            indices.append(i)
            names.append(hit[1].decode('ascii'))
    if not names or len(names)!=len(expected) or set(names)!=set(expected):
        return ()
    if indices!=list(range(indices[0],indices[0]+len(indices))):
        return ()
    tail=lines[indices[-1]+1:indices[-1]+6]
    if (len(tail)!=5 or tail[0] or not re.fullmatch(rb'-{70}',tail[1])
            or not re.fullmatch(fr'Ran {len(names)} tests? in [0-9]+[.][0-9]+s'.encode(),tail[2])
            or tail[3] or tail[4]!=b'OK'):
        return ()
    return tuple(names)


def sealed_unittest_summary(log):
    matches = re.findall(rb'(?m)^-{70}\r?\nRan ([1-9][0-9]{0,3}) tests? in [0-9]+[.][0-9]+s\r?\n\r?\n([^\r\n]+)\r?$', log)
    if len(matches) != 1:
        return None
    total, status = matches[0]
    if not re.fullmatch(rb'OK(?: \((?:skipped=[1-9][0-9]{0,3}(?:, expected failures=[1-9][0-9]{0,3})?|expected failures=[1-9][0-9]{0,3})\))?', status):
        return None
    counts = {key.strip(): value for key,value in re.findall(rb'([a-z ]+)=([0-9]+)', status)}
    return int(total), int(counts.get(b'skipped',0)), int(counts.get(b'expected failures',0))
def catalog_guardrail_cases(repo, head, report_path, guard):
    """Keep optional case attribution separate from the valid engineering receipt."""
    from subprocess import CalledProcessError
    try:
        return _catalog_guardrail_cases(repo, head, report_path, guard)
    except (OSError, ValueError, SyntaxError, CalledProcessError, KeyError, TypeError, RecursionError):
        # Missing, malformed or unsupported optional artifacts convey no case evidence.
        return None


def _catalog_guardrail_cases(repo,head,report_path,guard):
    return (_guardrail_named_cases(repo,head,report_path,guard) or {}).get('fixtureCatalogCases')

def guardrail_named_cases(repo,head,report_path,guard):
    from subprocess import CalledProcessError
    try:
        return _guardrail_named_cases(repo,head,report_path,guard) or {}
    except (OSError, ValueError, SyntaxError, CalledProcessError, KeyError, TypeError, RecursionError):
        return {}
GUARDRAIL_TEST_SUITES=(
    ('fixtureCatalogCases','RECORDED_CATALOG_TEST_CASES_ONLY','test:fixture-catalog','CatalogTests',
     'tools/fixtures/test_catalog.py',('tools/fixtures/run.py','tools/fixtures/fixture_catalog_reader.py','tools/fixtures/catalog.json')),
    ('contextAwarenessCases','RECORDED_CONTEXT_AWARENESS_TEST_CASES_ONLY','test:context-awareness','AwarenessTests',
     'tools/fixtures/test_context_awareness.py',('tools/fixtures/context_awareness.py','tools/fixtures/context_inventory.py')),
)


def _guardrail_named_cases(repo, head, report_path, guard):
    from subprocess import CalledProcessError
    from cell_review import read_bounded, sha
    script='test:guardrails:shared'
    commands=({'logicalArgv':[npm,'run','--silent',script]} for npm in ('npm','npm.cmd'))
    if (guard.get('gate')!='guardrails' or guard.get('status')!='PASS' or guard.get('execution')!='executed'
            or type(guard.get('exitCode')) is not int or guard['exitCode']!=0
            or guard.get('qualificationNpmScript')!=script
            or guard.get('commandEvidence') not in commands):
        return None
    root=repo.resolve()
    log=report_path.absolute().with_name('guardrails.log')
    if (report_path.name!='report.json' or log.parent.parent!=root/'data/runtime/smoke-results/timed-qualification'
            or not log.parent.name.startswith('affected-') or not log.is_file()
            or not isinstance(guard.get('log'),str)
            or guard['log'].replace('\\','/')!=log.relative_to(root).as_posix()):
        return None
    raw=read_bounded(log)
    if sha(raw)!=guard.get('logSha256'):
        return None
    from named_case_evidence import optional_repository_index_audit
    result=optional_repository_index_audit(root,head,guard,raw)
    for field,scope,task,suite,entry,owners in GUARDRAIL_TEST_SUITES:
        try:
            record=_sealed_guardrail_suite(root,head,guard,script,raw,scope,task,suite,entry,owners)
        except (OSError, ValueError, SyntaxError, CalledProcessError, KeyError, TypeError, RecursionError):
            continue
        if record:
            result[field]=record
    return result or None


def _sealed_guardrail_suite(root,head,guard,script,raw,scope,task,suite_name,entry,owners):
    import json
    from pathlib import Path
    from cell_review import read_bounded, sha, unique_fields
    from snapshot import git
    direct=(entry,'package.json',*owners,'tools/qualification/eveos_timed_qualification_execution.py')
    objects,modes={},{}
    for row in filter(None,git(root,'ls-tree','-z',head,'--',*direct).split(b'\0')):
        meta,name=row.decode('ascii').split('\t',1)
        mode,kind,oid=meta.split()
        if mode not in ('100644','100755') or kind!='blob' or name in objects:
            return None
        objects[name],modes[name]=oid,mode
    if objects.keys()!=set(direct):
        return None
    package=json.loads(git(root,'cat-file','blob',objects['package.json']),object_pairs_hook=unique_fields)['scripts']
    if (not isinstance(package,dict) or not isinstance(package.get(script),str)
            or package[script].split(' && ').count('npm run --silent '+task)!=1
            or package.get(task)!='python -B '+entry):
        return None
    source=git(root,'cat-file','blob',objects[entry])
    ast_source=ast.parse(source)
    suite=[node for node in ast_source.body if isinstance(node,ast.ClassDef)
           and node.name==suite_name and not node.decorator_list and not node.keywords
           and len(node.bases)==1 and ast.unparse(node.bases[0])=='unittest.TestCase']
    if len(suite)!=1:
        return None
    expected=[node.name for node in suite[0].body if isinstance(node,ast.FunctionDef)
              and node.name.startswith('test_') and not node.decorator_list]
    names=sealed_unittest_names(raw,'__main__.'+suite_name,expected)
    if not names:
        return None
    interpreter=Path(__file__).resolve().parent
    evaluator={f'tools/dex/{name}':sha(read_bounded(interpreter/name).replace(b'\r\n',b'\n'))
               for name in ('unittest_observations.py','qualification_evidence.py')}
    return dict(scope=scope,entry=entry,caseNames=list(names),suite=suite_name,
                directInputs=objects,directInputModes=modes,evaluatorSourceSha256=evaluator,logSha256=guard['logSha256'],
                assertionSensitivity=False,
                fixtureOutcomeCoverage=False,wholeClauseCarried=False)

def named_fixture_engineering_gates(view):
    """Read named evidence from the existing advisory section, not root metadata."""
    return view.summary.get('advisory',{}).get('nativeQualification',{}).get('affectedEngineeringGates',())


def named_fixture_case_continuity(earlier, current):
    """Compare reported test identities without carrying execution or sensitivity."""
    def input_objects(view):
        graph=getattr(view,'graph',None)
        nodes=graph.get('nodes') if isinstance(graph,dict) else None
        return {n['path']:(n.get('oid'),n.get('mode')) for n in nodes} if isinstance(nodes,list) else None

    def records(view):
        gates=named_fixture_engineering_gates(view)
        if not gates or (objects:=input_objects(view)) is None:
            return {}
        scoped=defaultdict(list)
        for gate in gates:
            for field in ('fixtureCatalogCases','contextAwarenessCases'):
                row=gate.get(field)
                if (not isinstance(row,dict) or row.get('scope') not in ('RECORDED_CATALOG_TEST_CASES_ONLY','RECORDED_CONTEXT_AWARENESS_TEST_CASES_ONLY')
                        or (gate.get('commit'),gate.get('tree'))!=(view.commit,view.tree)):
                    continue
                if (any(not isinstance(row.get(k),str) or not row[k] for k in ('entry','suite'))
                        or not isinstance(row.get('caseNames'),list)
                        or not 0<len(row['caseNames'])<=128
                        or any(not isinstance(name,str) for name in row['caseNames'])
                        or len(set(row['caseNames']))!=len(row['caseNames'])
                        or not isinstance(row.get('directInputs'),dict)
                        or row['entry'] not in row['directInputs']
                        or any(not isinstance(k,str) or not isinstance(v,str) or objects.get(k,(None,None))[0]!=v or not re.fullmatch('[a-f0-9]{40}',v)
                               for k,v in row['directInputs'].items())):
                    continue
                modes=row.get('directInputModes')
                if modes is not None and (not isinstance(modes,dict) or modes.keys()!=row['directInputs'].keys()
                        or any(mode not in ('100644','100755') or objects[path][1]!=mode for path,mode in modes.items())):
                    continue
                scoped[row['entry'],row['suite']].append(row)
        return scoped

    old,new=records(earlier),records(current)
    if not old and not new:
        return []
    current_objects=input_objects(current)
    changes=[]
    for entry,suite in sorted(old.keys()|new.keys()):
        prior,after=old.get((entry,suite),[]),new.get((entry,suite),[])
        old_names={name for row in prior for name in row['caseNames']}
        new_names={name for row in after for name in row['caseNames']}
        changed,unverified,mode_unknown=set(),set(),set()
        for row in prior:
            for path,oid in row['directInputs'].items():
                if current_objects is None:
                    unverified.add(path)
                    mode_unknown.add(path)
                    continue
                if path not in current_objects:
                    changed.add(path)
                    continue
                new_oid,new_mode=current_objects[path]
                old_mode=(row.get('directInputModes') or {}).get(path)
                if new_oid is not None and new_oid!=oid or old_mode and new_mode and old_mode!=new_mode:
                    changed.add(path)
                if new_oid is None:
                    unverified.add(path)
                if not old_mode or not new_mode:
                    mode_unknown.add(path)
        def evaluators(rows):
            found=set()
            for row in rows:
                e=row.get('evaluatorSourceSha256')
                if not isinstance(e,dict) or not e or any(not isinstance(k,str) or not isinstance(v,str)
                        or not re.fullmatch('[a-f0-9]{64}',v) for k,v in e.items()):
                    return set()
                found.add(tuple(sorted(e.items())))
            return found
        a,b=evaluators(prior),evaluators(after)
        both=bool(a and b)
        changes.append(dict(entry=entry,suite=suite,
            state='FRESH_AND_PRIOR' if prior and after else 'FRESH_ONLY' if after else 'HISTORICAL_ONLY',
            changedDirectInputs=sorted(changed),unverifiedDirectInputs=sorted(unverified),
            unverifiedDirectInputModes=sorted(mode_unknown),
            previouslyObservedCases=len(old_names),currentlyObservedCases=len(new_names),
            addedNames=sorted(new_names-old_names) if prior and after else [],
            removedNames=sorted(old_names-new_names) if prior and after else [],
            evaluatorComparison='SAME' if both and a==b else 'CHANGED' if both else 'UNESTABLISHED',
            executionCarried=False,assertionSensitivityCarried=False,wholeClauseCarried=False))
    return changes
