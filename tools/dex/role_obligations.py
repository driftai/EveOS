"""Conservative explicit npm command registration evidence, never execution."""
from collections import defaultdict
import json
import re
from pathlib import Path, PurePosixPath
from clause_evidence import require, canonical, sha
from snapshot import blob_prefixes, git

TOKEN = re.compile(r'[A-Za-z0-9_./:@=+-]+')
SCRIPT = re.compile(r'[A-Za-z0-9_.:-]+')
NODE_TEST_REPORTERS = {'--test-reporter=tap', '--test-reporter=spec', '--test-reporter=dot'}

def no_duplicates(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, 'Duplicate JSON key in manifest')
        obj[k] = v
    return obj

def explicit_targets(command):
    """Only simple literal && chains; complex shell syntax is unknown."""
    parts = command.split('&&')
    if any(not p.strip() or not all(TOKEN.fullmatch(t) for t in p.split()) for p in parts):
        return None
    # Unknown shell commands could change cwd (cd, source, eval); do not
    # resolve subsequent literals against an assumed root.
    if any(part.split()[0] not in ('node', 'python', 'python3', 'npm', 'npm.cmd') for part in parts):
        return None
    targets = []
    for ordinal, part in enumerate(parts):
        tokens = part.split()
        runtime = tokens[0]
        args = tokens[1:]
        if runtime not in ('node', 'python', 'python3'):
            continue
        if runtime == 'node':
            test = bool(args and args[0] == '--test')
            if test:
                args = args[1:]
                if args and args[0] in NODE_TEST_REPORTERS:
                    args = args[1:]
            if test and any(t.startswith('-') for t in args):
                continue
            candidates = args if test else args[:1]
            exts = {'.js', '.cjs', '.mjs'}
        else:
            while args and args[0] in ('-B', '-u'):
                args = args[1:]
            candidates = args[:1]
            exts = {'.py'}
        for t in candidates:
            p = PurePosixPath(t)
            if (not t.startswith('-') and not p.is_absolute() and '..' not in p.parts
                    and ':' not in t and p.suffix.lower() in exts):
                targets.append((ordinal, runtime, p.as_posix()))
    return targets

def registrations(raw, manifest, bypath):
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=no_duplicates)
    scripts = data.get('scripts', {})
    require(isinstance(scripts, dict), 'Invalid npm scripts')
    output = []
    stats = dict(scripts=len(scripts), complexScripts=0, unsupportedScriptNames=0,
                 unresolvedTargets=0, explicitRegistrations=0)
    for name, command in sorted(scripts.items()):
        require(isinstance(command, str), 'Invalid npm command')
        if not SCRIPT.fullmatch(name):
            stats['unsupportedScriptNames'] += 1
            continue
        targets = explicit_targets(command)
        if targets is None:
            stats['complexScripts'] += 1
            continue
        for ordinal, runtime, path in targets:
            target = bypath.get(path)
            if not target or target['mode'] not in ('100644', '100755'):
                stats['unresolvedTargets'] += 1
                continue
            record = dict(kind='EXPLICIT_NPM_REGISTRATION', manifestId=manifest['id'],
                          manifestRevision=manifest['revision'], script=name, ordinal=ordinal,
                          runtime=runtime, targetId=target['id'], targetRevision=target['revision'])
            record['fingerprint'] = sha(canonical(record))
            output.append(record)
    unique = {r['fingerprint']: r for r in output}
    stats['explicitRegistrations'] = len(unique)
    return sorted(unique.values(), key=lambda r: r['fingerprint']), stats

def command_roles(repo, entries, graph):
    manifest = next((entry for entry in entries if entry.path=='package.json'),None)
    if manifest is None:
        return [], None
    require(manifest.kind=='blob' and manifest.mode in ('100644','100755')
            and 0 < manifest.size <= 1024*1024, 'Scorecard command manifest is unavailable')
    raw = git(repo,'cat-file','blob',manifest.oid)
    require(len(raw)==manifest.size, 'Truncated scorecard command manifest')
    paths = {node['path']:dict(node,revision=node['oid']) for node in graph['nodes']}
    return registrations(raw,paths[manifest.path],paths)

def recorded_registration_roles(view):
    from cell_review import unique_fields
    name='registered-roles.json'
    if name in view.summary.get('artifactHashes',{}):
        return json.loads(view.artifact(name),object_pairs_hook=unique_fields)

def written_delegation_role_recheck(before, after):
    """Compare the exact old registrations to a measured successor role census."""
    from functools import lru_cache
    @lru_cache(maxsize=2)
    def roles(previous):
        result=(before if previous else after)()
        return None if result is None else [r for r in result
            if r['kind']=='EXPLICIT_NPM_REGISTRATION' and r['runtime']=='node']
    def role_recheck(parent, witnesses):
        older=roles(True)
        if older is None:
            return 'historical-written-delegation-registration-unavailable'
        exact={(w['fingerprint'],w['script'],w['manifestRevision']) for w in witnesses}
        expected=[r for r in older if (r['targetId'],r['targetRevision'])==(parent['id'],parent['revision'])
                  and (r['fingerprint'],r['script'],r['manifestRevision']) in exact]
        if not expected:
            return None
        newer=roles(False)
        if newer is None:
            return 'historical-written-delegation-registration-unavailable'
        key=lambda r:(r['script'],r['ordinal'],r['targetId'],r['targetRevision'])
        if {key(r) for r in expected}-{key(r) for r in newer}:
            return 'historical-written-delegation-registration-recheck'
        return None

    return role_recheck

CAPTURE='tools/dex/qualification_capture.py'
OPERATOR_SCRIPT=re.compile(r'\./tools/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.ps1')
OPERATOR_FLAG=re.compile(r'-[A-Za-z][A-Za-z0-9]*')
OPERATOR_VALUE=re.compile(r'(?:<[A-Za-z0-9][A-Za-z0-9_.-]*>|[A-Za-z0-9][A-Za-z0-9_./-]*)')

def operator_invocations(lines, target, link_lines):
    """Recognize only direct written PowerShell recipes, not parameter validity or use."""
    from documentation_observations import ATX, document_lines
    for number,line in document_lines(lines,command_examples=True,only_fences={'powershell','pwsh'}):
        if len(line)>4096 or (number>1 and lines[number-2].rstrip().endswith(chr(96))):
            continue
        command=line.split()
        if (len(command)<3 or len(command)%2==0 or not OPERATOR_SCRIPT.fullmatch(command[0])
                or command[0][2:]!=target):
            continue
        flags=command[1::2]
        if (len({flag.casefold() for flag in flags})!=len(flags)
                or not all(OPERATOR_FLAG.fullmatch(flag) for flag in flags)
                or not all(OPERATOR_VALUE.fullmatch(value) for value in command[2::2])):
            continue
        links=[point for point in link_lines if 0<number-point<=24
               and not any(ATX.match(item) for item in lines[point:number-1])]
        if links:
            yield dict(commandLine=number,linkLine=max(links),writtenOptions=[flag[1:] for flag in flags])

def documented_operator_uses(repo, entries, documents, *, selected=None):
    from documentation_observations import CAP, link_destinations, resolve_destination
    regular={entry.path:entry for entry in entries if entry.mode in ('100644','100755')}
    guides={}
    for path,doc in sorted(documents.items()):
        guide=regular.get(path)
        if not guide or guide.oid!=doc['revision']:
            continue
        points=defaultdict(set)
        for link in doc['links']:
            target=regular.get(link['destination'])
            if (target and target.path.endswith('.ps1') and (selected is None or selected==target.path)
                    and link['result']=='PASS' and link['targetRevision']==target.oid):
                points[target].add((link['line'],link['declared']))
        if points:
            guides[guide]=points
    blobs=blob_prefixes(repo,guides,limit=CAP,prefix_lines=None) if guides else {}
    result=defaultdict(list)
    for guide,targets in guides.items():
        lines=blobs.get(guide.oid,(None,))[0] or ()
        links=set(link_destinations(lines))
        for target,points in targets.items():
            exact={line for line,value in points & links if resolve_destination(guide.path,value)[0]==target.path}
            for command in operator_invocations(lines,target.path,exact):
                result[target.path].append(dict(state='DOCUMENTED_OPERATOR_INVOCATION',guide=guide.path,
                    guideRevision=guide.oid,path=target.path,revision=target.oid,**command))
    return dict(result)

def recorded_affected_dex_gate(report):
    """Read the narrow DEX-only engineering gate result without expanding registered evidence."""
    from math import isfinite
    from ledger import valid_path
    from runtime_statement_evidence import NODE_FIXTURES, QUICK_PINS
    counts=tuple(report.get(k) for k in ('expectedGates','observedGates','executedChecks','reusedChecks'))
    if (report.get('profile')!='affected' or report.get('status')!='PASS'
            or report.get('qualificationScope')!='partial' or report.get('dependencyClosureComplete') is not True
            or any(type(n) is not int for n in counts) or counts!=(2,2,2,0)):
        return None
    gates=report.get('gates')
    meta=report.get('metadata')
    if not isinstance(gates,list) or len(gates)!=2 or not isinstance(meta,dict):
        return None
    if not all(isinstance(row,dict) and row.get('gate') in ('guardrails','dex-contracts')
               and row.get('status')=='PASS' and row.get('execution')=='executed'
               and type(row.get('exitCode')) is int and row['exitCode']==0 for row in gates):
        return None
    guard,gate=gates
    skipped=report.get('skippedChecks')
    if (not isinstance(skipped,list) or any(not isinstance(row,dict) or not isinstance(row.get('gate'),str)
            or row['gate'] in ('guardrails','dex-contracts') for row in skipped)):
        return None
    if (guard['gate']!='guardrails' or gate['gate']!='dex-contracts' or guard.get('dependencies')!=[]
            or gate.get('dependencies')!=['guardrails']
            or gate.get('qualificationNpmScript') is not None
            or (gate.get('category'),gate.get('resources')) not in (('pure',[]),('browser-owned',['playwright']))):
        return None
    inputs,changed=meta.get('dexContractInputs'),meta.get('changedFiles')
    if (meta.get('affectedClasses')!=['dex-contracts'] or meta.get('unclassifiedFiles')!=[]
            or not isinstance(changed,list) or not all(isinstance(path,str) for path in changed)
            or not isinstance(inputs,list) or not 0<len(inputs)<=256
            or not all(valid_path(path) and (path.startswith('tools/dex/') or path in (NODE_FIXTURES[QUICK_PINS], 'tools/qualification/eveos_named_unittest.py')) for path in inputs)
            or len(set(inputs))!=len(inputs) or not set(inputs)<=set(changed)):
        return None
    duration=gate.get('seconds')
    return dict(scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',gate='dex-contracts',recordedOutcome='EXECUTED_PASS',
                selectedInputs=sorted(inputs),reportedCategory=gate['category'],reportedResources=gate['resources'],
                seconds=duration if type(duration) in (int,float) and isfinite(duration) and duration>=0 else None,
                commandAttestation='NOT_RECORDED_BY_THIS_REPORT',releaseQualification=False,
                statementCoverage=False,wholeClauseCarried=False)

def affected_dex_command(repo, head, report):
    """Verify recorded logical argv and direct selector provenance, not coverage or authority."""
    import os
    from subprocess import CalledProcessError
    gate=next(row for row in report['gates'] if row['gate']=='dex-contracts')
    command=gate.get('commandEvidence')
    if not isinstance(command,dict):
        return None
    argv,digest=(command.get(key) for key in ('logicalArgv','verifiedParserSha256'))
    meta=report['metadata']
    base,selector=meta.get('comparisonBaseCommit'),meta.get('dexSelectorRevision')
    material=report['inputSourceMaterial']
    if (argv not in (['python','-B','-m','unittest','discover','-s','tools/dex','-q'],
                     ['python','-B','-m','tools.qualification.eveos_named_unittest','discover','-s','tools/dex','-q'])
            or not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest)
            or not all(isinstance(oid,str) and re.fullmatch('[0-9a-f]{40}',oid) for oid in (base,selector))
            or material.get('status')!=[] or material.get('workingChanges')!={}
            or sha(canonical(material).rstrip(b'\n'))!=report.get('inputSourceFingerprint')
            or 'dexImpactReceiptSha256' in meta):
        return None
    try:
        actual_selector=git(repo,'rev-parse','--verify',head+':tools/qualification/eveos_affected_selection.py')
        common=git(repo,'merge-base',base,head)
        changes=git(repo,'diff','--name-only','--no-renames','-z',base,head,'--')
        parser_owner=git(repo,'show',head+':tools/dex/js_measurement.py')
    except (CalledProcessError,OSError):
        return None
    if (actual_selector.strip()!=selector.encode() or common.strip()!=base.encode()
            or sorted(os.fsdecode(path) for path in changes.split(b'\0') if path)!=sorted(meta['changedFiles'])
            or re.findall(rb"(?m)^PARSER_SHA = '([0-9a-f]{64})'\r?$",parser_owner)!=[digest.encode()]):
        return None
    witness=dict(logicalArgv=argv,verifiedParserSha256=digest,comparisonBaseCommit=base,selectorRevision=selector)
    return dict(witness,selectionAttestation=affected_dex_selection(repo,head,report,witness))
AFFECTED_PLAN_ENTRY='tools/qualification/eveos_timed_qualification.py'
def affected_dex_selection(repo, head, report, command, *, fast_command=None):
    """Replay the installed exact plan only; never execute a gate or assume historical parity."""
    import os
    import re
    import sys
    from subprocess import PIPE, SubprocessError, run
    unknown='UNVERIFIED_AFFECTED_SELECTION'
    root=Path(__file__).resolve().parents[2]
    if not command: return unknown
    original=repo.resolve()
    base=command['comparisonBaseCommit']
    index=report['inputSourceMaterial'].get('indexSha256')
    sources=(AFFECTED_PLAN_ENTRY,'tools/qualification/eveos_affected_selection.py')
    def anchored():
        return (git(original,'rev-parse','HEAD').strip()==head.encode()
                and not git(original,'status','--porcelain=v1','-z','--untracked-files=all','--no-renames')
                and sha(git(original,'ls-files','--stage','-z'))==index
                and all((original/rel).read_bytes().replace(b'\r\n',b'\n')==git(original,'show',head+':'+rel).replace(b'\r\n',b'\n')
                        for rel in sources))
    try:
        if not anchored():
            return unknown
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
        from qualification_log_evidence import read_affected_plan
        plan=read_affected_plan(root,original,head,base,env,run,sys.executable)
        if not anchored():
            return unknown
        metadata=plan['metadata']
        keys=('comparisonBaseCommit','changedFiles','affectedClasses','dexContractInputs','unclassifiedFiles')
        planned=[(g['label'],g['dependsOn'],g['category'],g['resources']) for g in plan['gates']]
        reported=[(g['gate'],g.get('dependencies'),g.get('category'),g.get('resources')) for g in report['gates']]
        if (plan['profile']!='affected' or planned!=reported
                or any(g['argv']!=[sys.executable,*command['logicalArgv'][1:]] for g in plan['gates'] if g['label']=='dex-contracts')
                or any(metadata[k]!=report['metadata'][k] for k in keys)):
            return 'CONTRADICTED_AFFECTED_SELECTION'
        # The new fast launch witness is not a DEX argv-only command. Validate
        # it by its own selected gate; old reports need no new attestation.
        exact_fast=['node','tools/smoke/eveos_profile_runner.mjs','--profile','fast','--scoped']
        fast_attested=False
        for i,(spec,row) in enumerate(zip(plan['gates'],report['gates'])):
            if spec['label']=='fast':
                if 'commandEvidence' not in row:
                    continue
                evidence=row['commandEvidence']
                if evidence=={'logicalArgv':spec['argv']}:
                    continue  # legacy argv-only witness, never fresh case credit
                if (not isinstance(evidence,dict) or set(evidence)!={'logicalArgv','freshSmokes','ownedRun'}
                        or spec['argv']!=exact_fast or evidence['logicalArgv']!=spec['argv']
                        or row.get('qualificationNpmScript','missing') is not None
                        or evidence['freshSmokes'] is not True
                        or not isinstance(evidence['ownedRun'],str)
                        or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z:[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',evidence['ownedRun'])):
                    return 'CONTRADICTED_AFFECTED_SELECTION'
                fast_attested=True
            elif i==0 and 'commandEvidence' in row and row['commandEvidence']!={'logicalArgv':spec.get('argv')}:
                return 'CONTRADICTED_AFFECTED_SELECTION'
        if fast_command is not None and (fast_command!=exact_fast or not fast_attested
                or [g['argv'] for g in plan['gates'] if g['label']=='fast']!=[fast_command]):
            return 'CONTRADICTED_AFFECTED_SELECTION'
    except (KeyError, OSError, SubprocessError, TypeError, ValueError):
        return unknown
    return 'VERIFIED_AFFECTED_SELECTION'
QUALIFICATION_TRAVERSAL='tools/qualification/eveos_qualification_manifest.py'
def verified_qualification_traversal(repo, regular, *, member='transitive_inventory', owner=QUALIFICATION_TRAVERSAL):
    from types import ModuleType
    from subprocess import CalledProcessError
    oid=regular.get(owner)
    if not oid or owner not in (QUALIFICATION_TRAVERSAL,'tools/fixtures/context_inventory.py'):
        return None
    path=Path(__file__).resolve().parents[2]/owner
    try:
        local=path.read_bytes()
        committed=git(repo,'cat-file','blob',oid)
    except (OSError,CalledProcessError):
        return None
    if local.replace(b'\r\n',b'\n')!=committed.replace(b'\r\n',b'\n'):
        return None
    # Run only the installed evaluator bytes just compared to the exact source.
    module=ModuleType('dex_qualification_command_inventory')
    module.__file__=str(path)
    exec(compile(local,str(path),'exec'),module.__dict__)
    return getattr(module,member,None)
def fixture_gate_command(command, entry, name, capture_allowed):
    if not isinstance(command,str) or (targets:=explicit_targets(command)) is None:
        return None
    if any(target==entry for _,_,target in targets):
        return 'literal-entry'
    if capture_allowed and any(runtime in ('python','python3') and target==CAPTURE for _,runtime,target in targets):
        for part in command.split('&&'):
            tokens=part.split()
            if tokens[0] in ('python','python3') and tokens[1:] in ([CAPTURE,name,entry],['-B',CAPTURE,name,entry]):
                return 'literal-capture-entry'
    return None
def declared_file_uses(repo, commit, entries):
    """Bound literal qualification obligations; never schedule or claim execution."""
    regular={entry.path:entry.oid for entry in entries if entry.mode in ('100644','100755')}
    from cohort_packet import RELEASE_MANIFEST
    from qualification_evidence import CATALOG, catalog
    owners=(CATALOG,RELEASE_MANIFEST,'package.json')
    if not all(path in regular for path in owners):
        return {}
    fixtures=catalog(repo,commit)
    manifest=json.loads(git(repo,'show',f'{commit}:{RELEASE_MANIFEST}'),object_pairs_hook=no_duplicates)
    require(manifest['schema']=='eveos.qualification-manifest.v3','Unknown qualification manifest')
    gates={gate['id']:gate for gate in manifest['gates']}
    require(len(gates)==len(manifest['gates']),'Duplicate qualification gate')
    scripts=json.loads(git(repo,'show',f'{commit}:package.json'),object_pairs_hook=no_duplicates)['scripts']
    from functools import lru_cache
    walk=verified_qualification_traversal(repo,regular)
    literal_script=lru_cache(maxsize=None)(lambda name: explicit_targets(scripts[name]) is not None)
    @lru_cache(maxsize=None)
    def nested_commands(key):
        if walk is None:
            return ()
        try:
            records,_=walk([key],scripts)
        except (ValueError,RecursionError):
            return ()
        # Inventory supplies paths, not shell semantics. Require a literal context at every ancestor.
        return tuple(row for row in records if row['kind']=='command' and len(row['trail'])>2
                     and all(literal_script(name) for name in row['trail'][:-1]))
    uses=defaultdict(list)
    for name,fixture in sorted(fixtures.items()):
        entry=fixture['entry']
        if entry not in regular:
            continue
        gate=fixture['gate']
        matches,trails={},{}
        capture_allowed=CAPTURE in regular and fixture.get('collector') in ('python','node')
        if gate in gates:
            for key in sorted({gates[gate]['script'],gates[gate]['legacyScript']}):
                if result:=fixture_gate_command(scripts.get(key),entry,name,capture_allowed):
                    matches[key]=result
                    continue
                for nested in nested_commands(key):
                    if result:=fixture_gate_command(nested['id'],entry,name,capture_allowed):
                        if key not in matches or result=='literal-entry':
                            matches[key]=result
                        trails.setdefault(key,[]).append(dict(kind=result,trail=nested['trail']))
        pins={path:regular[path] for path in (*owners,entry)}
        capture_trail=any(record['kind']=='literal-capture-entry' for rows in trails.values() for record in rows)
        if 'literal-capture-entry' in matches.values() or capture_trail:
            pins[CAPTURE]=regular[CAPTURE]
        if trails:
            pins[QUALIFICATION_TRAVERSAL]=regular[QUALIFICATION_TRAVERSAL]
        roles=(('fixture-entry',[entry]),('declared-source',fixture['sources']),('declared-dependency',fixture['dependencies']))
        for role,paths in roles:
            for path in sorted(set(paths)&regular.keys()):
                uses[path].append(dict(fixture=name,gate=gate,role=role,path=path,revision=regular[path],
                    state='REGISTERED_NOT_EXECUTION',gateCommands=matches,bindings=pins,
                    **({'gateCommandTrails':trails} if trails else {})))
    return dict(uses)
def review_cell_file_use(view,cid,limit):
    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator
    from manifest_observations import POLICY, asset_use_candidates, inventory
    from snapshot import snapshot
    if not hasattr(view,'_file_use_declarations'):
        _,_,entries=snapshot(view.repo,view.commit)
        view._file_use_entries={e.path:e for e in entries}
        view._file_use_declarations=declared_file_uses(view.repo,view.commit,entries)
        exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        try:
            require_evaluator(view.repo,exact,POLICY)
            view._file_use_assets=(exact,*inventory(view.repo,entries,exact,include_boot=True))
        except PopulationEvaluatorUnavailable:
            view._file_use_assets=None
    row=view.rows[cid]
    uses=view._file_use_declarations.get(row['path'],[])
    require(all(item['revision']==row['revision'] for item in uses),
            'Qualification use declaration differs from the scorecard revision')
    asset_data=getattr(view,'_file_use_assets',None)
    assets=list(asset_use_candidates(row['path'],*asset_data)) if asset_data else []
    require(all(item['assetObject']['oid']==row['revision'] for item in assets),'Asset declaration differs from the scorecard revision')
    return dict(qualificationDeclarations=uses[:limit],qualificationDeclarationsOmitted=max(0,len(uses)-limit),
                documentedOperatorInvocations=view.operator_use(row,limit),
                writtenAssetDeclarations=assets[:limit],writtenAssetDeclarationsOmitted=max(0,len(assets)-limit),
                writtenAssetDeclarationState='MEASURED_WRITTEN_DECLARATIONS' if asset_data else 'EVALUATOR_UNAVAILABLE',
                existingUseWitnesses=row['advisory'].get('useWitnesses',[]),
                writtenDelegatedUse=row['advisory'].get('writtenDelegatedUse',{}),
                scope='DECLARATIONS_ARE_NOT_EXECUTION; MISSING_EVIDENCE_IS_UNKNOWN')
