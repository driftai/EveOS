"""Read-only capability and direct-statement evidence from the native Git scan."""
import ast
import json
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys

from cell_review import canonical, require, sha
from flow_evidence import python_tree_sites
from js_measurement import EXTENSIONS, PARSER_SHA, SENSOR
from review_pack_measurement import StatementUnits
from structural_measurement import advisory_shapes

SYMBOL = re.compile(r'[A-Za-z_$][\w$.]{0,139}',re.ASCII)
API_ROUTE = re.compile(r"""(["'])(/api/[a-zA-Z0-9][a-zA-Z0-9_./-]{0,150})\1""")
HEADING = re.compile(r'^ {0,3}#{1,6}\s+([^\r\n]{1,150})$')
SECRET_PATTERN = re.compile(r'AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16}|[0-9a-f]{40,}',re.I)
MAX_SYMBOLS = 256
MAX_LITERALS = 96
DEPRECATION = re.compile(r'^\s*(?:(?:/\*+|\*|//)\s*@deprecated\b|@(?:warnings\.)?deprecated\b)',re.I)


def written_row_projection(owner_raw, raw, module, symbol, caller):
    """Recognize one literal row projection, not return schema or runtime semantics."""
    from relationships import python_binding_obscured
    if max(len(raw),len(owner_raw))>262144 or '.' in caller:
        return None
    try:
        tree=ast.parse(raw)
        owner_defs=ast.parse(owner_raw).body
    except (SyntaxError,ValueError,RecursionError):
        return None
    funcs=[x for x in tree.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))
           and x.name==caller and not x.decorator_list]
    if len(funcs)!=1:
        return None
    fn=funcs[0]
    if sum(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==symbol
           for node in owner_defs)!=1:
        return None
    names=[(node,alias.asname or symbol) for node in tree.body
           if isinstance(node,ast.ImportFrom) and node.level==0 and node.module==module and node.lineno<fn.lineno
           for alias in node.names if alias.name==symbol]
    if len(names)!=1 or python_binding_obscured(tree,names[0][1],names[0][0]):
        return None
    local=names[0][1]
    suites=[fn.body]
    owners=[]
    while suites:
        suite=suites.pop()
        for stmt in suite:
            if isinstance(stmt,ast.If):
                suites.extend((stmt.body,stmt.orelse))
            if (isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Name)
                    and isinstance(stmt.value,ast.Call) and isinstance(stmt.value.func,ast.Name) and stmt.value.func.id==local):
                owners.append((suite,stmt))
    if len(owners)!=1:
        return None
    suite,owner=owners[0]
    result=owner.targets[0]
    # Ignore only the established target; every other Python binding still matters.
    owner.targets=[]
    if python_binding_obscured(fn,result.id):
        return None
    if any(isinstance(x,(ast.Global,ast.Nonlocal)) and result.id in x.names for x in ast.walk(fn)):
        return None
    uses=[x for x in ast.walk(fn) if isinstance(x,ast.Name) and x.id==result.id]
    if len(uses)!=1 or not isinstance(uses[0].ctx,ast.Load):
        return None
    for stmt in suite[suite.index(owner)+1:]:
        if not isinstance(stmt,(ast.Assign,ast.Return)):
            continue
        value=stmt.value
        if not isinstance(value,(ast.ListComp,ast.SetComp)) or len(value.generators)!=1:
            continue
        gen=value.generators[0]
        if (gen.ifs or gen.is_async or not isinstance(gen.target,ast.Name)
                or gen.target.id==result.id):
            continue
        def literal_index(node, base):
            return (node.slice.value if isinstance(node,ast.Subscript)
                    and isinstance(node.ctx,ast.Load) and node.value is base
                    and isinstance(node.slice,ast.Constant) and type(node.slice.value) is str else None)
        group=literal_index(gen.iter,uses[0])
        leaf=value.elt
        base=leaf.value if isinstance(leaf,ast.Subscript) else None
        field=(literal_index(leaf,base) if isinstance(base,ast.Name)
               and isinstance(base.ctx,ast.Load) and base.id==gen.target.id else None)
        if group is not None and field is not None:
            from pathlib import Path
            return dict(state='WRITTEN_LITERAL_ROW_PROJECTION',keys=[group,field],
                        callLine=owner.value.lineno,projectionLine=value.lineno,
                        evaluatorInputs={name:sha(Path(__file__).with_name(name).read_bytes())
                                         for name in ('advisory_source.py','relationships.py')},
                        runtimeBindingEstablished=False,semanticCompatibilityEstablished=False)
    return None

def written_json_decoder_policy(raw, callable_name):
    """Describe one explicitly spelled json.loads call, never execute a decoder."""
    if len(raw)>262144:
        return None
    try:
        tree=ast.parse(raw)
    except (SyntaxError,ValueError,RecursionError):
        return None
    if not any(isinstance(node,ast.Import) and any(alias.name=='json' and alias.asname is None
               for alias in node.names) for node in tree.body):
        return None
    funcs=[node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
           and node.name==callable_name and not node.decorator_list]
    if len(funcs)!=1:
        return None
    pending=list(funcs[0].body)
    sites=[]
    while pending:
        node=pending.pop()
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):
            continue
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
                and isinstance(node.func.value,ast.Name) and node.func.value.id=='json' and node.func.attr=='loads'):
            sites.append(node)
        pending.extend(ast.iter_child_nodes(node))
    if (len(sites)!=1 or len(sites[0].args)!=1 or isinstance(sites[0].args[0],ast.Starred)
            or any(keyword.arg is None for keyword in sites[0].keywords)):
        return None
    site=sites[0]
    hooks=[keyword.value for keyword in site.keywords if keyword.arg=='object_pairs_hook']
    if not hooks:
        return dict(line=site.lineno,mode='NO_EXPLICIT_PAIRS_HOOK')
    if len(hooks)==1 and isinstance(hooks[0],ast.Name):
        return dict(line=site.lineno,mode='NAMED_PAIRS_HOOK',symbol=hooks[0].id)
    return None


def written_json_decoder_comparison(left, left_name, right, right_name):
    modes=[written_json_decoder_policy(left,left_name),written_json_decoder_policy(right,right_name)]
    state=('UNKNOWN' if None in modes else
           'DIFFERENT_WRITTEN_HOOK_MODES' if modes[0]['mode']!=modes[1]['mode'] else 'SAME_WRITTEN_HOOK_MODE')
    return dict(state=state,consumer=modes[0],owner=modes[1],
                effectiveDecoderPolicyEstablished=False,wholeClauseClosed=False)


def python_shape(text):
    try:
        tree = ast.parse(text,type_comments=True)
    except (SyntaxError, ValueError, RecursionError):
        return None,0,[],0
    symbols = []
    count=omitted=0
    for node in ast.walk(tree):
        count+=1
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            if len(symbols)<MAX_SYMBOLS:
                symbols.append(dict(name=node.name,line=node.lineno,kind=type(node).__name__))
            else:
                omitted+=1
    return tree,count,symbols,omitted


def textual_facets(text, suffix):
    routes = []
    for match in API_ROUTE.finditer(text):
        value = match[2]
        if not SECRET_PATTERN.search(value):
            routes.append(value)
    routes = sorted(set(routes))
    headings = []
    if suffix=='.md':
        # Headings are lexical lookup hints, including examples. The document
        # link analyzer separately checks its narrower destination population.
        headings = [match[1].strip() for line in text.splitlines() if (match:=HEADING.fullmatch(line))
                    and not SECRET_PATTERN.search(match[1])]
    return routes[:MAX_LITERALS],headings[:MAX_LITERALS],max(0,len(routes)-MAX_LITERALS)+max(0,len(headings)-MAX_LITERALS)


def summary_flow(measured):
    return dict(state=measured['state'],language=measured['language'],eligible=measured['sites'],
                directlyUnreachable=measured['provenUnreachableSites'],limitation=measured['limitation'])


def written_python_function(source, name, *, direct_method=False):
    """Return one exact written function or method, with no import of its source or execution."""
    from flow_evidence import written_function_span
    if len(source)>262144 or not isinstance(name,str) or not SYMBOL.fullmatch(name):
        return None
    if '.' in name and not direct_method:
        return None
    if span:=written_function_span(source,name):
        start,end=span
        return ''.join(source.splitlines(keepends=True)[start-1:end])
    return None

def historical_python_contrast(current, historical, name, healthy_sha, defective_sha):
    """Verify the source portions of a function-only contrast; never certify effects."""
    healthy=written_python_function(current,name,direct_method=True)
    defective=written_python_function(historical,name,direct_method=True)
    if not healthy or not defective or healthy==defective:
        return None
    if (sha(healthy.encode()),sha(defective.encode()))!=(healthy_sha,defective_sha):
        return None
    return dict(function=name,healthyFunctionSha256=healthy_sha,defectiveFunctionSha256=defective_sha,
                comparisonSurface='EXACT_WRITTEN_FUNCTIONS',executionEstablished=False,independentEffectRequired=True)
def written_unittest_assertion(source, test_name, line, text, *, context_operand=None):
    """Bind one literal unittest assertion to a unique written class and method."""
    from relationships import python_binding_obscured
    if (len(source)>262144 or type(line) is not int or not isinstance(text,str)
            or not re.fullmatch(r'[A-Za-z_]\w*\.test_[A-Za-z0-9_]+',test_name,re.ASCII)):
        return None
    lines=source.splitlines()
    if not 1<=line<=len(lines) or lines[line-1].strip()!=text:
        return None
    try:
        tree=ast.parse(source)
    except (ValueError,SyntaxError,RecursionError):
        return None
    cls,member=test_name.split('.')
    classes=[x for x in tree.body if isinstance(x,ast.ClassDef) and x.name==cls]
    if len(classes)!=1 or classes[0].decorator_list: return None
    methods=[x for x in classes[0].body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef)) and x.name==member]
    if len(methods)!=1 or methods[0].decorator_list: return None
    method=methods[0]
    if not method.args.args or method.args.args[0].arg!='self': return None
    if python_binding_obscured(method,'self',parameter=method.args.args[0]): return None
    pending=list(method.body)
    sites=[]
    while pending:
        node=pending.pop()
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):continue
        if context_operand is not None and getattr(node,'lineno',None)==line and (context:=context_operand(node)):
            sites.append((context[2] if len(context)==3 else f'assertRaises({context[1]})',node.end_lineno))
        elif isinstance(node,ast.Assert) and node.lineno==line:
            sites.append(('assert',node.end_lineno))
        elif isinstance(node,ast.Expr) and node.lineno==line and isinstance(node.value,ast.Call):
            call=node.value.func
            if (isinstance(call,ast.Attribute) and isinstance(call.value,ast.Name) and call.value.id=='self'
                    and re.fullmatch(r'assert[A-Z][A-Za-z0-9]+',call.attr)):
                sites.append((call.attr,node.end_lineno))
        pending.extend(ast.iter_child_nodes(node))
    if len(sites)==1:
        return dict(test=test_name,line=line,endLine=sites[0][1],assertion=sites[0][0],
                    writtenAnchorOnly=True)

def bind_written_node_children(facts, rows, roles):
    """Project a written child to its tracked row without inheriting execution."""
    from collections import defaultdict
    by_path={r['path']:r for r in rows.values() if r.get('mode') in ('100644','100755')}
    direct=defaultdict(list)
    for role in roles:
        root=rows.get(role['targetId'])
        if (root is not None and root['revision']==role['targetRevision']
                and role['kind']=='EXPLICIT_NPM_REGISTRATION' and role['runtime']=='node'):
            direct[root['id']].append({key:role[key] for key in ('script','manifestRevision','fingerprint')})
    evidence=defaultdict(list)
    for parent_id,observed in facts.items():
        parent=rows.get(parent_id)
        if parent is None:
            continue
        for hit in observed.get('writtenNodeChildLaunches',()):
            child=by_path.get(hit['path'])
            if (child is None or child['id']==parent_id or parent.get('mode') not in ('100644','100755')
                    or PurePosixPath(child['path']).parent!=PurePosixPath(parent['path']).parent):
                continue
            evidence[child['id']].append(dict(
                parent={key:parent[key] for key in ('id','path','revision')},childRevision=child['revision'],
                caller=hit['caller'],line=hit['line'],writtenScope=hit['scope'],
                parentRegistration=sorted(direct[parent_id],key=lambda r:r['fingerprint']),
                childRegistrationEstablished=False,executionEstablished=False,testEffectiveness='UNKNOWN'))
    return {cid:sorted(items,key=lambda x:(x['parent']['path'],x['line'])) for cid,items in evidence.items()}

def written_delegation_rechecks(prior, current, *, role_recheck=None, lifecycle=None):
    """Reopen known leads after parent source or verified path transitions."""
    def source(row):
        return (row['path'],row['revision'],row.get('mode')) if row else None
    for cid,old_child in prior.items():
        child=current.get(cid)
        if child is None:
            continue
        reasons=set()
        for hit in old_child.get('advisory',{}).get('writtenDelegatedUse',{}).get('leads',()):
            parent=hit['parent']; pid=parent['id']
            old_parent=prior.get(pid)
            if (hit.get('writtenScope')!='DIRECT_WITHIN_FUNCTION_BODY' or hit.get('executionEstablished') is not False
                    or hit['childRevision']!=old_child['revision'] or old_parent is None
                    or (parent['path'],parent['revision'])!=source(old_parent)[:2]):
                continue
            if source(old_parent)!=source(current.get(pid)):
                reasons.add('historical-written-delegation-parent-recheck')
            else:
                if (history:=set((lifecycle or {}).get(pid,()))) and ('move' in history or {'retire','restore'}<=history):
                    reasons.add('historical-written-delegation-parent-lifecycle-recheck')
                if role_recheck and hit.get('parentRegistration'):
                    if reason:=role_recheck(parent,hit['parentRegistration']): reasons.add(reason)
        if reasons:
            yield cid,child['path'],tuple(sorted(reasons))

def compare_written_delegations(before, after, *, lifecycle=None):
    from role_obligations import recorded_registration_roles, written_delegation_role_recheck
    roles=written_delegation_role_recheck(lambda:recorded_registration_roles(before),
                                        lambda:recorded_registration_roles(after))
    return written_delegation_rechecks(before.rows,after.rows,role_recheck=roles,lifecycle=lifecycle)

def include_written_delegation_impact(impact, predecessor, graph, roles, *, lifecycle=None):
    """Surface endpoint leads without feeding them back into graph propagation or gate routing."""
    from role_obligations import recorded_registration_roles, written_delegation_role_recheck
    from advisory_health import merge_review_reassessments
    current={n['id']:dict(n,revision=n['oid']) for n in graph['nodes']}
    compare_roles=written_delegation_role_recheck(lambda:recorded_registration_roles(predecessor),lambda:roles)
    changes=list(written_delegation_rechecks(predecessor.rows,current,role_recheck=compare_roles,lifecycle=lifecycle))
    if not changes:
        return impact
    return dict(impact,completeness='UNPROVEN',candidates=merge_review_reassessments(impact['candidates'],changes,exact_reasons=True),
                reviewSubsystems=sorted(set(impact['reviewSubsystems'])|{current[c]['subsystem'] for c,_,_ in changes}))

class SourceInventory:
    def __init__(self, parser, retained_ids=()):
        self.parser = parser
        self.retained_ids = frozenset(retained_ids)
        self.cells = {}
        self.measurements = {}
        self.worker = None
        self.instrument = dict(python=list(sys.version_info[:3]),acornSha256=None,node=None)

    def __enter__(self):
        if self.parser is not None:
            require(sha(self.parser.read_bytes())==PARSER_SHA,'Advisory parser hash mismatch')
            env = {key:value for key,value in os.environ.items() if key.upper() not in ('NODE_OPTIONS','NODE_PATH')}
            self.instrument.update(acornSha256=PARSER_SHA,node=subprocess.check_output(
                ['node','--version'],env=env,timeout=10).decode('ascii').strip())
            self.worker = subprocess.Popen(['node',str(SENSOR),str(self.parser.resolve()),PARSER_SHA],
                                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env)
        return self

    def __exit__(self, exc_type, *_):
        if self.worker is not None:
            try:
                if exc_type is not None:
                    self.worker.kill()
                else:
                    self.worker.stdin.close()
                code = self.worker.wait(timeout=15)
                if exc_type is None:
                    require(code==0,'Advisory JavaScript parser failed')
            finally:
                if self.worker.poll() is None:
                    self.worker.kill()
                    self.worker.wait()
                self.worker.stdin.close()
                self.worker.stdout.close()

    def javascript(self,text,suffix):
        if self.worker is None:
            return dict(state='PARSE_NOT_REQUESTED',units=[])
        self.worker.stdin.write(canonical(dict(source=text,extension=suffix,inventory=True)))
        self.worker.stdin.flush()
        raw = self.worker.stdout.readline()
        require(bool(raw),'Missing advisory JavaScript parser response')
        return json.loads(raw)

    def observe(self,cid,entry,_profile,text,roles):
        suffix=PurePosixPath(entry.path).suffix.lower()
        routes,headings,omitted=textual_facets(text,suffix)
        facts=dict(symbols=[],protocolTags=[],apiLiterals=routes,headings=headings,literalsOmitted=omitted,
                   deprecationLines=[] if suffix in EXTENSIONS else
                       [index for index,line in enumerate(text.splitlines(),1) if DEPRECATION.match(line)][:32],
                   roles=[dict(family=family,operation=operation,key=sha(key.encode('utf-8')))
                          for family,operation,key in sorted(roles)],
                   statements=None,definitions=[])
        if suffix in EXTENSIONS:
            response=self.javascript(text,suffix)
            facts.update(symbols=response.get('symbols',[]),
                         deprecationLines=response.get('deprecationLines',[]),
                         symbolsOmitted=response.get('symbolsOmitted',0),
                         definitionState=response['state'])
            facts['definitions']=response['units']
            facts['writtenNodeChildLaunches']=[dict(caller=w['caller'],line=w['line'],scope=w['scope'],
                path=PurePosixPath(entry.path).with_name(w['leaf']).as_posix(),executionEstablished=False)
                for w in response.get('writtenNodeChildLaunches',[]) if SYMBOL.fullmatch(w['caller'])
                and not SECRET_PATTERN.search(w['caller']+' '+w['leaf'])]
            if entry.path.startswith(('tools/smoke/','tests/')):
                facts['writtenOrderPreconditionLeads']=response.get('writtenOrderPreconditionLeads',[])
            facts['storageWrites']=response.get('storageWrites',[])
            facts['storageWritesOmitted']=response.get('storageWritesOmitted',0)
            facts['globalBooleanSignals']=response.get('globalBooleanSignals',[])
            facts['globalBooleanSignalsOmitted']=response.get('globalBooleanSignalsOmitted',0)
            facts['protocolTags']=[tag for tag in response.get('protocolTags',[]) if not SECRET_PATTERN.search(tag['name'])]
            facts['literalsOmitted']+=int(response.get('protocolTagsOmitted',False))
            flow=response.get('flow')
            if flow is not None:
                self.record_flow(cid,'javascript',flow,facts)
        elif suffix=='.py':
            tree,count,facts['symbols'],facts['symbolsOmitted']=python_shape(text)
            self.record_flow(cid,'python',python_tree_sites(tree,count,include_units=True),facts)
            facts['definitionState']='PARSE_OR_BUDGET_UNAVAILABLE'
            if facts['statements']['state'] in ('MEASURED','NO_ELIGIBLE_SITES'):
                try:
                    facts.update(advisory_shapes(tree,count))
                except (SyntaxError,ValueError,RecursionError,OverflowError):
                    pass
                else:
                    facts['definitionState']='MEASURED' if facts['definitions'] else 'NO_ELIGIBLE_DEFINITIONS'
        facts['symbols']=[row for row in facts['symbols'] if SYMBOL.fullmatch(row['name'])
                          and not SECRET_PATTERN.search(row['name'])]
        for symbol in facts['symbols']:
            route=symbol.get('ownerRoute')
            if route and (not SYMBOL.fullmatch(route['target']) or SECRET_PATTERN.search(route['target'])):
                del symbol['ownerRoute']
        for definition in facts['definitions']:
            if definition.get('symbol') and (not SYMBOL.fullmatch(definition['symbol'])
                                             or SECRET_PATTERN.search(definition['symbol'])):
                del definition['symbol']
        self.cells[cid]=facts

    def record_flow(self,cid,language,report,facts):
        measured=StatementUnits._report(language,report)
        facts['statements']=summary_flow(measured)
        if cid in self.retained_ids:
            self.measurements[cid]=dict(measurement=measured)
def retain_retired_producer_scopes(view, current, verified):
    from collections import defaultdict
    from advisory import cohort_hint_key, has_cohort_evidence, historical_cohort_sources
    prior = view.summary.get('historicalCohortContinuity',{}).get('retiredProducerScopes',())
    key = lambda row:(row['cell'],row['clause'],row['scopeKey'])
    results = {key(row):row for row in prior}
    children = defaultdict(list)
    for cid,row in current.items():
        if 'birth' in verified.get(cid,()):
            for parent in row.get('parents',()):
                children[parent].append(cid)
    for cid,kinds in verified.items():
        if 'retire' not in kinds or cid in current or cid not in view.rows:
            continue
        for kind,clause in view.rows[cid]['clauses'].items():
            for hint in historical_cohort_sources(clause):
                if (hint.get('disposition')=='UNRESOLVED' and has_cohort_evidence(hint)) or any(hint.get('pendingChanges',{}).values()):
                    row = dict(cell=cid,clause=kind,scopeKey=cohort_hint_key(hint),sourceCommit=hint.get('sourceCommit',view.commit),
                               sourceScorecardSha256=hint.get('sourceScorecardSha256',view.scorecard_sha256),
                               derivedCandidates=sorted(children[cid]),state='HISTORICAL_RETIRED_PRODUCER_SCOPE',assessmentCarried=False)
                    if row['scopeKey']: results.setdefault(key(row),row)
    return [results[item] for item in sorted(results)]
