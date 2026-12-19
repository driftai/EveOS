"""Read a sealed outcome artifact only for the exact attested DEX command."""
from collections import Counter
import json
from pathlib import Path
import re
import stat
from subprocess import CalledProcessError

from cell_review import HEX, read_bounded, require, sha, unique_fields
from snapshot import git
from unittest_observations import sealed_unittest_summary
from runtime_python_trace import MAX_PYTHON_TESTS, test_population

ARGV = ['python', '-B', '-m', 'tools.qualification.eveos_named_unittest',
        'discover', '-s', 'tools/dex', '-q']
ARTIFACT = 'dex-named-unittest-outcomes.json'
SCHEMA = 'eveos.dex.named-unittest-outcomes.v2'
LIMIT = 1024 * 1024

def _named_outcomes(repo, path, gate, witness):
    if (witness.get('logicalArgv') != ARGV or witness.get('selectionAttestation') != 'VERIFIED_AFFECTED_SELECTION'
            or gate.get('gate') != 'dex-contracts' or gate.get('status') != 'PASS'
            or gate.get('execution') != 'executed' or type(gate.get('exitCode')) is not int or gate['exitCode'] != 0):
        return None
    seal = gate.get('namedUnittestOutcomes')
    if (not isinstance(seal, dict) or set(seal) != {'name', 'bytes', 'sha256'}
            or seal['name'] != ARTIFACT or type(seal['bytes']) is not int or not 0 < seal['bytes'] <= LIMIT
            or not isinstance(seal['sha256'], str) or not HEX.fullmatch(seal['sha256'])):
        return None
    path = Path(path).absolute()
    parent = path.parent
    root = Path(repo).resolve()
    if (path.name != 'report.json' or parent.parent != root / 'data/runtime/smoke-results/timed-qualification'
            or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z', parent.name)
            or (parent / 'dex-contracts.log').relative_to(root).as_posix() != str(gate.get('log')).replace('\\', '/')):
        return None
    artifact = parent / 'dex-contracts.child-reports' / ARTIFACT
    try:
        meta = artifact.lstat()
        if (artifact.resolve(strict=True) != artifact or not stat.S_ISREG(meta.st_mode)
                or getattr(meta, 'st_file_attributes', 0) & 0x400 or meta.st_size != seal['bytes']):
            return None
        with artifact.open('rb') as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) != seal['bytes'] or sha(raw) != seal['sha256']:
            return None
        obj = json.loads(raw, object_pairs_hook=unique_fields)
        if (not isinstance(obj, dict) or set(obj) != {'schema', 'logicalArgv', 'testsRun', 'outcomes'}
                or obj['schema'] != SCHEMA or obj['logicalArgv'] != ARGV
                or not isinstance(obj['outcomes'], dict)):
            return None
        names = test_population(list(obj['outcomes']), obj['testsRun'])
        if not all(obj['outcomes'][name] in ('PASS', 'SKIPPED', 'EXPECTED_FAILURE') for name in names):
            return None
        log = read_bounded(parent / 'dex-contracts.log')
        if sha(log) != gate.get('logSha256'):
            return None
        counts = Counter(obj['outcomes'].values())
        if sealed_unittest_summary(log) != (obj['testsRun'], counts['SKIPPED'], counts['EXPECTED_FAILURE']):
            return None
    except (OSError, RecursionError, RuntimeError, TypeError, ValueError):
        return None
    return dict(scope='SEALED_NAMED_DEX_OUTCOMES', artifactSha256=seal['sha256'],
                testsRun=obj['testsRun'], outcomes=obj['outcomes'],
                assertionSensitivity=False, statementCoverage=False, wholeClauseCarried=False)


def _finite_named_loop_suite(method, statement):
    """Written checks in nonempty literal loops; never infer an executed iteration."""
    import ast
    from relationships import python_binding_obscured

    if not isinstance(statement,ast.For) or statement.orelse:
        return ()
    iterator=statement.iter
    if isinstance(iterator,ast.Name):
        name=iterator.id
        assignments=[node for node in method.body if node.lineno<statement.lineno and isinstance(node,ast.Assign)
                     and len(node.targets)==1 and isinstance(node.targets[0],ast.Name) and node.targets[0].id==name]
        if len(assignments)!=1 or sum(isinstance(node,ast.Name) and node.id==name for node in ast.walk(method))!=2:
            return ()
        owner,=assignments
        remainder=ast.Module(body=[node for node in method.body if node is not owner],type_ignores=[])
        if python_binding_obscured(remainder,name) or any(
                isinstance(arg,ast.arg) and arg.arg==name for arg in ast.iter_child_nodes(method.args)):
            return ()
        iterator=owner.value
    if isinstance(iterator,(ast.Tuple,ast.List)) and 0<len(iterator.elts)<=32 and not any(
            isinstance(item,ast.Starred) for item in iterator.elts):
        return statement.body
    return ()


def _unambiguous_written_assertions(text):
    """Reject lexical rebinding before using the narrower written assertion grammar."""
    import ast
    from relationships import explicit_unittest_methods, python_binding_obscured

    recognized = set(explicit_unittest_methods(text,additional_suites=_finite_named_loop_suite))
    if not recognized:
        return ()
    tree = ast.parse(text)
    explicit_writes = {(n.value.id,n.attr) for n in ast.walk(tree)
                       if isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name)
                       and isinstance(n.ctx,(ast.Store,ast.Del))}
    for n in ast.walk(tree):
        if not isinstance(n,ast.Call):
            continue
        mutators=('setattr','delattr','__setattr__','__delattr__')
        callee=n.func
        reflective = ((isinstance(callee,ast.Name) and callee.id in mutators)
                      or (isinstance(callee,ast.Attribute) and callee.attr in mutators))
        if (isinstance(callee,ast.Call) and isinstance(callee.func,ast.Name)
                and callee.func.id=='getattr' and len(callee.args)>=2):
            attribute=callee.args[1]
            if not isinstance(attribute,ast.Constant):
                return ()  # A directly invoked dynamic member could be a mutator.
            reflective=isinstance(attribute.value,str) and attribute.value in mutators
        if not reflective:
            continue
        if any(isinstance(a,ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords):
            return ()  # Expanded mutation cannot be assigned to one written binding.
        if len(n.args)>=2 and isinstance(n.args[0],ast.Name):
            name=n.args[1]
            explicit_writes.add((n.args[0].id,name.value if isinstance(name,ast.Constant) and isinstance(name.value,str) else None))
        elif n.keywords or (isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Name)):
            return ()  # An unsupported bound/keyword mutation is not a uniqueness proof.
    result=[]
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef):
            continue
        outside=ast.Module(body=[n for n in tree.body if n is not cls],type_ignores=[])
        if python_binding_obscured(outside,cls.name):
            continue
        for method in cls.body:
            if not isinstance(method,ast.FunctionDef):
                continue
            key=(cls.name,method.name,method.lineno)
            if key not in recognized or (cls.name,method.name) in explicit_writes or (cls.name,None) in explicit_writes:
                continue
            members=ast.Module(body=[n for n in cls.body if n is not method],type_ignores=[])
            if not python_binding_obscured(members,method.name):
                result.append(key)
    return tuple(sorted(result))


def _written_name_correspondence(repo, head, named):
    """Join written assertion candidates to sealed names, not executed source locations."""
    from cell_review import canonical
    from snapshot import blob_prefixes, snapshot

    outcomes = named['outcomes']
    targets = {}
    for name in outcomes:
        if match := re.fullmatch(r'(test_[A-Za-z0-9_]+)\.([A-Za-z_][A-Za-z0-9_]*)\.(test[A-Za-z0-9_]*)', name):
            module, cls, method = match.groups()
            targets.setdefault(f'tools/dex/{module}.py', {})[(cls,method)] = name
    if not targets or len(targets)>128:
        return None
    _, _, entries = snapshot(repo,head)
    supported = [e for e in entries if e.path in targets and e.mode in ('100644','100755')]
    sources = blob_prefixes(repo,supported,limit=256*1024,prefix_lines=None)
    files, matched = [], 0
    for entry in supported:
        lines, _ = sources.get(entry.oid,(None,None))
        if lines is None:
            continue
        methods = _unambiguous_written_assertions('\n'.join(lines))
        rows = [(name,line,outcomes[name]) for cls,method,line in methods
                if (name:=targets[entry.path].get((cls,method)))]
        if not rows:
            continue
        matched += len(rows)
        files.append(dict(path=entry.path,revision=entry.oid,mode=entry.mode,
                          matchedCases=len(rows),outcomes=dict(Counter(outcome for _,_,outcome in rows)),
                          nameLineOutcomeSha256=sha(canonical(rows))))
    return dict(scope='SEALED_NAMES_MATCH_WRITTEN_ASSERTIONS', artifactSha256=named['artifactSha256'],
                totalNames=len(outcomes),matchedNames=matched,unmatchedNames=len(outcomes)-matched,
                files=files,sourceExecutionAttested=False,assertionSensitivity=False,wholeClauseCarried=False)


def verify_retained_named_run(view, binding):
    """Reopen the exact installed selection, report, log and named sidecar."""
    from qualification_evidence import gate_results

    engineering={}
    gate_results(view.repo,dict(commit=view.commit,tree=view.tree),binding,engineering=engineering)
    result=engineering.get(binding[1],{})
    require(result.get('namedDexOutcomes',{}).get('scope')=='SEALED_NAMED_DEX_OUTCOMES',
            'Retained run has no verified exact named DEX outcomes')
    return dict(result,reportSha256=binding[1])


def project_advisory_case_receipts(view, entries, cases, *, retained=None):
    """A reported name is never a substitute for the selected verified run."""
    from unittest_observations import named_fixture_engineering_gates

    pending=[row for row in cases if row['namedExecution'] in
             ('NO_BOUND_NAMED_RECEIPT','NAMED_ROUTE_UNESTABLISHED')]
    if not pending:
        return
    if retained is None and not isinstance(getattr(view,'summary',None),dict):
        return
    evidence=(retained,) if retained is not None else named_fixture_engineering_gates(view)
    matches=_case_pass_references(view,entries,pending,evidence)
    for row in pending:
        if pin:=matches.get((row.get('entry'),row.get('case'))):
            if retained is not None:
                row.update(namedExecution='CONFIRMED_RETAINED_DEX_NAMED_PASS',namedReceipt=pin,
                           nextProof='REVIEW_INDEPENDENT_EFFECT_TO_EXACT_CASE')
            else:
                row.update(namedExecution='REPORTED_DEX_NAMED_PASS_MATCH',reportedReceipt=pin,
                           nextProof='CONFIRM_RETAINED_DEX_NAMED_RECEIPT')


def _attested_named_gates(view, evidence_rows):
    """Shared exact source, selection and sealed-artifact boundary for advisory names."""
    for gate in evidence_rows:
        if not isinstance(gate, dict):
            continue
        evidence, command = gate.get('namedDexOutcomes'), gate.get('commandEvidence')
        if (not isinstance(evidence, dict) or not isinstance(command, dict)
                or (gate.get('commit'), gate.get('tree')) != (view.commit, view.tree)
                or gate.get('scope') != 'RECORDED_AFFECTED_ENGINEERING_GATE_ONLY'
                or gate.get('recordedOutcome') != 'EXECUTED_PASS' or gate.get('releaseQualification') is not False
                or command.get('selectionAttestation') != 'VERIFIED_AFFECTED_SELECTION'
                or command.get('logicalArgv') != ARGV or evidence.get('scope') != 'SEALED_NAMED_DEX_OUTCOMES'
                or any(evidence.get(key) is not False for key in
                       ('assertionSensitivity', 'statementCoverage', 'wholeClauseCarried'))):
            continue
        report, artifact = gate.get('reportSha256'), evidence.get('artifactSha256')
        outcomes = evidence.get('outcomes')
        if (not all(isinstance(pin, str) and HEX.fullmatch(pin) for pin in (report, artifact))
                or not isinstance(outcomes, dict) or type(evidence.get('testsRun')) is not int
                or not 0 < len(outcomes) == evidence['testsRun'] <= MAX_PYTHON_TESTS):
            continue
        yield gate,report,artifact,outcomes


def _case_pass_references(view, entries, cases, evidence_rows):
    """Match named passes to a direct written assertion, never source execution."""
    from pathlib import PurePosixPath

    gates=[(report,artifact,outcomes) for _,report,artifact,outcomes in _attested_named_gates(view,evidence_rows)]
    if not gates:
        return {}

    written, matches = {}, {}
    for case in cases:
        path, name = case.get('entry'), case.get('case')
        if (not isinstance(path, str) or not re.fullmatch(r'tools/dex/test_[A-Za-z0-9_]+\.py', path)
                or not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_]\w*\.test\w*', name, re.ASCII)):
            continue
        entry = entries.get(path)
        if (entry is None or entry.kind != 'blob' or entry.mode not in ('100644', '100755')
                or type(entry.size) is not int or not 0 < entry.size <= 256 * 1024):
            continue
        qualified = PurePosixPath(path).stem + '.' + name
        passes = sorted((report, artifact) for report, artifact, outcomes in gates
                        if outcomes.get(qualified) == 'PASS')
        if not passes:
            continue
        if path not in written:
            try:
                source = git(view.repo, 'cat-file', 'blob', entry.oid).decode('utf-8-sig')
                written[path] = {cls + '.' + method for cls, method, _ in _unambiguous_written_assertions(source)}
            except (CalledProcessError, OSError, ValueError, RuntimeError):
                written[path] = set()
        if name in written[path]:
            report, artifact = passes[0]
            matches[path, name] = dict(reportSha256=report, artifactSha256=artifact)
    return matches


def named_test_entry_execution(view, entry, *, retained=None):
    """Read an existing written/sealed correspondence as an entry result, not target coverage."""
    from unittest_observations import named_fixture_engineering_gates

    path,size=getattr(entry,'path',None),getattr(entry,'size',None)
    if (not isinstance(path,str) or not re.fullmatch(r'tools/dex/test_[A-Za-z0-9_]+\.py',path)
            or type(size) is not int or not 0<size<=256*1024
            or entry.kind!='blob' or entry.mode not in ('100644','100755')):
        return None
    if retained is None and not isinstance(getattr(view,'summary',None),dict):
        return None
    evidence=(retained,) if retained is not None else named_fixture_engineering_gates(view)
    prefix=entry.path.rsplit('/',1)[-1][:-3]+'.'
    matches=[]
    for gate,report,artifact,outcomes in _attested_named_gates(view,evidence):
        written=gate.get('writtenNamedCaseCorrespondence')
        if (not isinstance(written,dict) or written.get('scope')!='SEALED_NAMES_MATCH_WRITTEN_ASSERTIONS'
                or written.get('artifactSha256')!=artifact or written.get('totalNames')!=len(outcomes)
                or any(written.get(key) is not False for key in
                       ('sourceExecutionAttested','assertionSensitivity','wholeClauseCarried'))):
            continue
        files=written.get('files')
        if not isinstance(files,list) or len(files)>128:
            continue
        rows=[row for row in files if isinstance(row,dict) and row.get('path')==entry.path]
        if len(rows)!=1:
            continue
        row=rows[0]
        pin,counts,matched=(row.get('nameLineOutcomeSha256'),row.get('outcomes'),row.get('matchedCases'))
        if ((row.get('revision'),row.get('mode'))!=(entry.oid,entry.mode)
                or not isinstance(pin,str) or not HEX.fullmatch(pin)
                or not isinstance(counts,dict) or not counts or type(matched) is not int
                or any(k not in ('PASS','SKIPPED','EXPECTED_FAILURE') or type(v) is not int or v<=0 for k,v in counts.items())):
            continue
        recorded=Counter(value for name,value in outcomes.items()
                         if isinstance(value,str) and isinstance(name,str) and name.startswith(prefix))
        if sum(counts.values())!=matched or any(n>recorded[s] for s,n in counts.items()):
            continue
        matches.append((report,dict(entry=entry.path,revision=entry.oid,mode=entry.mode,
            reportSha256=report,artifactSha256=artifact,nameLineOutcomeSha256=pin,matchedCases=matched,
            namedOutcomes=counts,unmatchedRecordedEntryNames=sum(recorded.values())-matched)))
    if matches:
        _,result=min(matches,key=lambda item:item[0])
        return dict(result,scope='WRITTEN_TEST_ENTRY_AND_NAMED_RESULTS_ONLY',
                    state='CONFIRMED_RETAINED_DEX_TEST_ENTRY' if retained is not None else 'REPORTED_DEX_TEST_ENTRY',
                    nextProof='REVIEW_INDEPENDENT_EFFECT_TO_EXACT_ENTRY_CASES' if retained is not None
                    else 'CONFIRM_RETAINED_DEX_TEST_ENTRY_RECEIPT',
                    sourceExecutionAttested=False,targetCoverage=False,assertionSensitivity=False,wholeClauseCarried=False)


def report_named_evidence(repo, head, path, gates, witness):
    from manifest_observations import asset_audit_receipt
    from unittest_observations import guardrail_named_cases
    guard, dex = gates
    evidence = guardrail_named_cases(repo, head, path, guard)
    if audit := asset_audit_receipt(repo, head, path, guard):
        evidence['assetManifestVmOnly' if audit.get('assetRelationshipsEstablished') is False else 'assetVersionAudit'] = audit
    return dict(evidence,**_dex_named_evidence(repo,head,path,dex,witness))


def _dex_named_evidence(repo, head, path, dex, witness):
    evidence = {}
    if named := _named_outcomes(repo, path, dex, witness):
        evidence['namedDexOutcomes'] = named
        try:
            written = _written_name_correspondence(repo,head,named)
        except (CalledProcessError, OSError, ValueError, RuntimeError):
            written = None  # Optional correspondence must not remove a valid sealed outcome.
        if written is not None:
            evidence['writtenNamedCaseCorrespondence'] = written
    return evidence


def written_cli_vitality_subjects(row, source, view, blob_sizes, observation, linked):
    """Project a narrow authored CLI output assertion into the existing case join."""
    from pathlib import PurePosixPath
    from python_assertion_bindings import dex_cli_dispatches, written_dex_cli_outputs
    from relationships import resolve
    from snapshot import git

    path=PurePosixPath(row['path'])
    cli='tools/dex/dex.py'
    if (path.parent.as_posix()!='tools/dex' or path.suffix!='.py' or not hasattr(source,'arguments')
            or not hasattr(view,'relationship_rows') or source.exact.get(str(path),{}).get('oid')!=row.get('revision')
            or source.exact.get(cli,{}).get('mode')!='100644' or blob_sizes.get(cli,262145)>262144
            or resolve(source.exact,cli,path.stem)!=[str(path)]):
        return {},()
    peers=[candidate for candidate in view.relationship_rows(row['id'],'consumer',65)
           if candidate['path'].startswith('tools/dex/test_') and candidate['relationship']=='python-import-candidate']
    if not peers:
        return {},()
    repo=source.arguments[0]
    def read(file):
        return git(repo,'cat-file','blob',source.exact[file]['oid']).decode('utf-8-sig')
    dispatch=dex_cli_dispatches(read(cli),path.stem)
    if not dispatch:
        return {},()
    anchors={cli,'tools/dex/python_assertion_names.py','tools/dex/python_assertion_bindings.py','tools/dex/relationships.py',
             'tools/dex/documentation_observations.py','tools/dex/named_unittest_evidence.py','tools/dex/named_case_evidence.py'}
    for owner in sorted(anchors):
        source.verify_policy(owner)
    results,files={},set()
    for candidate in peers[:12]:
        file=candidate['path']
        exact=source.exact.get(file,{})
        if (PurePosixPath(file).parent!=path.parent or exact.get('mode') not in ('100644','100755')
                or exact.get('oid')!=candidate['revision'] or blob_sizes.get(file,262145)>262144):
            continue
        try:
            routes=written_dex_cli_outputs(read(file),dispatch)
        except (CalledProcessError, OSError, ValueError, RuntimeError, RecursionError):
            continue
        for bond in routes:
            if len(results)>=12:
                break
            case=bond['case']
            label=f"Verify {case} checks {bond['artifact']}:{bond['field']} via the written {bond['command']} dispatch."
            if len(label)>240 or any(unit[:2]==(file,label) for unit in results.values()):
                continue
            results[f'written-cli-output-{len(results)+1}']=(file,label,
                observation('PASS',f"Written command at line {bond['commandLine']}, CLI dispatch at line {bond['dispatchLine']}, "
                            f"artifact assertion at line {bond['assertionLine']}. Actual command execution, output effect, "
                            "sensitivity and whole-clause coverage are not established by this authored route."))
            linked.setdefault(file,set()).add(case)
            files.add(file)
    return results,tuple(sorted(files|anchors)) if results else ()

# A shared parser test is not a test of the complete configuration or gate.
_CONFIG_PARSER = 'tools/qualification/eveos_qualification_manifest.py'
_CONFIG_TEST = 'tools/dex/test_catalog_observations.py'
_CONFIG_CASE = 'WrittenPathPresence.test_qualification_config_rejects_nested_duplicate_fields'
_CONFIG_TIMED = 'tools/qualification/eveos_timed_qualification_execution.py'
CONFIG_VITALITY_ROUTES = {
    'tools/qualification/eveos_qualification_manifest.v3.json': (_CONFIG_PARSER, 'manifest loader'),
    'tools/dex/qualification_observations.json': (_CONFIG_TIMED, 'timed capture-policy reader'),
}
_CONFIG_ROUTE_PINS = {
    _CONFIG_PARSER: '89c72feebfa6b03f7e7294daafb303d6e3b237b6',
    _CONFIG_TIMED: '520d81764c804a5c63d7f1e15a021264efaf7199',
    _CONFIG_TEST: '16e87fba12969edba44981a791b3ec4afaae78a9',
}


def written_config_vitality_subjects(row, source, blob_sizes, observation, linked):
    """Bind one written parser rejection to the exact source-pinned caller boundary."""
    path = row['path']
    route = CONFIG_VITALITY_ROUTES.get(path)
    if not route or not hasattr(source,'exact'):
        return {},()
    entry, role = route
    exact = source.exact
    if (exact.get(path)!=dict(mode='100644',oid=row.get('revision'))
            or not 0<blob_sizes.get(path,0)<=512*1024):
        return {},()
    owners = {_CONFIG_TEST,_CONFIG_PARSER,entry}
    if any(exact.get(name)!=dict(mode='100644',oid=_CONFIG_ROUTE_PINS[name]) for name in owners):
        return {},()
    policy = ('tools/dex/named_case_evidence.py','tools/dex/named_unittest_evidence.py')
    for name in policy:
        source.verify_policy(name)
    linked.setdefault(_CONFIG_TEST,set()).add(_CONFIG_CASE)
    return {'written-config-shared-parser-rejection':(_CONFIG_TEST,
        f'Check the written duplicate-field rejection assertion used by the {role}.',
        observation('PASS','This named case checks the shared parser on synthetic input. '
                    'It does not execute the configured gate, validate its fields or establish whole-clause coverage.'))},(
        path,*sorted(owners),*policy)
