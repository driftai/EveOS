"""Exact bounded Test Vitality subject continuity; no independent decision carry.

The native scorecard and cohort evaluator remain the evidence owners.  This
module compares their member identities and binds one reviewed written effect
route.  It neither registers another population nor authenticates receipts.
"""
import re
from collections import Counter
from clause_evidence import canonical, require, sha
METHODS = ('direct-fixture-results', 'native-qualification-contract')
TEST_PATH = 'tools/dex/test_clause_evidence.py'
EFFECT_UNIT = 'governed-effect-cross-cell-coverage-loss'
EFFECT_PREFIX = 'governed-effect-'
CASE = 'Tests.test_equal_reported_totals_do_not_hide_which_cell_lost_coverage'
CASE_BLOB = '3d79eb52bcd8940056272ce37322a5a954494145'
SUCCESSOR_CASE_BLOB = '4dcf1212a555d96d988e43e7194f07e1c56d4e38'
SUCCESSOR_CASE_BLOBS = (SUCCESSOR_CASE_BLOB, 'fbc060fe62a21e41160bcfeb7f4e75808f37bee3')
SUCCESSOR_INPUTS_SHA256 = '1ca63c13b2c9aa1ed3effeb141221bd277989d427975df2cb53b5fd073c20295'
POLICY = 'tools/dex/governed_subjects.py'
# Bounded written route and its existing evaluators, not a full execution closure.
EFFECT_INPUTS = tuple(sorted({TEST_PATH, POLICY, *('tools/dex/'+name for name in (
    'clause_evidence.py', 'advisory_health.py', 'cell_review.py', 'ledger_genesis.py',
    'role_obligations.py', 'named_case_evidence.py', 'named_unittest_evidence.py',
    'producer_methods.py', 'cohort_populations.py', 'qualification_evidence.py',
    'snapshot.py', 'cohort_packet.py', 'cohort_admission.py'))}))
def digest(value):
    return sha(canonical(value))

def valid_hex(value, lengths=(64,)):
    return isinstance(value, str) and len(value) in lengths and re.fullmatch('[0-9a-f]+', value) is not None


def regular(obj):
    return (isinstance(obj, dict) and set(obj)=={'mode','oid'} and obj['mode'] in ('100644','100755')
            and valid_hex(obj['oid'], (40,64)))


def effect_binding(exact, cell=None):
    """One explicit authored effect, not every assertion in the test entry.

    The full written-entry blob is deliberately pinned. A new test revision
    requires a fresh mapping; even byte-identical restored dependencies do not
    renew execution or sensitivity evidence. Missing dependencies stay open.
    """
    dependencies = {path:exact[path] for path in EFFECT_INPUTS if regular(exact.get(path))}
    missing = sorted(set(EFFECT_INPUTS)-dependencies.keys())
    recognized = dependencies.get(TEST_PATH, {}).get('oid')==CASE_BLOB
    successor = (not missing and dependencies[TEST_PATH]['mode']=='100644'
                 and dependencies[TEST_PATH]['oid'] in SUCCESSOR_CASE_BLOBS and digest({p:v for p,v in dependencies.items() if p not in (POLICY,TEST_PATH)})==SUCCESSOR_INPUTS_SHA256)
    body = dict(unit=EFFECT_UNIT, cell=cell, entry=TEST_PATH, case=CASE,
        mechanism='tools/dex/clause_evidence.py:measurement_coverage_comparison',
        effect='Equal aggregate counts must not conceal loss of recorded coverage on a specific cell.',
        dependencies=dependencies, missingDependencies=missing,
        absentPaths=sorted(set(EFFECT_INPUTS)-exact.keys()),
        unavailableObjects={path:exact[path] for path in missing if path in exact},
        writtenBinding='BOUND_EXACT_WRITTEN_CASE' if recognized and not missing else
        'BOUND_EXACT_SUCCESSOR_WRITTEN_CASE' if successor else 'UNRESOLVED_WRITTEN_BINDING')
    return dict(body, bindingSha256=digest(body), result='UNKNOWN',
                execution='NOT_ESTABLISHED_BY_WRITTEN_BINDING', sensitivity='NOT_ESTABLISHED',
                wholeClauseCarried=False)

def effect_contract(binding):
    return dict(path=TEST_PATH, contract='Review exact cross-cell coverage-loss effect; binding '+binding['bindingSha256']+'.')


def producer_effect(row, source, observation):
    """Project the existing exact case into ordinary producer planning."""
    if row.get('path')!=TEST_PATH or not hasattr(source,'exact') or POLICY not in source.exact:
        return {},()
    require(source.exact.get(TEST_PATH,{}).get('oid')==row.get('revision'), 'Governed test entry is stale')
    source.verify_policy(POLICY)
    binding=effect_binding(source.exact,row['id'])
    contract=effect_contract(binding)
    return {EFFECT_UNIT:(TEST_PATH,contract['contract'],observation('UNKNOWN',
        'Exact written effect mapping is bounded; independent effect attribution, execution and sensitivity remain open.'))}, tuple(binding['dependencies'])


def native_effect(target, kind, subjects, exact, verify, *, cell=None):
    """Reconstruct rather than trusting producer-supplied subject IDs or results."""
    reserved={key for key in subjects if key.startswith(EFFECT_PREFIX)}
    if (target,kind)!=(TEST_PATH,'test-vitality'):
        require(not reserved,'Governed effect belongs to a different exact assessment target')
        return {},{},()
    verify(POLICY)
    require(isinstance(cell,str) and bool(cell), 'Governed effect needs an exact cell identity')
    binding=effect_binding(exact,cell)
    require(reserved=={EFFECT_UNIT} and subjects[EFFECT_UNIT]==effect_contract(binding),
            'Governed effect subject or exact dependencies differ from the native binding')
    finding=dict(result='UNKNOWN', reason='Bounded written effect only; exact execution and independently attributed sensitivity are not established.')
    return {EFFECT_UNIT:dict(subjects[EFFECT_UNIT],governedEffect=binding)}, {EFFECT_UNIT:finding}, tuple(sorted(set(EFFECT_INPUTS)&exact.keys()))


def _members(row, method):
    """Return exact member bindings for the native observed-positive population.

    Legacy counts, incomplete projections, duplicate identities and invalid
    member shapes are not upgraded to exact populations.  Raw evidence is
    still authenticated by its original native intake, not this comparison.
    """
    advisory=row.get('advisory',{})
    population=advisory.get('populations',{}).get(method)
    values=(row.get('clauses',{}).get('test-vitality',{}).get('producerFixtureObservations',[])
            if method==METHODS[0] else advisory.get('nativeContracts',[]))
    if population is None and not values:
        return {}
    if (not isinstance(population,dict) or not isinstance(values,list) or
            any(type(n) is not int or n<0 for n in population.values()) or
            population.get('beneficial',0)!=len(values) or
            any(n for k,n in population.items() if k!='beneficial')):
        return None
    if not values:
        return {}
    if (not isinstance(row.get('path'),str) or not regular(dict(mode=row.get('mode'),oid=row.get('revision')))):
        return None
    members={}
    for item in values:
        if not isinstance(item,dict) or not isinstance(item.get('fixture'),str) or not item['fixture']:
            return None
        name=item['fixture']
        if name in members:
            return None
        if method==METHODS[0]:
            if (not valid_hex(item.get('inputSha256')) or not valid_hex(item.get('receiptSha256'))
                    or 'observations' not in item or not isinstance(item.get('closure'),(dict,list,str))):
                return None
            inputs=item['inputSha256']
            effect=dict(observations=item['observations'],closure=item['closure'])
        else:
            if (item.get('evidenceKind')!='VALIDATED_FIXTURE_CONTRACT' or item.get('revision')!=row['revision']
                    or not valid_hex(item.get('dependenciesSha256')) or not item.get('qualificationReports')
                    or not all(isinstance(item.get(key),str) and item[key] for key in ('gate','entry','marker','scope'))):
                return None
            inputs=item['dependenciesSha256']
            effect={key:item[key] for key in ('gate','entry','marker','scope')}
        subject=dict(path=row['path'],revision=row['revision'],mode=row['mode'],fixture=name,
                     inputSha256=inputs,effectSha256=digest(effect))
        members[name]=dict(subject,subjectSha256=digest(subject),evidenceSha256=digest(item))
    return members


def subject_continuity(earlier, current):
    """Compare full bound members, not list positions or aggregate cardinality."""
    result={}
    for method in METHODS:
        counts, examples=Counter(),[]
        for cell in sorted(earlier.rows.keys()|current.rows.keys()):
            left,right=earlier.rows.get(cell,{}),current.rows.get(cell,{})
            before,after=_members(left,method),_members(right,method)
            if before=={} and after=={}:
                continue
            if before is None or after is None:
                changes=[dict(state='UNVERIFIED_SUBJECT_POPULATION')]
            else:
                changes=[]
                for name in sorted(before.keys()|after.keys()):
                    old,new=before.get(name),after.get(name)
                    state=('ADDED_SUBJECT' if old is None else 'REMOVED_SUBJECT' if new is None else
                           'CHANGED_SUBJECT_BINDING' if old['subjectSha256']!=new['subjectSha256'] else
                           'CHANGED_EVIDENCE' if old['evidenceSha256']!=new['evidenceSha256'] else 'SAME_RECORDED_BINDING')
                    if state=='SAME_RECORDED_BINDING':
                        counts[state]+=1
                    else:
                        changes.append(dict(state=state,fixture=name,prior=old,current=new))
            for change in changes:
                counts[change['state']]+=1
                if len(examples)<8:
                    examples.append(dict(cell=cell,**change))
        if counts:
            changed=sum(counts[state] for state in ('ADDED_SUBJECT','REMOVED_SUBJECT','CHANGED_SUBJECT_BINDING'))
            unknown=counts['UNVERIFIED_SUBJECT_POPULATION']
            result[method]=dict(counts={key:value for key,value in sorted(counts.items()) if value}, examples=examples,
                omittedExamples=sum(counts.values())-counts['SAME_RECORDED_BINDING']-len(examples),
                state='SUBJECTS_CHANGED' if changed else 'UNVERIFIED_SUBJECT_POPULATION' if unknown else
                    'EVIDENCE_CHANGED' if counts['CHANGED_EVIDENCE'] else 'SAME_RECORDED_BINDINGS',
                subjectContinuityEstablished=False, qualificationCarried=False, decisionCarried=False)
    return result


def effect_continuity(earlier, current, presence=()):
    """Expose endpoint binding changes; same bytes never establish fresh proof."""
    def binding(view):
        rows={row.get('path'): (cid,row) for cid,row in view.rows.items() if row.get('path') in EFFECT_INPUTS}
        if TEST_PATH not in rows:
            return None,None
        exact={path:dict(mode=row.get('mode'),oid=row.get('revision')) for path,(_,row) in rows.items()}
        return rows[TEST_PATH][0],effect_binding(exact,rows[TEST_PATH][0])
    old_cell,old=binding(earlier); new_cell,new=binding(current)
    if old is None and new is None:
        return None
    old_deps={**(old or {}).get('dependencies',{}),**(old or {}).get('unavailableObjects',{})}
    new_deps={**(new or {}).get('dependencies',{}),**(new or {}).get('unavailableObjects',{})}
    changed=sorted(path for path in set(old_deps)|set(new_deps) if old_deps.get(path)!=new_deps.get(path))
    interrupted=sorted(set(EFFECT_INPUTS)&set(presence))
    state=('REASSESSMENT_REQUIRED' if old_cell!=new_cell or changed or interrupted else
           'UNVERIFIED_WRITTEN_BINDING' if new['writtenBinding'] not in ('BOUND_EXACT_WRITTEN_CASE','BOUND_EXACT_SUCCESSOR_WRITTEN_CASE') else
           'SAME_ENDPOINT_BINDING_NOT_RENEWED')
    return dict(priorCell=old_cell,cell=new_cell,prior=old,current=new,state=state,
                changedDependencies=changed,verifiedPresenceInputs=interrupted,
                result='UNKNOWN',qualificationCarried=False,decisionCarried=False)

# Detached advisory evidence, not a second cohort or independent review owner.
CONTROL_SCHEMA = 'eveos.dex.governed-effect-control-reference.v1'
SUCCESSOR_CONTROL_SCHEMA = 'eveos.dex.governed-effect-control-reference.v2'
SUCCESSOR_RECORD_SCHEMA = 'eveos.dex.governed-effect-control-record.v2'
CONTROL_OWNER = 'tools/dex/clause_evidence.py'
CONTROL_FROM = b'losses[method].append(dict(cell=cell,priorPath='
CONTROL_TO = b'losses[method].append(dict(cell=next(iter(current.rows),cell),priorPath='
CONTROL_ASSERTION = "self.assertEqual(change['coverageLossExamples'][0]['cell'],'before')"
CONTROL_LINE = 64
CONTROL_NAME = 'test_clause_evidence.' + CASE
CONTROL_CELL = '2370b082-6eec-5514-8b57-3919bc287adc'


def control_scope(view, row, effect):
    """Bind the detached input to one exact scorecard, not a successor decision."""
    ledger = view.summary.get('ledgerSha256')
    require(valid_hex(ledger) and valid_hex(view.scorecard_sha256), 'Exact advisory ledger and scorecard pins required')
    require(row.get('id') == CONTROL_CELL and row.get('path') == TEST_PATH and
            row.get('revision') == CASE_BLOB and row.get('mode') == '100644' and
            effect['writtenBinding'] == 'BOUND_EXACT_WRITTEN_CASE' and not effect['missingDependencies'],
            'Control is not the exact governed written subject')
    return dict(commit=view.commit, tree=view.tree, cell=row['id'], entry=TEST_PATH, unit=EFFECT_UNIT,
                bindingSha256=effect['bindingSha256'], ledgerSha256=ledger, scorecardSha256=view.scorecard_sha256)


def control_log(raw, *, altered=False):
    """Strict recorded one-case output, not a command or environment attestation."""
    text = raw.decode('utf-8').replace('\r\n','\n')
    method = CASE.split('.')[-1]
    title = re.escape(method + ' (' + CONTROL_NAME + ')')
    elapsed = r'Ran 1 test in [0-9]+(?:\.[0-9]+)?s\n\n'
    tail = r'\n----------------------------------------------------------------------\n' + elapsed
    if not altered:
        return re.fullmatch(title + r' \.\.\. ok\n' + tail + r'OK\n?', text) is not None
    failure = (title + r' \.\.\. FAIL\n\n={70}\nFAIL: ' + title +
               r'\n-{70}\nTraceback \(most recent call last\):\n'
               r'  File "[^"\n]*[\\/]tools[\\/]dex[\\/]test_clause_evidence\.py", line 64, in ' +
               re.escape(method) + r'\n    ' + re.escape(CONTROL_ASSERTION) +
               r"\nAssertionError: 'after' != 'before'\n- after\n\+ before\n\n")
    return re.fullmatch(failure + tail + r'FAILED \(failures=1\)\n?', text) is not None


def verify_control_records(repo, effect, doc, logs):
    """Historical record only."""
    require(not isinstance(doc,dict) or doc.get('schema')!=SUCCESSOR_RECORD_SCHEMA,'Historical control refuses successor record')
    return _verify_control_records(repo,effect,doc,logs,blob=CASE_BLOB)
def _verify_control_records(repo, effect, doc, logs, *, blob):
    """Shared exact source and recorded triplet checks, not command attestation."""
    from snapshot import git
    from qualification_evidence import sensitivity_observation
    from advisory_source import written_unittest_assertion
    require(isinstance(doc,dict) and doc.get('cell')==effect['cell']==CONTROL_CELL and
            doc.get('maintainedCase')==CONTROL_NAME and doc.get('testSourceGitBlob')==blob and
            effect['dependencies'].get(TEST_PATH,{}).get('oid')==blob and
            type(doc.get('exactIntendedAssertionLine')) is int and doc['exactIntendedAssertionLine']==CONTROL_LINE and
            all(doc.get(k) is False for k in ('faultNaturallyObserved','independentDecision','wholeDenominatorEstablished')),
            'Governed control subject, assertion or authority differs')
    test = git(repo,'cat-file','blob',effect['dependencies'][TEST_PATH]['oid'])
    owner = git(repo,'cat-file','blob',effect['dependencies'][CONTROL_OWNER]['oid'])
    require(sha(test)==doc.get('testSourceSha256') and
            written_unittest_assertion(test.decode('utf-8-sig'),CASE,CONTROL_LINE,CONTROL_ASSERTION),
            'Exact maintained assertion differs')
    require(owner.count(CONTROL_FROM)==1 and CONTROL_TO not in owner,'Identity-only control edit does not bind the exact owner')
    changed = owner.replace(CONTROL_FROM,CONTROL_TO,1)
    runs = doc.get('runs')
    require(isinstance(runs,dict) and set(runs)==set(logs)=={'healthy','wrong-cell','restored'},
            'Governed control triplet is incomplete')
    for name, data in logs.items():
        altered = name=='wrong-cell'
        expected = dict(status='DETECTED_BY_EXACT_ASSERTION' if altered else 'PASS',
                        logSha256=sha(data),ownerSha256=sha(changed if altered else owner))
        require(runs[name]==expected and control_log(data,altered=altered),
                'Governed control source, recorded run or assertion differs: '+name)
    require(sensitivity_observation(reference='PASS',changed='EXACT_ASSERTION_FAILURE',contract_effect='VIOLATED')=='DETECTED',
            'Governed control interpretation differs')
    return dict(recordedSensitivity='DETECTED',assertionLine=CONTROL_LINE,assertion=CONTROL_ASSERTION,
                controlSourceSha256=sha(changed),healthySourceSha256=sha(owner),
                controlRunLogSha256={name:sha(data) for name,data in sorted(logs.items())},
                controlCommandAttestation='NOT_ESTABLISHED_BY_RETAINED_LOGS',executedDuringVerification=False,
                scope='ONE_RECORDED_IDENTITY_ONLY_CONTROL',naturalFault=False,independentDecision=False,
                result='UNKNOWN',wholeClauseCarried=False,qualificationCarried=False)

# Execution authority is supplied by the trusted caller, never by evidence or --repo.
HISTORICAL_EXECUTOR_ENV = 'EVEOS_DEX_HISTORICAL_EXECUTOR'


def require_historical_executor(repo, view):
    """A single process-scoped grant for one explicitly trusted checkout/revision."""
    import json, os
    from pathlib import Path
    from cell_review import unique_fields
    raw = os.environ.get(HISTORICAL_EXECUTOR_ENV, '')
    require(bool(raw) and len(raw)<=32768, 'Historical checkout execution not authorized')
    try:
        grant = json.loads(raw, object_pairs_hook=unique_fields)
        require(isinstance(grant,dict) and set(grant)=={'root','commit','tree'} and
                isinstance(grant['root'],str) and valid_hex(grant['commit'],(40,64)) and
                valid_hex(grant['tree'],(40,64)), 'Invalid historical executor grant')
        root = Path(grant['root'])
        require(root.is_absolute() and root.resolve()==root and root==repo and
                (grant['commit'],grant['tree'])==(view.commit,view.tree),
                'Historical checkout execution not authorized for requested root/revision')
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        raise ValueError('Historical checkout execution not authorized: invalid or mismatched grant') from error


def verify_historical_named_run(view, binding):
    """Invoke the existing receipt owner in its own exact, clean checkout.

    This is deliberately not a selector override: the child independently
    performs all original source, command, plan, log and sidecar checks.
    Foreign checkout code runs only under an independent caller grant; no checkout changes.
    """
    import json, os, sys, tempfile
    from pathlib import Path
    from subprocess import run, PIPE, SubprocessError
    from cell_review import read_bounded, unique_fields
    from snapshot import git
    from named_unittest_evidence import verify_retained_named_run

    repo = Path(view.repo).resolve()
    foreign = repo!=Path(__file__).resolve().parents[2]
    if foreign:
        require_historical_executor(repo,view)
    report, pin = binding
    report = Path(report).absolute()
    require(report.is_relative_to(repo) and valid_hex(pin) and sha(read_bounded(report))==pin,
            'Historical receipt path or digest differs')
    if not foreign:
        return verify_retained_named_run(view,(report,pin))

    def anchored():
        require(Path(os.fsdecode(git(repo,'rev-parse','--show-toplevel').strip())).resolve()==repo and
                git(repo,'rev-parse','HEAD').decode().strip()==view.commit and
                git(repo,'rev-parse','HEAD^{tree}').decode().strip()==view.tree and
                not git(repo,'status','--porcelain=v1','-z','--untracked-files=all','--no-renames'),
                'Historical receipt requires its exact clean checkout root and revision')
        for name in ('named_unittest_evidence.py','qualification_evidence.py','role_obligations.py','snapshot.py'):
            rel='tools/dex/'+name; path=repo/rel
            require(read_bounded(path).replace(b'\r\n',b'\n')==
                    git(repo,'show',view.commit+':'+rel).replace(b'\r\n',b'\n'),
                    'Historical receipt owner source differs: '+rel)

    child = """import json, sys
from pathlib import Path
from types import SimpleNamespace
root=Path(sys.argv[1]); dex=root/'tools/dex'
sys.path[:0]=[str(dex),str(root)]
import named_unittest_evidence as owner
import qualification_evidence, role_obligations, snapshot
for module in (owner,qualification_evidence,role_obligations,snapshot):
    if Path(module.__file__).resolve()!=dex/(module.__name__+'.py'):
        raise ValueError('Historical receipt owner imported from wrong root')
view=SimpleNamespace(repo=root,commit=sys.argv[2],tree=sys.argv[3])
print(json.dumps(owner.verify_retained_named_run(view,(Path(sys.argv[4]),sys.argv[5])),sort_keys=True))
"""
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','PYTHON'))
         and k.upper()!=HISTORICAL_EXECUTOR_ENV}
    try:
        anchored()
        with tempfile.TemporaryDirectory(prefix='dex-receipt-cache-') as cache:
            result=run([sys.executable,'-I','-S','-B','-X','pycache_prefix='+cache,'-c',child,
                        str(repo),view.commit,view.tree,str(report),pin],cwd=repo,env=env,
                       stdout=PIPE,stderr=PIPE,check=True,timeout=120)
        anchored()
    except (OSError,SubprocessError) as error:
        raise ValueError('Historical installed receipt verification failed') from error
    require(len(result.stdout)<=4*1024*1024,'Historical receipt response exceeds bound')
    retained=json.loads(result.stdout,object_pairs_hook=unique_fields)
    require(isinstance(retained,dict) and (retained.get('commit'),retained.get('tree'),retained.get('reportSha256'))==
            (view.commit,view.tree,pin) and retained.get('commandEvidence',{}).get('selectionAttestation')=='VERIFIED_AFFECTED_SELECTION'
            and retained.get('namedDexOutcomes',{}).get('scope')=='SEALED_NAMED_DEX_OUTCOMES',
            'Historical installed receipt response does not bind the requested run')
    return retained


def retained_governed_control(view, row, binding):
    """Use ordinary named-run input, or a typed detached reference to that same owner.

    Never trust a producer PASS or carry a record across a different snapshot.
    A digest-bound reference is an evidence selection, not a feature switch.
    """
    import json
    from pathlib import Path, PurePosixPath
    from cell_review import read_bounded, unique_fields
    from snapshot import snapshot
    from named_unittest_evidence import verify_retained_named_run, project_advisory_case_receipts

    ref,pin = binding
    ref = Path(ref).absolute()
    raw = read_bounded(ref)
    require(valid_hex(pin) and sha(raw)==pin,'Retained evidence reference digest differs')
    doc = json.loads(raw,object_pairs_hook=unique_fields)
    require(not isinstance(doc,dict) or doc.get('schema')!=SUCCESSOR_CONTROL_SCHEMA,
            'Scoped successor reference requires scoped intake, not full View')
    if not isinstance(doc,dict) or doc.get('schema')!=CONTROL_SCHEMA:
        return verify_retained_named_run(view,binding),None
    require(set(doc)=={'schema','scope','scopeSha256','qualificationRun','artifacts'},'Invalid governed control reference')
    require(not ref.is_relative_to(Path(view.repo).resolve()),'Detached governed controls must be outside the checkout')
    commit,tree,entries = snapshot(view.repo,view.commit)
    require((commit,tree)==(view.commit,view.tree),'Governed control Git snapshot differs')
    entries = {item.path:item for item in entries}
    exact = {path:dict(mode=item.mode,oid=item.oid) for path,item in entries.items() if item.kind=='blob'}
    effect = effect_binding(exact,row['id'])
    scope = control_scope(view,row,effect)
    require(doc['scope']==scope and doc['scopeSha256']==digest(scope),'Governed control scope or exact dependencies differ')

    def pinned(root,item):
        require(isinstance(item,dict) and set(item)=={'path','sha256'} and valid_hex(item['sha256']) and
                isinstance(item['path'],str),'Control artifact requires a path and exact digest')
        value=item['path']; rel=PurePosixPath(value)
        require(rel.parts and not rel.is_absolute() and '..' not in rel.parts and rel.as_posix()==value and
                ':' not in value and '\\' not in value,'Control artifact path escapes its root')
        local=root.joinpath(*rel.parts)
        data=read_bounded(local)
        require(sha(data)==item['sha256'],'Control artifact bytes differ')
        return local,data

    report_item=doc['qualificationRun']
    report,_=pinned(Path(view.repo).resolve(),report_item)
    retained=verify_historical_named_run(view,(report,report_item['sha256']))
    case=dict(entry=TEST_PATH,case=CASE,namedExecution='NO_BOUND_NAMED_RECEIPT')
    project_advisory_case_receipts(view,entries,[case],retained=retained)
    require(case['namedExecution']=='CONFIRMED_RETAINED_DEX_NAMED_PASS' and
            case['namedReceipt']['reportSha256']==report_item['sha256'], 'Exact governed named case has no retained PASS')
    artifacts=doc['artifacts']
    require(isinstance(artifacts,dict) and set(artifacts)=={'control','healthy','wrong-cell','restored'},
            'Governed control artifact population differs')
    resolved={name:pinned(ref.parent,item) for name,item in artifacts.items()}
    require(len({path for path,_ in resolved.values()})==len(resolved), 'Governed control run artifact aliases another input')
    checked={name:data for name,(_,data) in resolved.items()}
    control=json.loads(checked.pop('control'),object_pairs_hook=unique_fields)
    require(isinstance(control,dict) and control.get('candidate')==commit,'Recorded control candidate differs')
    result=verify_control_records(view.repo,effect,control,checked)
    return retained,dict(result,referenceSha256=pin,advisoryScope=scope,advisoryScopeSha256=digest(scope),
                         namedCase=case,controlRecordSha256=artifacts['control']['sha256'])

def retained_scoped_governed_control(*args, **kwargs):
    from scorecard_scoped import consume
    return consume(*args, **kwargs)
