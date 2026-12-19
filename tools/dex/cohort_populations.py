"""Construct exact cohort populations and preserve their remaining semantic boundaries."""
import ast
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path, PurePosixPath
from cell_review import ARTIFACT_NAME, canonical, require, sha, unique_fields
from documentation_observations import observations as documentation_observations
from cell_review_policy import ROUTE_DATA_EXCLUSION, documented_exclusion_population, excludes_executable_scope, registered_route_premises
from js_measurement import EXTENSIONS
from review_pack_measurement import ANALYZER_FILES, MAX_UNITS, measure_review_scopes
from snapshot import batch_blobs, git
from markdown_reference_evidence import attach_boot_guide
POLICY = 'tools/dex/cohort_populations.py'
STATEMENTS = 'direct-suite-statement-sites'
EXECUTED_FILE = 'registered-file-execution-witness'
DOC_LINKS = 'literal-relative-markdown-file-destination'
FIXTURE_ROUTES = 'storage-fixture-route-bindings'
BROWSER_CASES = 'registered-storage-browser-cases'
STRUCTURE = 'first-party-physical-line-limit'
STRUCTURAL_CONTRACTS = 'first-party-size-and-structure-contracts'
ASSET_DECLARATION = 'registered-literal-asset-declaration'
ASSET_CLAUSES = frozenset({'categorization','structural-hygiene','dead-file','contract-divergence',
                          'dup-code','fragmentation','outdated-code','test-vitality','documentation-vitality'})
SEMANTIC = 'artifact-contract-subjects'
UNESTABLISHED = 'unestablished-population'
INVENTORY = 'tools/fixtures/storage/store-scripts.json'
ROUTE_POLICY = 'tools/fixtures/storage/eveos_storage_fixture_inputs.py'
ROUTE_CONSUMER = 'tools/fixtures/storage/server.py'
BROWSER_RUNNER = 'tools/fixtures/storage/browser.cjs'
BROWSER_CONTRACTS = 'tools/fixtures/storage/browser-contracts.json'
DOC_POLICY = 'tools/dex/documentation_observations.py'
FRAGMENT_POLICY = 'tools/dex/markdown_fragments.py'
STATEMENT_PATHS = tuple('tools/dex/'+name for name in ANALYZER_FILES)
class PopulationEvaluatorUnavailable(ValueError):
    """The requested evaluator is not available as the exact local source."""
def bind_evaluator(name, committed):
    local = Path(__file__).resolve().parents[2]/name
    try:
        actual = local.read_bytes()
    except FileNotFoundError as error:
        raise PopulationEvaluatorUnavailable('Local population evaluator missing: '+name) from error
    if actual.replace(b'\r\n', b'\n') != committed.replace(b'\r\n', b'\n'):
        raise PopulationEvaluatorUnavailable('Population evaluator differs from the committed tree: '+name)
    return local
def require_evaluator(repo, exact, name):
    obj = exact.get(name)
    if not obj or obj['mode'] != '100644':
        raise PopulationEvaluatorUnavailable('Population evaluator missing: '+name)
    return bind_evaluator(name, git(repo, 'cat-file', 'blob', obj['oid']))
def storage_inventory(repo, exact):
    evaluator = require_evaluator(repo, exact, ROUTE_POLICY)
    spec = spec_from_file_location('dex_cohort_fixture_inputs', evaluator)
    fixture = module_from_spec(spec)
    spec.loader.exec_module(fixture)
    return fixture, fixture.read_inventory(repo, lambda path: git(repo,'cat-file','blob',exact[path]['oid']))
def storage_route_rows(fixture, manifest, exact):
    return {f'{lane}-route-{i}':dict(lane=lane,route=route,path=path,object=exact.get(path))
            for lane in fixture.LANES
            for i,(route,path) in enumerate(fixture.browser_scripts(manifest,lane).items(),1)}

BROWSER_CASE_OWNERS = frozenset({INVENTORY,ROUTE_CONSUMER,ROUTE_POLICY,BROWSER_RUNNER,BROWSER_CONTRACTS})

def browser_case_names_valid(contracts):
    return isinstance(contracts,dict) and all(
        isinstance(lane,str) and lane and isinstance(cases,list) and cases
        and all(isinstance(case,str) and case for case in cases) and len(cases)==len(set(cases))
        for lane,cases in contracts.items())

def browser_case_probe_scope(fixture, manifest, contracts, path):
    require(isinstance(contracts,dict) and contracts.keys()==set(fixture.LANES),
            'Browser case population is missing lane contracts')
    return {lane:probe for lane,probe in manifest['probes'].items()
            if path in BROWSER_CASE_OWNERS or path==probe}

def uses_statements(path, row):
    suffix = PurePosixPath(path).suffix.lower()
    if row.get('applicability')=='undetermined' and row.get('method',STATEMENTS)!=STATEMENTS:
        return False
    if suffix in EXTENSIONS | {'.py'} and row.get('applicability') != 'not-applicable':
        require(row.get('method', STATEMENTS) == STATEMENTS,
                'Supported executable cells require native statement enumeration')
        return True
    return False

def closed_boolean_pair(raw, owner, first, second):
    """Compare two private implementations inside a single closed dispatcher."""
    if (len(raw)>16384 or len({owner,first,second})!=3 or not all(
            isinstance(name,str) and name.isascii() and name.isidentifier() and len(name)<=64
            for name in (owner,first,second)) or owner in {'type','bool','TypeError'} or owner.startswith('__')
            or not all(name.startswith('_') and not name.startswith('__') for name in (first,second))):
        return None
    try:
        module = ast.parse(raw)
        shape = ast.parse(
            f'def {owner}(flag, alternate):\n'
            '    if type(flag) is not bool or type(alternate) is not bool: raise TypeError\n'
            f'    def {first}(value): return False\n'
            f'    def {second}(value): return False\n'
            f'    return {second}(flag) if alternate else {first}(flag)\n')
        if sum(1 for _ in ast.walk(module))>128:
            return None
        _,a,b,_ = module.body[0].body
        x,y = a.body[0].value,b.body[0].value
        a.body[0].value,b.body[0].value = ast.Constant(False),ast.Constant(False)
        closed = ast.dump(module)==ast.dump(shape)
        if not closed:
            guard = shape.body[0].body[0]
            guard.test = guard.test.values[1]
            if ast.dump(module)!=ast.dump(shape):
                return None
    except (SyntaxError,ValueError,AttributeError,IndexError,RecursionError,TypeError):
        return None

    def value(node, flag):
        match node:
            case ast.Name(id='value'):
                return flag
            case ast.Constant(value=x) if type(x) is bool:
                return x
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return not value(operand,flag)
            case ast.Compare(left=left,ops=[op],comparators=[right]) if isinstance(op,(ast.Eq,ast.NotEq,ast.Is,ast.IsNot)):
                a,b = value(left,flag),value(right,flag)
                same = a is b if isinstance(op,(ast.Is,ast.IsNot)) else a==b
                return not same if isinstance(op,(ast.NotEq,ast.IsNot)) else same
        raise ValueError('Unsupported expression')

    try:
        inputs = (False,True) if closed else (False,True,None)
        return dict(closed=closed, cases=[dict(input=flag, outputs=[value(x,flag),value(y,flag)]) for flag in inputs])
    except (ValueError,RecursionError):
        return None

def bound_boolean_observation(repo, obj, names):
    if obj.get('mode') not in ('100644','100755') or int(git(repo,'cat-file','-s',obj['oid']))>16384:
        witness = None
    else:
        witness = closed_boolean_pair(git(repo,'cat-file','blob',obj['oid']),*names)
    if witness is None:
        return witness,dict(result='UNKNOWN',reason='Closed pure Boolean dispatcher could not be established.')
    for case in witness['cases']:
        left,right = case['outputs']
        if type(left) is not type(right) or left!=right:
            return witness,dict(result='PASS',reason='A supported input distinguishes the private implementations.')
    if witness['closed']:
        return witness,dict(result='FAIL',reason='Equal truth tables under the closed Boolean dispatcher.')
    return witness,dict(result='UNKNOWN',reason='Finite agreement cannot close the wider input domain.')

class Populations:
    def __init__(self, repo, entries, ledger, exact, by_path, cells, parser, *, source=None, file_uses=()):
        if source:
            source.verify_policy(POLICY)
        else:
            require_evaluator(repo,exact,POLICY)
        requests = [dict(id=by_path[item['path']]['id'], basis=True) for item in cells
                    if uses_statements(item['path'], item['clauses']['dead-code']) or (item['path'] in file_uses and item['clauses']['dead-file'].get('method')==EXECUTED_FILE)]
        self.measured = measure_review_scopes(repo, entries, ledger, dict(scopes=requests), parser)
        self.repo, self.entries, self.exact = repo, entries, exact
        self.source = source
        self.selected = {item['path'] for item in cells}
        self.docs, self.structure, self.fixture, self.manifest = None, None, None, None

    def build(self, path, cid, kind, proposed, criteria):
        subjects = proposed.get('subjects')
        if isinstance(subjects,dict) and any(isinstance(value,dict) and 'assertionBinding' in value
                                             for value in subjects.values()):
            require(kind=='test-vitality' and proposed.get('method')==SEMANTIC
                    and proposed.get('applicability')=='eligible', 'Written effect requires eligible semantic Test Vitality')
        if proposed.get('applicability') == 'not-applicable':
            if proposed.get('reason') == ROUTE_DATA_EXCLUSION:
                require(kind=='dead-code' and excludes_executable_scope(path,self.exact[path]['mode'],ROUTE_DATA_EXCLUSION,self.exact),
                        'Storage route exclusion requires its exact registered declaration and readers')
                self.storage_inventory()
                return dict(unit='registered-data-exclusion',units=[],observations={},dependencies=registered_route_premises(self.exact),
                            semantics='The verified JSON declares routes. Referenced scripts own execution.')
            return documented_exclusion_population(self.repo,self.source.ledger['commit'],path,self.exact)
        method = STATEMENTS if kind == 'dead-code' and uses_statements(path,proposed) else proposed.get('method', UNESTABLISHED)
        if method == STATEMENTS:
            require(kind == 'dead-code' and cid in self.measured, 'Statement population unavailable for this cell')
            return self.statements(cid)
        if method == EXECUTED_FILE:
            require(kind=='dead-file','Registered file use requires a Dead File scope')
            return dict(unit=EXECUTED_FILE,units=['registered-file-use'],
                observations={'registered-file-use':dict(result='UNKNOWN',
                    reason='An exact statement entry in a registered passing fixture is required.')},
                dependencies=STATEMENT_PATHS,
                semantics='A passing registered fixture demonstrates an active use of these exact file bytes. '
                          'Production reachability, external consumers and dormant obligations remain separate.')
        if method == DOC_LINKS:
            require(kind == 'documentation-vitality' and PurePosixPath(path).suffix.lower() == '.md',
                    'Markdown destination population requires a Markdown documentation-vitality scope')
            return self.documentation(path)
        if method == FIXTURE_ROUTES:
            require(kind == 'contract-divergence' and path == INVENTORY,
                    'Storage route population requires the owning fixture manifest')
            return self.routes()
        if method == BROWSER_CASES:
            require(kind == 'test-vitality', 'Registered browser cases require a test-vitality scope')
            return self.browser_cases(path)
        if method in (STRUCTURE,STRUCTURAL_CONTRACTS):
            require(kind == 'structural-hygiene', 'Physical line limit requires a structural-hygiene scope')
            if method == STRUCTURE:
                return self.structural(path)
            return self.structural_contracts(path,proposed.get('subjects'),criteria)
        if method == ASSET_DECLARATION:
            require(kind in ASSET_CLAUSES,'Unsupported clause for a literal asset declaration')
            result=self.asset_declaration(path,kind)
            if 'eventBusReceipt' in proposed:
                from named_case_evidence import attach_event_bus_population
                return attach_event_bus_population(result,self.source,path,kind,proposed['eventBusReceipt'])
            return result
        if method == SEMANTIC:
            return self.semantic(proposed.get('subjects'), criteria, kind, target=path, cell=cid)
        require(method == UNESTABLISHED and not proposed.get('observations') and not proposed.get('units'),
                'Unrecognized or unestablished population cannot carry assessment results')
        return self.held(method, 'Concrete contract evidence and eligible subjects are still required.')

    @staticmethod
    def held(method, reason):
        return dict(unit=method, units=[], observations={}, dependencies=(), populationHold=reason)

    def statements(self, cid):
        measured = self.measured[cid]
        data = measured['measurement']
        if data['state'] != 'MEASURED' or not data['units']:
            return self.held(STATEMENTS, 'Native statement measurement unavailable or empty: '+data['state'])
        units = [f"statement-{row['ordinal']}" for row in data['units']]
        observed = {key:dict(result='FAIL' if row['observation']=='DIRECTLY_UNREACHABLE' else 'UNKNOWN',
                             reason='Native control-flow witness.' if row['observation']=='DIRECTLY_UNREACHABLE' else
                                    'Statement site enumerated. Reachability still requires evidence.')
                    for key,row in zip(units,data['units'])}
        basis = dict(kind=STATEMENTS, analyzerSha256=measured['analyzerSha256'], measurementSha256=sha(canonical(data)))
        require(len(units) <= MAX_UNITS, 'Statement sensor exceeded its scope budget')
        return dict(unit=STATEMENTS, units=units, observations=observed, dependencies=STATEMENT_PATHS, basis=basis,
                    measurement=data, semantics='Direct suite statement sites. Expression paths, indirect invocation, '
                    'registration and runtime reachability require separate evidence.')

    def documentation(self, path):
        if self.docs is None:
            require_evaluator(self.repo,self.exact,DOC_POLICY)
            require_evaluator(self.repo,self.exact,FRAGMENT_POLICY)
            self.docs, _ = documentation_observations(self.repo, self.entries, self.selected)
        rows = self.docs.get(path, {}).get('links', [])
        if not rows:
            return self.held(DOC_LINKS, 'No eligible literal destinations established. Discovery and accuracy require review.')
        keys = [f'destination-{index}' for index in range(1,len(rows)+1)]
        observed = {key:dict(result=row['result'],reason='Exact Git destination resolution.') for key,row in zip(keys,rows)}
        present = {row['destination'] for row in rows if row['destination'] in self.exact}
        absent = sorted({row['destination'] for row in rows}-present)
        return dict(unit=DOC_LINKS, units=keys, observations=observed,
                    dependencies=(DOC_POLICY,FRAGMENT_POLICY,'tools/dex/snapshot.py',*sorted(present)), absentPaths=absent,
                    measurement=rows, semantics='Exact relative file destinations. Document discoverability, '
                    'semantic accuracy, fragment validity and excluded syntax require separate evidence.')
    def read(self, path):
        return git(self.repo, 'cat-file', 'blob', self.exact[path]['oid'])
    def storage_inventory(self):
        if self.fixture is None:
            self.fixture,self.manifest = storage_inventory(self.repo,self.exact)
        return self.fixture,self.manifest
    def routes(self):
        fixture,manifest = self.storage_inventory()
        rows = storage_route_rows(fixture,manifest,self.exact)
        observed = {key:dict(result='PASS' if (row['object'] or {}).get('mode') in ('100644','100755') else 'FAIL',
                            reason='Declared route resolved in the exact Git tree.') for key,row in rows.items()}
        dependencies = {ROUTE_POLICY,ROUTE_CONSUMER}
        paths = {row['path'] for row in rows.values()}
        dependencies |= paths & self.exact.keys()
        return dict(unit=FIXTURE_ROUTES, units=list(rows), observations=observed, dependencies=sorted(dependencies),
                    absentPaths=sorted(paths-self.exact.keys()), measurement=rows,
                    semantics='Owned route bindings per lane. Script initialization order, runtime behavior and external '
                    'request handling require separate evidence.')
    def browser_cases(self, path):
        fixture,manifest = self.storage_inventory()
        contracts = json.loads(self.read(BROWSER_CONTRACTS),object_pairs_hook=unique_fields)
        probes = browser_case_probe_scope(fixture,manifest,contracts,path)
        require(browser_case_names_valid(contracts), 'Malformed browser case population')
        if not probes:
            return self.held(BROWSER_CASES, 'The tracked browser registry establishes no owned cases for this artifact.')
        rows = {f'{lane}-case-{ordinal}':dict(lane=lane,case=case,probe=probes[lane])
                for lane in sorted(probes) for ordinal,case in enumerate(contracts[lane],1)}
        return dict(unit=BROWSER_CASES,units=list(rows),observations={},measurement=rows,
                    dependencies=sorted(BROWSER_CASE_OWNERS|set(probes.values())),
                    semantics='Registered browser cases. Outcome witnesses, coverage gaps, reload and recovery '
                    'observations outside that registry require separate evidence.')
    def structural(self, path):
        from scorecard import SIZE_POLICY, structural_observations
        require_evaluator(self.repo,self.exact,'tools/dex/scorecard.py')
        if self.structure is None:
            entries = [row for row in self.entries if row.path in self.selected or row.path==SIZE_POLICY]
            self.structure = structural_observations(self.repo,entries)
        row = self.structure.get(path)
        if not row or row['result']=='UNRESOLVED':
            return self.held(STRUCTURE, 'No exact line-limit observation established. Review the artifact responsibility.')
        return dict(unit=STRUCTURE,units=['first-party-size'],measurement=row,
                    dependencies=(SIZE_POLICY,'tools/dex/scorecard.py','tools/dex/snapshot.py'),
                    observations={'first-party-size':dict(result=row['result'],reason='Exact repository line-limit check.')},
                    semantics='The first-party line limit is measurable. Responsibility and coupling require independent review.')
    def structural_contracts(self, path, subjects, criteria):
        size = self.structural(path)
        if 'populationHold' in size:
            return self.held(STRUCTURAL_CONTRACTS,size['populationHold'])
        proof = self.semantic(subjects,criteria,'structural-hygiene')
        require(not (set(size['units']) & set(proof['units'])), 'Structural subject shadows a native size unit')
        return dict(unit=STRUCTURAL_CONTRACTS,units=[*size['units'],*proof['units']],
            dependencies=sorted(set(size['dependencies'])|set(proof['dependencies'])),
            observations={**size['observations'],**proof['observations']},
            measurement=dict(physicalLimit=size['measurement'],subjects=proof['measurement']),
            nativeOnly=[*size['units'],*proof['nativeOnly']],
            semantics='Exact physical line policy plus anchored structural responsibilities. '
                      'Neither the size result nor producer assertions substitute for independent semantic closure.')
    def asset_declaration(self, path, kind):
        from manifest_observations import ENTRY_PAGE, POLICY as MANIFEST_POLICY
        known = self.source.asset_manifest.get(path)
        if not known:
            return self.held(ASSET_DECLARATION,'Exact literal declaration or boot ownership is unconfirmed.')
        measurement = dict(kind=known['kind'],owners=list(known['owners']),assets=list(known['assets']))
        result = dict(unit=ASSET_DECLARATION,measurement=measurement,
            dependencies=sorted({ENTRY_PAGE,MANIFEST_POLICY,*known['owners'],*known['assets']}),
            observations={
                'literal-declaration':dict(result='PASS',reason=f"Complete {known['kind']} declares {len(known['assets'])} tracked assets."),
                'boot-registration':dict(result='PASS',reason='The exact page registers the declaration before its verified assembly owner.')},
            semantics='Explicit manifest role, verified assembly and literal targets. Independent review addresses other consumers and functional context.')
        if kind=='structural-hygiene':
            size = self.structural(path)
            if 'populationHold' in size:
                return self.held(ASSET_DECLARATION,size['populationHold'])
            result['dependencies']=sorted(set(result['dependencies'])|set(size['dependencies']))
            result['observations'].update(size['observations'])
            result['measurement']=dict(measurement,physicalLimit=size['measurement'])
        elif kind!='categorization':
            self.asset_clause(path,kind,known,result)
        return dict(result,units=sorted(result['observations']))
    def asset_clause(self, path, kind, known, result):
        if kind=='dead-file':
            result['semantics'] = ('The whole file has a declared role in the tracked boot path. Runtime success, '
                                   'other entry points and consumers are separate observations.')
            return
        from manifest_observations import asset_reader_boundary
        population = self.source.asset_inventory[1]
        reader,overlap,boundary = asset_reader_boundary(known,population)
        dependencies = set(population['dependencies']) | ({reader} if reader else set())
        result['dependencies'] = sorted(set(result['dependencies'])|dependencies)
        result['measurement'].update(peerDeclarations=population['peerDeclarations'],opaque=population['opaque'],
                                     overlappingAssetOwners=overlap,reviewedReader=reader)
        if kind=='dup-code':
            groups = {}
            for asset in known['assets']:
                groups.setdefault(self.exact[asset]['oid'],[]).append(asset)
            result['measurement']['identicalDeclaredBlobs'] = {oid:paths for oid,paths in groups.items() if len(paths)>1}
        closure = {
            'dup-code': ('equivalent-implementation', 'Compare equivalent assets and verify that any shared code is deliberate.'),
            'outdated-code': ('actual-supersession', 'Verify whether any current consumer has replaced the declared responsibilities.'),
            'documentation-vitality': ('documented-contract', 'Verify that the boot and maintenance contract has accurate documentation.'),
            'test-vitality': ('protected-behavior', 'Bind positive and negative controls to the complete declaration contract.'),
        }
        observations = result['observations']
        observations['assembly-consumer'] = dict(result='PASS' if reader else 'UNKNOWN',
            reason='A uniquely registered exact reader consumes this assembled asset kind.' if reader else
                   'The downstream loader has no applicable audited source revision.')
        observations['literal-ownership'] = dict(result='PASS' if boundary else 'UNKNOWN',
            reason='The bounded assembly has one declaration per selected asset.' if boundary else
                   'Opaque contributors, repeated destinations or an unaudited reader prevent closure.')
        if kind in closure:
            key,reason = closure[kind]
            observations[key] = dict(result='UNKNOWN',reason=reason)
        if kind=='documentation-vitality' and boundary:
            attach_boot_guide(self.source,reader,result,path=path,known=known)
        if kind=='fragmentation':
            observations['coordination-and-indirection'] = dict(result='PASS' if boundary else 'UNKNOWN',
                reason=f"One literal payload per declaration. {len(known['owners'])} verified assembly steps "
                       "connect it to a single registered reader." if boundary else
                       "The complete assembly or its ownership boundary could not be established.")
        result['semantics'] = ('Exact literal declaration, its assembly segment and registered reader. External target '
                               'contents, conditional execution and semantic contracts beyond this interface require review.')
    def semantic(self, subjects, criteria, kind=None, *, target=None, cell=None):
        require(isinstance(subjects,dict) and 0<len(subjects)<=256, 'Concrete assessment subjects required')
        require(set(subjects) != set(criteria), 'Review criteria alone cannot define the population')
        paths, anchors, measured, observed = set(), set(), {}, {}
        for key,value in subjects.items():
            require(isinstance(key,str) and ARTIFACT_NAME.fullmatch(key) and isinstance(value,dict)
                    and {'path','contract'}<=set(value)<={'path','contract','closedBooleanPair','boundBooleanForwarders','assertionBinding'}, 'Malformed contract subject')
            path, label = value['path'], value['contract']
            require(isinstance(path,str) and self.exact.get(path,{}).get('mode') in ('100644','100755')
                    and isinstance(label,str) and 8<=len(label.strip())<=240 and (path,label) not in anchors,
                    'Contract subject lacks a unique exact source anchor')
            paths.add(path)
            anchors.add((path,label))
            if 'assertionBinding' in value:
                from named_case_evidence import owned_written_effect
                verify = self.source.verify_policy if self.source else lambda p: require_evaluator(self.repo,self.exact,p)
                binding, dependencies = owned_written_effect(self.repo,self.exact,target,cell,kind,key,value,verify)
                paths.update(dependencies)
                measured[key] = dict(value,writtenEffect=binding)
                observed[key] = dict(result='UNKNOWN',reason='Exact written assertion only; independent execution and sensitivity remain unestablished.')
            if 'closedBooleanPair' in value:
                names = value['closedBooleanPair']
                require(kind=='dup-code' and path.endswith('.py') and isinstance(names,list) and len(names)==3
                        and all(isinstance(name,str) for name in names), 'Invalid closed Dup Code subject')
                subject = self.exact[path]
                if self.source:
                    self.source.verify_policy(POLICY)
                witness,observed[key] = bound_boolean_observation(self.repo,subject,names)
                measured[key] = dict(value, truthTable=witness)
            if 'boundBooleanForwarders' in value:
                from structural_measurement import boolean_forwarder_comparison
                config=value['boundBooleanForwarders']
                require(kind=='dup-code' and 'closedBooleanPair' not in value and isinstance(config,dict)
                        and set(config)=={'peer','owners'} and isinstance(config['peer'],str)
                        and config['peer']!=path and path.endswith('.py') and config['peer'].endswith('.py')
                        and isinstance(config['owners'],list) and len(config['owners'])<=2
                        and all(isinstance(name,str) and name.isascii() and name.isidentifier()
                                for name in config['owners']) and len(set(config['owners']))==len(config['owners']),
                        'Invalid bound Boolean forwarders')
                evaluator='tools/dex/structural_measurement.py'
                require_evaluator(self.repo,self.exact,evaluator)
                owner_paths={name:name+'.py' for name in config['owners']}
                bound={config['peer'],*owner_paths.values()}
                require(not any(name+'/__init__.py' in self.exact for name in owner_paths),
                        'Forwarder helper has ambiguous file and package ownership')
                paths_to_read = bound | {path}
                inputs = {e.path:e for e in self.entries if e.path in paths_to_read}
                require(inputs.keys()==paths_to_read and all(e.kind=='blob' and e.mode in ('100644','100755')
                        for e in inputs.values()), 'Forwarder evidence is not an exact regular file')
                blobs = batch_blobs(self.repo, inputs.values(), 4096, lambda _, data: data)
                def raw(anchor): return blobs.get(inputs[anchor].oid, b'')
                proof=boolean_forwarder_comparison(raw(path),raw(config['peer']),
                    {name:raw(anchor) for name,anchor in owner_paths.items()})
                paths.update({evaluator,*bound})
                measured[key]=dict(value,forwarderComparison=proof)
                observed[key]=dict(result='PASS' if proof['state']=='DISTINGUISHED' else 'UNKNOWN',
                    reason='A bounded side effect distinguishes the implementations.' if proof['state']=='DISTINGUISHED'
                    else 'Behavioral comparison does not establish removable duplication or owner substitutability.')
        from governed_subjects import native_effect
        effects, findings, inputs = native_effect(target,kind,subjects,self.exact,lambda name:require_evaluator(self.repo,self.exact,name),cell=cell)
        measured.update(effects); observed.update(findings); paths.update(inputs)
        absent=sorted({path for proof in effects.values() for path in proof['governedEffect']['absentPaths']})
        return dict(unit=SEMANTIC, units=sorted(subjects), observations=observed,
                    dependencies=sorted(paths), measurement={**subjects,**measured}, nativeOnly=sorted(measured),
                    **({'absentPaths':absent} if absent else {}),
                    semantics='Producer-bounded contract subjects. Exhaustiveness requires independent review.')
