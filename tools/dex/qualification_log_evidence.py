"""Add an optional sealed-log witness without promoting report assertions."""
from io import BytesIO, TextIOWrapper
from pathlib import Path
import re
from cell_review import HEX, read_bounded, sha

MARKER=re.compile(r'^(?:[A-Z][A-Z0-9_]{5,100})(?=\s|$)')
CAPTURE=re.compile(r'DEX_QUALIFICATION_CAPTURE ([a-z0-9-]{2,64}) ([0-9a-f]{64})')


def fixture_log_readback(repo, report_path, gate, policies):
    """Compare registered tokens using the runner's line grammar and log seal."""
    pin=gate.get('logSha256')
    label=gate['gate']
    if pin is None:
        return dict(state='UNSEALED_REPORT')
    if not isinstance(pin,str) or not HEX.fullmatch(pin):
        return dict(state='CONTRADICTED_LOG_SEAL')
    if report_path is None or not re.fullmatch(r'[a-z0-9][a-z0-9-]*',label):
        return dict(state='UNAVAILABLE_GATE_LOG')
    root=Path(repo).resolve()
    report=Path(report_path).absolute()
    log=report.with_name(label+'.log')
    if (report.name!='report.json' or log.parent.parent!=root/'data/runtime/smoke-results/timed-qualification'
            or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z',log.parent.name)
            or str(gate.get('log')).replace(chr(92),'/')!=log.relative_to(root).as_posix()):
        return dict(state='UNAVAILABLE_GATE_LOG')
    try:
        raw=read_bounded(log)
    except (OSError, RuntimeError, ValueError):
        return dict(state='UNAVAILABLE_GATE_LOG')
    if sha(raw)!=pin:
        return dict(state='CONTRADICTED_LOG_SEAL')
    registered={name:p for name,p in policies.items() if p['gate']==label}
    tokens={p['marker'] for p in registered.values()}
    collectors={name for name,p in registered.items() if p.get('collector')}
    markers,captures=set(),set()
    with TextIOWrapper(BytesIO(raw),encoding='utf-8',errors='replace') as log_lines:
        for line in log_lines:
            if (marker:=MARKER.match(line)) and marker[0] in tokens:
                markers.add(marker[0])
            if (capture:=CAPTURE.fullmatch(line.rstrip('\r\n'))) and capture[1] in collectors:
                captures.add(capture.groups())
    expected={(row['fixture'],row['sha256']) for row in gate.get('qualificationCaptures',())}
    if markers!=set(gate['qualificationObservationMarkers']) or captures!=expected:
        return dict(state='CONTRADICTED_LOG_TOKENS',logSha256=pin)
    return dict(state='MATCHED_SEALED_GATE_LOG',logSha256=pin,captures=dict(sorted(captures)))


def fixture_report_matches(reports, readbacks, name, policy):
    """Keep reported legacy contracts and exact log correspondence in separate fields."""
    label,marker=policy['gate'],policy['marker']
    result=[]
    for pin,(gates,_,profile,_) in sorted(reports.items()):
        if marker not in gates.get(label,()):
            continue
        row=dict(sha256=pin,profile=profile)
        if witness:=readbacks[pin].get(label):
            row['fixtureLogEvidence']={key:value for key,value in witness.items() if key!='captures'}
            if capture:=witness.get('captures',{}).get(name):
                row['fixtureLogEvidence']['reportedCaptureSha256']=capture
        result.append(row)
    return result



def fixture_contract_kind(matches):
    """Preserve historical release contract semantics, not unconfirmed affected credit."""
    if any(row['profile'] in ('release','verify') or (
            row['profile']=='affected' and row.get('fixtureLogEvidence',{}).get('state')=='MATCHED_SEALED_GATE_LOG')
           for row in matches):
        return 'VALIDATED_FIXTURE_CONTRACT'
    return 'REPORTED_FIXTURE_CONTRACT_ONLY'


def partition_fixture_contracts(contracts):
    confirmed,reported={},{}
    for path,rows in contracts.items():
        for row in rows:
            target=confirmed if row['evidenceKind']=='VALIDATED_FIXTURE_CONTRACT' else reported
            target.setdefault(path,[]).append(row)
    return confirmed,reported


def affected_log_comparator(repo, earlier, current):
    """Separate the log reader's Git identity from registered execution inputs."""
    from functools import cache
    from subprocess import CalledProcessError
    from snapshot import git

    path = 'tools/dex/qualification_log_evidence.py'

    @cache
    def reader(commit):
        if repo is None or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
            return None
        try:
            raw = git(repo, 'ls-tree', '-z', commit, '--', path)
        except (OSError, CalledProcessError):
            return None
        match = re.fullmatch(rb'(100644|100755) blob ([0-9a-f]{40})\t' + re.escape(path.encode()) + rb'\0', raw)
        return dict(mode=match[1].decode(), oid=match[2].decode()) if match else None

    def evidence_basis(contract):
        reports = contract.get('qualificationReports', ())
        if any(r['profile'] in ('release', 'verify') for r in reports):
            return 'existing'
        affected = [r.get('fixtureLogEvidence', {}) for r in reports if r['profile'] == 'affected']
        if not affected:
            return 'existing'
        return 'affected' if any(w.get('state') == 'MATCHED_SEALED_GATE_LOG' and
            isinstance(w.get('logSha256'), str) and HEX.fullmatch(w['logSha256'])
            for w in affected) else 'unverified'

    def compare(prior, now):
        before, after = map(evidence_basis, (prior, now))
        if 'unverified' in (before, after):
            return 'EVIDENCE_READER_UNVERIFIED', dict(affectedLogReaderCheck='AFFECTED_LOG_READER_UNVERIFIED')
        if before != after:
            return 'DIFFERENT_EVIDENCE_BASIS', {}
        if before == 'existing':
            return 'SAME_INPUTS', {}
        old, new = (reader(getattr(view, 'commit', None)) for view in (earlier, current))
        if old is None or new is None:
            state, check = 'EVIDENCE_READER_UNVERIFIED', 'AFFECTED_LOG_READER_UNVERIFIED'
        elif old != new:
            state, check = 'CHANGED_EVIDENCE_READER', 'AFFECTED_LOG_READER_CHANGED'
        else:
            state, check = 'SAME_INPUTS', 'EXACT_AFFECTED_LOG_READER_UNCHANGED'
        return state, dict(affectedLogReaderCheck=check, priorAffectedLogReader=old, affectedLogReader=new)
    return compare


def combined_named_gate(repo, head, path, report):
    """Verify only the named DEX leaf of a complete fresh cumulative plan."""
    import json
    from cell_review import unique_fields
    from snapshot import git
    from named_unittest_evidence import _dex_named_evidence
    from cohort_packet import RELEASE_MANIFEST
    from role_obligations import affected_dex_command
    gates = report['gates']
    labels, meta = [g.get('gate') for g in gates], report.get('metadata')
    counts = tuple(report.get(k) for k in ('expectedGates','observedGates','executedChecks','reusedChecks'))
    if (tuple(report.get(k) for k in ('profile','status','qualificationScope')) != ('affected','PASS','partial')
            or report.get('releaseEligible') is not False or report.get('dependencyClosureComplete') is not True
            or not isinstance(meta,dict) or not isinstance(meta.get('changedFiles'),list)
            or not all(isinstance(p,str) for p in meta['changedFiles'])
            or not (3 <= len(gates) <= 32 or labels==['fast','dex-contracts'])
            or any(type(n) is not int for n in counts)
            or counts != (len(gates),len(gates),len(gates),0) or labels.count('dex-contracts') != 1
            or not all(isinstance(label,str) for label in labels) or len(set(labels)) != len(labels)
            or any((g.get('status'),g.get('execution')) != ('PASS','executed')
                   or type(g.get('exitCode')) is not int or g['exitCode'] != 0 for g in gates)):
        return {}
    manifest = json.loads(git(repo,'show',f'{head}:{RELEASE_MANIFEST}'),object_pairs_hook=unique_fields)
    skipped = [dict(gate=g['id'],reason='not selected by affected profile') for g in manifest['gates'] if g['id'] not in labels]
    if report.get('skippedChecks') != skipped: return {}
    witness = affected_dex_command(repo,head,report)
    if not witness or witness['selectionAttestation'] != 'VERIFIED_AFFECTED_SELECTION': return {}
    dex = gates[labels.index('dex-contracts')]
    evidence = _dex_named_evidence(repo,head,path,dex,witness)
    if not evidence.get('namedDexOutcomes'): return {}
    from current_asset_audit import enrich_fast_asset
    evidence = enrich_fast_asset(repo, head, path, report, evidence)
    return dict(evidence,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',recordedOutcome='EXECUTED_PASS',
                commandEvidence=witness, combinedNamedReadback=True, releaseQualification=False,
                statementCoverage=False,wholeClauseCarried=False,
                commit=head,tree=report['inputSourceMaterial']['tree'])


def collect_engineering(repo,head,tree,report_path,report,pin,engineering):
    from advisory_search import recorded_affected_index_gate
    from role_obligations import affected_dex_command, recorded_affected_dex_gate
    if outcome:=recorded_affected_dex_gate(report):
        if any('commandEvidence' in gate for gate in report['gates'] if gate['gate']=='dex-contracts'):
            witness=affected_dex_command(repo,head,report)
            outcome['commandAttestation']='BOUND_RECORDED_LOGICAL_COMMAND' if witness else 'UNVERIFIED_REPORT_COMMAND'
            if witness:
                outcome['commandEvidence']=witness
                if report_path and witness['selectionAttestation']=='VERIFIED_AFFECTED_SELECTION':
                    from named_unittest_evidence import report_named_evidence
                    outcome.update(report_named_evidence(repo, head, report_path, report['gates'], witness))
        engineering[pin]=dict(outcome,commit=head,tree=tree)
    elif report_path:
        outcome=recorded_affected_index_gate(repo,head,report,report_path)
        if not outcome:
            outcome=combined_named_gate(repo,head,report_path,report)
        if outcome:
            engineering[pin]=dict(outcome,commit=head,tree=tree)

    if report_path and any(g.get('nestedCaseReports') for g in report['gates']):
        witness=event_bus_case_readback(repo,head,tree,report,report_path)
        if witness:
            result=engineering.setdefault(pin,dict(scope='RECORDED_AFFECTED_EVENT_BUS_CASES_ONLY',
                gate='fast',recordedOutcome='EXECUTED_PASS',commit=head,tree=tree,
                releaseQualification=False,statementCoverage=False,wholeClauseCarried=False))
            result['eventBusCaseReceipt']=dict(witness,reportPath=Path(report_path).absolute().relative_to(Path(repo).resolve()).as_posix())

# Keep the prior same-checkout CLI and give the explicit historical checkout a
# plan-only back end using installed sources. A divergent owner abstains.
def trusted_historical_affected_plan(installed, original, head, base, env, run, executable):
    import json
    from snapshot import git
    from subprocess import PIPE

    owners=('package.json','tools/qualification/eveos_qualification_manifest.v3.json',
            'tools/qualification/eveos_timed_qualification.py',
            'tools/qualification/eveos_qualification_manifest.py',
            'tools/qualification/eveos_affected_selection.py',
            'tools/qualification/eveos_affected_passes.py',
            'tools/qualification/eveos_timed_qualification_execution.py',
            'tools/qualification/eveos_named_unittest.py',
            'tools/fixtures/fixture_catalog_reader.py','tools/fixtures/catalog.json',
            'tools/fixtures/storage/store-scripts.json',
            'tools/fixtures/storage/eveos_storage_fixture_inputs.py',
            'tools/smoke/eveos_profile_runner.mjs','tools/smoke/helpers/quiet_child_suite.js')
    owners += ('tools/qualification/eveos_qualification_owned_reports.py',)
    def identical():
        for rel in owners:
            path=installed/rel
            if path.resolve(strict=True)!=path or not path.is_file():
                return False
            if path.read_bytes().replace(b'\r\n',b'\n')!=git(original,'show',head+':'+rel).replace(b'\r\n',b'\n'):
                return False
        return True
    if any(env.get(key) for key in ("NODE_OPTIONS","NODE_PATH")) or not identical():
        return {}
    script='''
from pathlib import Path
import json,sys
installed,original,base=sys.argv[1:]
sys.path.insert(0,str(Path(installed)/"tools/qualification"))
from eveos_timed_qualification import affected_plan, validate_gate_graph, validate_manifest
from eveos_qualification_manifest import DASHBOARD_HYDRATION_TESTS
installed,original=Path(installed),Path(original)
for _,_,entry,_,_ in DASHBOARD_HYDRATION_TESTS:
    if (installed/entry).is_file()!=(original/entry).is_file():
        raise ValueError("Dashboard gate population differs")
validate_manifest()
gates,metadata=affected_plan(base,root=original)
validate_gate_graph(gates)
print(json.dumps(dict(profile="affected",gates=gates,metadata=metadata)))
'''
    result=run([executable,'-I','-B','-c',script,str(installed),str(original),base],cwd=installed,
               env=env,stdout=PIPE,stderr=PIPE,check=True,timeout=30)
    return json.loads(result.stdout) if identical() else {}

def read_affected_plan(installed, original, head, base, env, run, executable):
    if installed!=original:
        return trusted_historical_affected_plan(installed,original,head,base,env,run,executable)
    import json
    from role_obligations import AFFECTED_PLAN_ENTRY
    from subprocess import PIPE
    result=run([executable,'-E','-s','-B',str(installed/AFFECTED_PLAN_ENTRY),'--profile','affected','--base',base,'--plan'],
               cwd=installed,env=env,stdout=PIPE,stderr=PIPE,check=True,timeout=30)
    return json.loads(result.stdout)

# This receipt is an exact two-case smoke, not a marker/capture or coverage registry.
EVENT_BUS_ENTRY = 'tools/smoke/scraper_event_bus_boot_browser_smoke.mjs'
EVENT_BUS_ARGV = ['node','tools/smoke/eveos_profile_runner.mjs','--profile','fast','--scoped']
EVENT_BUS_STAGES = ('test:guardrails','smoke:regressions','smoke:capability-surfaces:release',
                    'smoke:capability-behavior','smoke:local-moe','smoke:agent-nexus','smoke:nexus-browser','smoke:watchfusion')
EVENT_BUS_PINS = {
    EVENT_BUS_ENTRY:'0e835e8abd58f5a4192eb0102971ce83dd639f13',
    EVENT_BUS_ARGV[1]:'50e6a27cd523feeb75ad2cad93d5b8405e6ba0a4',
    'tools/qualification/eveos_timed_qualification_execution.py':'ba2366f6853a63149965b94d3c7fd4fc9e8a7c63',
    'tools/smoke/helpers/quiet_child_suite.js':'c179923df63830eb4c3c0dadb3fc0b120fa68ff2',
    'js/config/manifest/scripts.parts/11-scraper.core.js':'5f1757736005708b587cec04d0607c7c99962a71',
    'js/config/manifest/scripts.parts/11-scraper.search.js':'66b72a4a9658d26ed9d1d4930ebea8a3e57a2f4e',
    'js/modules/features/scraper/core/emergency-fallbacks/components/ef-core.js':'fd678abbd9675c3bcbbcd95c530e5a47a99d5fea',
    'js/modules/features/scraper/core/global-fix-components/core.js':'3d5444085cb4c5a6f1d38a8872bde8da0780fe30',
    'js/modules/features/scraper/discovery/wikipedia-internal/wd-core.js':'a70a0d56cd529387aaedeea1720835a3cad49e97',
    'js/modules/features/scraper/utils/event-bus.js':'442e5ba7aeb0d413d243943f6a8a6a111cf4c017'}
# Retain both earlier generations; the Windows console change is a separate exact successor.
_EVENT_BUS_A13 = {**EVENT_BUS_PINS,
    'tools/qualification/eveos_timed_qualification_execution.py':'a8a84305aa9d54a096befc44098956930773773a'}
EVENT_BUS_GENERATIONS = (EVENT_BUS_PINS, _EVENT_BUS_A13,
    {**_EVENT_BUS_A13, EVENT_BUS_ARGV[1]:'ecc05b74f90493172af7a22b0fd4e2338a7040bc'})
# The desktop checkout splits case collection from scheduling. Match the entire
# producer tuple, including the local versioned declaration and both gate owners.
_DESKTOP_COLLECTOR = 'tools/qualification/eveos_qualification_owned_reports.py'
_DESKTOP_EXECUTION = 'tools/qualification/eveos_timed_qualification_execution.py'
_DESKTOP_EVENT_BUS = {**EVENT_BUS_GENERATIONS[2],
    EVENT_BUS_ARGV[1]:'e8f34fe3ac0d38466903f2280c4a8375c7af6917',
    _DESKTOP_EXECUTION:'8e74bf6e2d87a6a39af25064d689b29ea81deca3',
    _DESKTOP_COLLECTOR:'d5b950cd1606ff376de3f4ff21514197a3580eb9',
    'js/config/manifest/scripts.parts/11-scraper.core.js':'3055af9a387266810414572e38f31a69819c4241'}
_MERGED_EVENT_BUS = {**EVENT_BUS_GENERATIONS[2],
    EVENT_BUS_ARGV[1]:'e8f34fe3ac0d38466903f2280c4a8375c7af6917',
    _DESKTOP_EXECUTION:'84144a64a518c6821513ea4ac7d6a1b1a6f2e2dd',
    _DESKTOP_COLLECTOR:'3fb8ea1145b66ed60b648fcd5d42c5d5b48fc518'}
_DISCOVERY_EVENT_BUS = {**_MERGED_EVENT_BUS, EVENT_BUS_ARGV[1]:'d2b63e9805cb78ff616289de8f80c040ad95a8e0',
    'js/config/manifest/scripts.parts/11-scraper.search.js':'f115dcd685c1b0554a5e7b75df3cfca46397bdc0'}
_GRID_EVENT_BUS = {**_DISCOVERY_EVENT_BUS, 'js/config/manifest/scripts.parts/11-scraper.search.js':'e14d18fc1e9e74c6189429d9bced9e638da5ccd7'}
_MONITOR_EVENT_BUS = {**_GRID_EVENT_BUS, 'js/config/manifest/scripts.parts/11-scraper.core.js':'aacb4e66d6824720f07612acfa76e08c7f62dd9a'}
_STATUS_EVENT_BUS = {**_MONITOR_EVENT_BUS,
    'js/config/manifest/scripts.parts/11-scraper.core.js':'712453c778bec0445e1b57f6860f660050f9a84a',
    'js/config/manifest/scripts.parts/11-scraper.search.js':'9afbac6bbbd949efbb85ab23daa5bd2dc1a8bc21'}
EVENT_BUS_GENERATIONS += (_DESKTOP_EVENT_BUS, _MERGED_EVENT_BUS, _DISCOVERY_EVENT_BUS, _GRID_EVENT_BUS, _MONITOR_EVENT_BUS, _STATUS_EVENT_BUS,
    {**_STATUS_EVENT_BUS, 'js/config/manifest/scripts.parts/11-scraper.search.js':'402afbdc6d682297a2aabb2942bca6486a55b42c'})
EVENT_BUS_DERIVED = frozenset({EVENT_BUS_ARGV[1], _DESKTOP_EXECUTION, _DESKTOP_COLLECTOR})  # owner-retired pins (2026-12-24): checked against Git at head
def event_bus_owner_generation(exact):
    return (any(all(exact.get(p,{}).get('oid')==pin for p,pin in pins.items()) for pins in EVENT_BUS_GENERATIONS)
            or (all(exact.get(p,{}).get('oid')==o for p,o in _MERGED_EVENT_BUS.items() if p not in EVENT_BUS_DERIVED) and all(re.fullmatch(r'[0-9a-f]{40}',str(exact.get(p,{}).get('oid'))) for p in EVENT_BUS_DERIVED)))
EVENT_BUS_READERS = ('tools/dex/qualification_log_evidence.py','tools/dex/qualification_evidence.py',
                     'tools/dex/role_obligations.py','tools/dex/named_case_evidence.py','tools/dex/cohort_populations.py','tools/dex/producer_methods.py','tools/qualification/eveos_qualification_manifest.py',
                     'tools/qualification/eveos_timed_qualification.py','tools/qualification/eveos_affected_selection.py',
                     'tools/qualification/eveos_affected_passes.py','tools/qualification/eveos_named_unittest.py',
                     'tools/fixtures/fixture_catalog_reader.py','tools/fixtures/storage/eveos_storage_fixture_inputs.py')
_EVENT_BUS_UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'

def event_bus_case_readback(repo, head, tree, report, report_path):
    """Verify only this prospective scoped fast receipt; absence is never a passing claim."""
    import json
    from math import isfinite
    from subprocess import CalledProcessError
    from cell_review import canonical, unique_fields
    from snapshot import git
    from role_obligations import affected_dex_selection, explicit_targets, verified_qualification_traversal

    try:
        root = Path(repo).resolve()
        path = Path(report_path).absolute()
        owner = path.parent
        if (path.name != 'report.json' or owner.parent != root/'data/runtime/smoke-results/timed-qualification'
                or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z',owner.name) or owner.resolve()!=owner):
            return None
        source = report['inputSourceMaterial']
        if (report.get('schema')!='eveos.timed-qualification.v3' or report.get('inputSourceStable') is not True
                or (report['profile'],report['status'],report['qualificationScope'])!=('affected','PASS','partial')
                or report['releaseEligible'] is not False or report['dependencyClosureComplete'] is not True
                or tuple(source[k] for k in ('head','tree','status','workingChanges'))!=(head,tree,[],{})
                or sha(canonical(source).rstrip(b'\n'))!=report['inputSourceFingerprint']
                or git(root,'rev-parse',head+'^{tree}').strip().decode()!=tree):
            return None
        gates = report['gates']
        labels = [g['gate'] for g in gates]
        counts = tuple(report[k] for k in ('expectedGates','observedGates','executedChecks','reusedChecks'))
        if (not 0<len(gates)<=64 or len(set(labels))!=len(labels) or labels.count('fast')!=1
                or any(type(n) is not int for n in counts) or counts!=(len(gates),len(gates),len(gates),0)
                or any((g['status'],g['execution'])!=('PASS','executed') or type(g['exitCode']) is not int
                       or g['exitCode']!=0 for g in gates)):
            return None
        gate = gates[labels.index('fast')]
        command = gate['commandEvidence']; run = command['ownedRun']
        if (gate['qualificationNpmScript'] is not None or gate['dependencies']!=[]
                or command!={'logicalArgv':EVENT_BUS_ARGV,'freshSmokes':True,'ownedRun':run}
                or command['freshSmokes'] is not True or not re.fullmatch(re.escape(owner.name)+':'+_EVENT_BUS_UUID,run)
                or any(g.get('nestedCaseReports') for g in gates if g is not gate)):
            return None
        meta = report['metadata']; base = meta['comparisonBaseCommit']
        if (not re.fullmatch(r'[0-9a-f]{40}',base) or 'dexImpactReceiptSha256' in meta
                or git(root,'merge-base',base,head).strip().decode()!=base):
            return None
        deps = set(EVENT_BUS_PINS)|set(EVENT_BUS_READERS)|{'package.json','tools/qualification/eveos_qualification_manifest.v3.json',
                    'tools/fixtures/catalog.json','tools/fixtures/storage/store-scripts.json'}
        exact = {}
        for item in git(root,'ls-tree','-z',head,'--',*sorted(deps)).split(b'\0'):
            if not item: continue
            info, name = item.split(b'\t',1); mode, kind, oid = info.decode().split()
            if kind!='blob' or mode not in ('100644','100755'): return None
            exact[name.decode()] = dict(mode=mode,oid=oid)
        if exact.get(_DESKTOP_EXECUTION,{}).get('oid') not in {p[_DESKTOP_EXECUTION] for p in EVENT_BUS_GENERATIONS if _DESKTOP_COLLECTOR not in p}:
            deps.add(_DESKTOP_COLLECTOR)
            info, name = git(root,'ls-tree','-z',head,'--',_DESKTOP_COLLECTOR).rstrip(b'\0').split(b'\t',1)
            mode,kind,oid=info.decode().split()
            if name.decode()!=_DESKTOP_COLLECTOR or kind!='blob' or mode!='100644': return None
            exact[_DESKTOP_COLLECTOR]=dict(mode=mode,oid=oid)
        if exact.keys()!=deps or not event_bus_owner_generation(exact):
            return None
        # Bind installed readers before running the existing plan-only attestation.
        for p in EVENT_BUS_READERS:
            local = Path(__file__).resolve().parents[2]/p
            if local.read_bytes().replace(b'\r\n',b'\n')!=git(root,'cat-file','blob',exact[p]['oid']).replace(b'\r\n',b'\n'):
                return None
        package = json.loads(git(root,'show',head+':package.json'),object_pairs_hook=unique_fields)
        scripts = package['scripts']
        validator = verified_qualification_traversal(root,{p:obj['oid'] for p,obj in exact.items()},member='validate_manifest')
        manifest = json.loads(git(root,'show',head+':tools/qualification/eveos_qualification_manifest.v3.json'),object_pairs_hook=unique_fields)
        validated = validator(manifest,package) if validator else {}
        if any(key not in source or validated.get(key)!=source[key] for key in ('manifestIdentity','coverageGraphIdentity')):
            return None
        if any(key in scripts for key in ('presmoke:regressions','postsmoke:regressions')):
            return None
        traversal = verified_qualification_traversal(root,{p:obj['oid'] for p,obj in exact.items()})
        if traversal is None or explicit_targets(scripts['smoke:regressions']) is None:
            return None
        records,_ = traversal(['smoke:regressions'],scripts)
        leaf = [row for row in records if row['kind']=='command' and EVENT_BUS_ENTRY in row['id']]
        if leaf!=[dict(kind='command',id='node '+EVENT_BUS_ENTRY,trail=['smoke:regressions','command:4'])]:
            return None
        dex = next((g for g in gates if g['gate']=='dex-contracts'),None)
        selection = dict(comparisonBaseCommit=base)
        if dex: selection['logicalArgv']=dex['commandEvidence']['logicalArgv']
        if affected_dex_selection(root,head,report,selection,fast_command=EVENT_BUS_ARGV)!='VERIFIED_AFFECTED_SELECTION':
            return None
        log = owner/'fast.log'
        if (str(gate['log']).replace(chr(92),'/')!=log.relative_to(root).as_posix()
                or sha(read_bounded(log))!=gate['logSha256']):
            return None
        directory = owner/'fast.child-reports'
        if directory.resolve()!=directory or not directory.is_dir(): return None
        def sealed(rows, name, fields):
            matches = [r for r in rows if r.get('name')==name]
            files = sorted(directory.glob(name+'-*.json'))
            if len(matches)!=1 or len(files)!=1: raise ValueError('Ambiguous owned receipt')
            row, file = matches[0], files[0]
            if (not re.fullmatch(re.escape(name)+'-'+_EVENT_BUS_UUID+r'\.json',file.name)
                    or str(row['path']).replace(chr(92),'/')!=file.relative_to(root).as_posix()):
                raise ValueError('Wrong owned receipt path')
            raw = read_bounded(file)
            if type(row['bytes']) is not int or not 0<len(raw)<=2*1024*1024 or len(raw)!=row['bytes'] or sha(raw)!=row['sha256']:
                raise ValueError('Wrong owned receipt seal')
            doc = json.loads(raw,object_pairs_hook=unique_fields)
            if doc['ownedRun']!=run or any(doc[k]!=row[k] for k in fields):
                raise ValueError('Wrong run or summary')
            return doc,row['sha256']
        cases,case_pin = sealed(gate['nestedCaseReports'],'scraper-event-bus-boot',
                                 ('schema','name','status','ok','activeFallback','cases'))
        timing,timing_pin = sealed(gate['nestedReports'],'smoke-profile-fast',('name','totalSeconds','results'))
        if (len(gate['nestedCaseReports'])!=1 or cases['schema']!='eveos.scraper-event-bus-cases.v1'
                or cases['status']!='PASS' or cases['ok'] is not True or cases['activeFallback'] is not None
                or set(cases)!={'schema','name','status','ok','activeFallback','cases','ownedRun'} or cases['cases']!=[dict(fallback=f,preservedListeners=True,aliases=True,errors=0)
                    for f in ('normal','emergency')]
                or any(type(c['errors']) is not int or c['preservedListeners'] is not True or c['aliases'] is not True
                       for c in cases['cases'])
                or timing['schema']!='eveos.quiet-child-suite.v1' or timing['ok'] is not True
                or set(timing)!={'schema','name','ok','totalSeconds','results','ownedRun'}
                or type(timing['totalSeconds']) not in (int,float) or not isfinite(timing['totalSeconds']) or timing['totalSeconds']<0
                or tuple(r['id'] for r in timing['results'])!=EVENT_BUS_STAGES
                or any(r['runtime']!='npm' or type(r['exitCode']) is not int or r['exitCode']!=0
                       or type(r['seconds']) not in (int,float) or not isfinite(r['seconds']) or r['seconds']<0
                       for r in timing['results'])):
            return None
        return dict(scope='RECORDED_EVENT_BUS_CASES_ONLY',caseNames=['normal','emergency'],caseSha256=case_pin,
                    timingSha256=timing_pin,logSha256=gate['logSha256'],ownedRun=run,dependencies=exact,
                    assertionSensitivity=False,statementCoverage=False,wholeClauseCarried=False)
    except (KeyError,TypeError,AttributeError,ValueError,OSError,RuntimeError,CalledProcessError):
        return None
