"""Scorecard-owned, single written-effect readback; never a population scorecard."""
from pathlib import Path
import re
import sys
from cell_review import canonical, require, sha
from governed_subjects import EFFECT_INPUTS, TEST_PATH, effect_binding
from snapshot import git

SCHEMA = 'eveos.dex.scoped-written-effect.v1'
CELL = '2370b082-6eec-5514-8b57-3919bc287adc'
# The executing local source chain for exact_ledger, canonical and effect_binding.
RUNNING = ('scorecard', 'scorecard_scoped', 'cell_review', 'ledger', 'ledger_genesis',
           'identity', 'snapshot', 'governed_subjects', 'clause_evidence')
PIN_PATHS = tuple(sorted(set(EFFECT_INPUTS) | {'tools/dex/'+n+'.py' for n in RUNNING} |
                         {'tools/dex/advisory_query.py', 'tools/dex/classification.py', 'tools/dex/taxonomy.py'}))


def construct(repo, ref, ledger_path, ledger_pin, tree_pin, target, evaluator_pins):
    """All expectations are supplied independently; no graph or assessment is built."""
    from scorecard import exact_ledger
    require(isinstance(ref,str) and re.fullmatch(r'[0-9a-f]{40}',ref) is not None
            and isinstance(tree_pin,str) and re.fullmatch(r'[0-9a-f]{40}',tree_pin) is not None
            and isinstance(ledger_pin,str) and re.fullmatch(r'[0-9a-f]{64}',ledger_pin) is not None,
            'Exact scoped commit, tree and ledger pins required')
    require(isinstance(target,dict) and set(target)=={'id','path','revision','mode'}
            and target['id']==CELL and target['path']==TEST_PATH and target['mode']=='100644',
            'Unsupported scoped cell target')
    ledger,entries,actual_pin=exact_ledger(repo,ref,Path(ledger_path))
    require((ledger['commit'],ledger['tree'],actual_pin)==(ref,tree_pin,ledger_pin),
            'Scoped ledger or snapshot pin differs')
    record=next((r for r in ledger['records'] if r['state']=='active' and r['id']==target['id']),None)
    require(record is not None and (record['path'],record['oid'],record['mode'])==
            (target['path'],target['revision'],target['mode']), 'Scoped cell identity differs')
    exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries if e.kind=='blob'}
    require(isinstance(evaluator_pins,dict) and set(evaluator_pins)==set(PIN_PATHS)
            and all(p in exact and exact[p]==evaluator_pins[p] and exact[p]['mode']=='100644' for p in PIN_PATHS),
            'Scoped evaluator pins differ')
    # Read the immutable bytes, not HEAD or mutable worktree source for evidence.
    # The running evaluator files additionally must agree with those exact bytes
    # (allowing the existing Windows LF/CRLF checkout convention).
    root=Path(__file__).resolve().parent
    for p in PIN_PATHS:
        committed=git(repo,'cat-file','blob',exact[p]['oid'])
        name=Path(p).stem
        if name in RUNNING:
            module=sys.modules.get(name)
            local=root/(name+'.py')
            require(module is not None and Path(module.__file__).resolve()==local and
                    local.read_bytes().replace(b'\r\n',b'\n')==committed.replace(b'\r\n',b'\n'),
                    'Scoped running evaluator differs: '+p)
    effect=effect_binding(exact,target['id'])
    require(effect['writtenBinding']=='BOUND_EXACT_SUCCESSOR_WRITTEN_CASE',
            'Scoped successor written effect unavailable')
    return canonical(dict(schema=SCHEMA, scope='SINGLE_CELL_WRITTEN_EFFECT_ONLY',
        commit=ref,tree=tree_pin,ledgerSha256=ledger_pin,target=target,evaluatorPins=evaluator_pins,
        writtenEffect=effect,globalScorecard=False,assessmentPerformed=False,
        namedExecution='NOT_ESTABLISHED',sensitivity='NOT_ESTABLISHED',wholeClauseCarried=False))


def verify(raw, artifact_pin, repo, ref, ledger_path, ledger_pin, tree_pin, target, evaluator_pins):
    """Consume only this exact scope; reconstruct from the independently pinned inputs."""
    require(isinstance(raw,bytes) and isinstance(artifact_pin,str) and sha(raw)==artifact_pin,
            'Scoped artifact pin differs')
    expected=construct(repo,ref,ledger_path,ledger_pin,tree_pin,target,evaluator_pins)
    require(raw==expected, 'Scoped artifact or consumption scope differs')
    return expected

# Detached v2 evidence is scoped, never a full Scorecard View.
def consume(raw, artifact_pin, repo, ref, ledger_path, ledger_pin, tree_pin, target,
            evaluator_pins, reference, named_binding):
    """Read-only evidence composition; the named owner attests its own final run."""
    import json
    from pathlib import PurePosixPath
    from types import SimpleNamespace
    from cell_review import read_bounded, unique_fields
    from governed_subjects import (CASE, EFFECT_UNIT, SUCCESSOR_CONTROL_SCHEMA,
                                  SUCCESSOR_RECORD_SCHEMA, _verify_control_records, digest, valid_hex)
    from named_unittest_evidence import verify_retained_named_run, project_advisory_case_receipts
    from snapshot import snapshot
    repo=Path(repo).resolve()
    require(repo==Path(__file__).resolve().parents[2], 'Scoped consumption requires installed exact checkout')
    def anchored():
        require(Path(git(repo,'rev-parse','--show-toplevel').decode().strip()).resolve()==repo and
                git(repo,'rev-parse','HEAD').decode().strip()==ref and
                git(repo,'rev-parse','HEAD^{tree}').decode().strip()==tree_pin and
                not git(repo,'status','--porcelain=v1','-z','--untracked-files=all','--no-renames'),
                'Scoped consumption requires its exact clean final checkout')
    anchored()
    scoped=json.loads(verify(raw,artifact_pin,repo,ref,ledger_path,ledger_pin,tree_pin,target,evaluator_pins),
                      object_pairs_hook=unique_fields)
    effect=scoped['writtenEffect']
    case_blob=target['revision']
    scope=dict(generation=SUCCESSOR_CONTROL_SCHEMA,commit=ref,tree=tree_pin,cell=target['id'],
               entry=target['path'],unit=EFFECT_UNIT,bindingSha256=effect['bindingSha256'],
               ledgerSha256=ledger_pin,scopedArtifactSha256=artifact_pin,testSourceGitBlob=case_blob)
    refpath,refpin=reference; refpath=Path(refpath).absolute()
    require(not refpath.is_relative_to(repo) and valid_hex(refpin),'Exact detached scoped reference required')
    reference_raw=read_bounded(refpath)
    require(sha(reference_raw)==refpin,'Scoped reference digest differs')
    doc=json.loads(reference_raw,object_pairs_hook=unique_fields)
    require(isinstance(doc,dict) and set(doc)=={'schema','scope','scopeSha256','qualificationRun','artifacts'} and
            doc['schema']==SUCCESSOR_CONTROL_SCHEMA and doc['scope']==scope and doc['scopeSha256']==digest(scope),
            'Scoped successor reference or exact scope differs')
    def pinned(root,item):
        require(isinstance(item,dict) and set(item)=={'path','sha256'} and valid_hex(item['sha256']) and
                isinstance(item['path'],str),'Scoped input requires path and digest')
        value=item['path']; rel=PurePosixPath(value)
        require(rel.parts and not rel.is_absolute() and '..' not in rel.parts and rel.as_posix()==value and
                ':' not in value and '\\' not in value,'Scoped input path escapes root')
        local=root.joinpath(*rel.parts); data=read_bounded(local)
        require(sha(data)==item['sha256'],'Scoped input bytes differ')
        return local,data
    report,report_raw=pinned(repo,doc['qualificationRun'])
    named_path,named_pin,sidecar_pin=named_binding
    require((report,doc['qualificationRun']['sha256'])==(Path(named_path).absolute(),named_pin) and
            valid_hex(named_pin) and valid_hex(sidecar_pin),'Independent named receipt pins differ')
    # Reuse the exact receipt owner, with only the coordinates it requires.
    # This is not a View and supplies neither summary nor rows.
    coordinates=SimpleNamespace(repo=repo,commit=ref,tree=tree_pin)
    report_doc=json.loads(report_raw,object_pairs_hook=unique_fields)
    require(report_doc.get('profile')=='affected' and report_doc.get('status')=='PASS' and
            report_doc.get('releaseEligible') is False,'Fresh affected named run required')
    commit,tree,entries=snapshot(repo,ref)
    require((commit,tree)==(ref,tree_pin),'Named snapshot differs')
    entries={item.path:item for item in entries}
    def receipt_sources():
        for name in ('named_unittest_evidence','qualification_evidence','qualification_log_evidence',
                     'role_obligations','runtime_python_trace','unittest_observations','advisory_search','advisory_source','relationships'):
            rel='tools/dex/'+name+'.py'; local=repo/rel; entry=entries.get(rel)
            module=sys.modules.get(name)
            require(entry is not None and entry.kind=='blob' and entry.mode=='100644' and
                    read_bounded(local).replace(b'\r\n',b'\n')==git(repo,'cat-file','blob',entry.oid).replace(b'\r\n',b'\n') and
                    (module is None or Path(module.__file__).resolve()==local),
                    'Scoped receipt owner differs: '+rel)
    receipt_sources()
    retained=verify_retained_named_run(coordinates,(report,named_pin))
    case=dict(entry=target['path'],case=CASE,namedExecution='NO_BOUND_NAMED_RECEIPT')
    project_advisory_case_receipts(coordinates,entries,[case],retained=retained)
    require(case['namedExecution']=='CONFIRMED_RETAINED_DEX_NAMED_PASS' and
            case['namedReceipt']==dict(reportSha256=named_pin,artifactSha256=sidecar_pin),
            'Exact final named PASS or sidecar pin differs')
    control_result=None
    if doc['artifacts'] is not None:
        artifacts=doc['artifacts']
        require(isinstance(artifacts,dict) and set(artifacts)=={'control','healthy','wrong-cell','restored'},
                'Scoped control artifact population differs')
        resolved={name:pinned(refpath.parent,item) for name,item in artifacts.items()}
        require(len({p for p,_ in resolved.values()})==4 and refpath not in {p for p,_ in resolved.values()} and
                all(not p.is_relative_to(repo) for p,_ in resolved.values()),
                'Scoped control artifacts alias another input')
        checked={name:data for name,(_,data) in resolved.items()}
        record=json.loads(checked.pop('control'),object_pairs_hook=unique_fields)
        require(isinstance(record,dict) and set(record)=={'schema','candidate','tree','scopeSha256','cell',
                'maintainedCase','testSourceGitBlob','testSourceSha256','exactIntendedAssertionLine',
                'faultNaturallyObserved','independentDecision','wholeDenominatorEstablished','runs'} and
                (record['schema'],record['candidate'],record['tree'],record['scopeSha256'])==
                (SUCCESSOR_RECORD_SCHEMA,ref,tree_pin,digest(scope)),'Scoped control record lacks exact final scope')
        control_result=_verify_control_records(repo,effect,record,checked,blob=case_blob)
    # Re-read the authenticated scope and all detached inputs after the receipt owner runs.
    anchored()
    receipt_sources()
    require(verify(raw,artifact_pin,repo,ref,ledger_path,ledger_pin,tree_pin,target,evaluator_pins)==raw and
            read_bounded(refpath)==reference_raw and read_bounded(report)==report_raw,
            'Scoped inputs changed during consumption')
    if control_result is not None:
        require(all(read_bounded(path)==data for path,data in resolved.values()),'Scoped control inputs changed')
    return dict(schema='eveos.dex.scoped-governed-intake.v2',scope=scope,scopeSha256=digest(scope),
                referenceSha256=refpin,writtenEffect=effect,namedCase=case,recordedControl=control_result,
                controlScopeAttestation='DECLARED_HASH_BOUND_NOT_NATIVE_COMMAND_ATTESTATION' if control_result else 'NOT_ESTABLISHED',
                sensitivity='NOT_SETTLED',result='UNKNOWN',globalScorecard=False,assessmentPerformed=False,
                wholeClauseCarried=False,qualificationCarried=False)

# Separate verification-only command attestation; the existing v2 reader is unchanged.
def _attestation_preview(readback, control_raw, logs, command_raw, command_pin,
                         decision_raw, decision_pin, authority):
    import json
    from datetime import datetime, timezone
    from cell_review import unique_fields
    from governed_subjects import CASE, CONTROL_NAME, valid_hex
    def parse(raw, pin):
        require(isinstance(raw,bytes) and valid_hex(pin) and sha(raw)==pin,
                'Independent attestation artifact pin differs')
        return json.loads(raw,object_pairs_hook=unique_fields)
    def instant(value):
        require(isinstance(value,str) and len(value)<=64,'Invalid command interval')
        stamp=datetime.fromisoformat(value)
        require(stamp.tzinfo is not None,'Command time must have an explicit offset')
        return stamp.astimezone(timezone.utc)
    scope=readback['scope']; rec=readback['recordedControl']; named=readback['namedCase']
    require(readback['schema']=='eveos.dex.scoped-governed-intake.v2' and
            readback['result']=='UNKNOWN' and readback['sensitivity']=='NOT_SETTLED' and
            readback['globalScorecard'] is False and readback['assessmentPerformed'] is False and
            isinstance(rec,dict) and rec['recordedSensitivity']=='DETECTED' and
            rec['independentDecision'] is False and
            named['case']==CASE and named['entry']==scope['entry'] and
            named['namedExecution']=='CONFIRMED_RETAINED_DEX_NAMED_PASS',
            'Exact unsettled scoped named and control readback required')
    control=json.loads(control_raw,object_pairs_hook=unique_fields)
    labels=('healthy','wrong-cell','restored')
    require(set(logs)==set(labels)==set(control['runs']) and
            rec['controlRunLogSha256']=={k:sha(logs[k]) for k in labels} and
            all(control['runs'][k]['logSha256']==sha(logs[k]) for k in labels) and
            (control['candidate'],control['tree'],control['scopeSha256'],control['maintainedCase'],
             control['testSourceGitBlob'],control['cell'])==(scope['commit'],scope['tree'],
              readback['scopeSha256'],CONTROL_NAME,scope['testSourceGitBlob'],scope['cell']) and
            control['independentDecision'] is False,'Immutable control tuple differs')
    observed=parse(command_raw,command_pin)
    header=dict(candidate=scope['commit'],tree=scope['tree'],scopeSha256=readback['scopeSha256'],
                exactReadback=True,mutationRestored=True,globalAssessment=False,
                independentlyAccepted=False,qualification=False)
    require(isinstance(observed,dict) and set(observed)==set(header)|{'records'} and
            all(type(observed[k]) is type(v) and observed[k]==v for k,v in header.items()) and
            isinstance(observed['records'],dict) and set(observed['records'])==set(labels),
            'Native command observation header or population differs')
    previous=None
    for label in labels:
        changed=label=='wrong-cell'; run=observed['records'][label]; source=control['runs'][label]
        expected=dict(candidate=scope['commit'],tree=scope['tree'],exactScopeSha256=readback['scopeSha256'],
            scopeArtifactSha256=scope['scopedArtifactSha256'],ledgerSha256=scope['ledgerSha256'],
            caseSourceSha256=control['testSourceSha256'],ownerSha256=source['ownerSha256'],logSha256=source['logSha256'],
            exitCode=1 if changed else 0,logicalArgv=['-B','-m','unittest','-v',CONTROL_NAME],
            gitStatusSha256=sha(b' M tools/dex/clause_evidence.py\0' if changed else b''))
        require(isinstance(run,dict) and set(run)==set(expected)|{'started','finished'} and
                all(type(run[k]) is type(v) and run[k]==v for k,v in expected.items()) and
                run['ownerSha256']==rec['controlSourceSha256' if changed else 'healthySourceSha256'],
                'Exact command, source, status or log differs: '+label)
        start,end=instant(run['started']),instant(run['finished'])
        require(start<end and (previous is None or previous<=start),'Command intervals overlap or are reversed')
        previous=end
    evidence=dict(commit=scope['commit'],tree=scope['tree'],cell=scope['cell'],entry=scope['entry'],
        case=CONTROL_NAME,testSourceGitBlob=scope['testSourceGitBlob'],testSourceSha256=control['testSourceSha256'],
        ledgerSha256=scope['ledgerSha256'],scopeSha256=readback['scopeSha256'],
        scopedArtifactSha256=scope['scopedArtifactSha256'],bindingSha256=scope['bindingSha256'],
        reportSha256=named['namedReceipt']['reportSha256'],sidecarSha256=named['namedReceipt']['artifactSha256'],
        referenceSha256=readback['referenceSha256'],controlSha256=sha(control_raw),
        commandObservationsSha256=command_pin,logs=rec['controlRunLogSha256'])
    # Actor identities and the decision digest must come from the trusted caller,
    # not the observed record. This preview cannot authenticate that caller's authority.
    require(isinstance(authority,dict) and set(authority)=={'producer','reviewer'} and
            all(isinstance(x,str) and re.fullmatch(r'[a-z0-9][a-z0-9_.:@-]{0,159}',x) for x in authority.values()) and
            authority['producer']!=authority['reviewer'],'Separate producer and reviewer required')
    decision=parse(decision_raw,decision_pin)
    require(isinstance(decision,dict) and set(decision)=={'schema','decision','producer','reviewer','evidence','issuedAt'} and
            decision['schema']=='eveos.dex.scoped-command-attestation-review-preview.v1' and
            decision['decision']=='ACCEPT_BOUNDED_COMMAND_ATTESTATION' and
            all(decision[k]==authority[k] for k in authority) and decision['evidence']==evidence and
            instant(decision['issuedAt'])>=previous,'Independent decision absent, refused or mismatched')
    return dict(schema='eveos.dex.scoped-command-attestation-preview.v1',evidence=evidence,
        commandObservations='EXACT_RECORDED_TUPLE_VERIFIED',decisionSha256=decision_pin,
        decisionBinding='EXACT_PIN_AND_DECLARED_ACTORS_VERIFIED',
        authorityAttestation='NOT_ESTABLISHED_BY_DIGESTS_OR_ACTOR_LABELS',previewOnly=True,
        sensitivity='NOT_SETTLED',result='UNKNOWN',wholeClauseCarried=False,
        qualificationCarried=False,assessmentPerformed=False,globalScorecard=False,landingAuthorized=False)


def consume_attestation_preview(raw, artifact_pin, repo, ref, ledger_path, ledger_pin, tree_pin,
                                target, evaluator_pins, reference, named_binding,
                                command_binding, decision_binding, authority):
    """Authenticate via the existing scoped owner; separately check detached observations and review."""
    import json
    from pathlib import PurePosixPath
    from cell_review import read_bounded, unique_fields
    from governed_subjects import valid_hex
    repo=Path(repo).resolve()
    refpath,refpin=reference; refpath=Path(refpath).absolute()
    refraw=read_bounded(refpath)
    require(sha(refraw)==refpin,'Attestation reference pin differs')
    doc=json.loads(refraw,object_pairs_hook=unique_fields)
    require(isinstance(doc.get('artifacts'),dict) and set(doc['artifacts'])=={'control','healthy','wrong-cell','restored'},
            'Attestation requires combined scoped evidence')
    # The existing consumer authenticates these paths, bytes, source, ledger and named receipt.
    readback=consume(raw,artifact_pin,repo,ref,ledger_path,ledger_pin,tree_pin,target,evaluator_pins,reference,named_binding)
    pinned={}
    for name,item in doc['artifacts'].items():
        rel=PurePosixPath(item['path']); path=refpath.parent.joinpath(*rel.parts)
        data=read_bounded(path)
        require(sha(data)==item['sha256'],'Attestation control artifact changed')
        pinned[name]=(path,data)
    external={}
    for name,binding in (('commands',command_binding),('decision',decision_binding)):
        require(isinstance(binding,(tuple,list)) and len(binding)==2,'Separate detached command and decision pins required')
        path,pin=binding; path=Path(path).absolute()
        require(not path.is_relative_to(repo) and valid_hex(pin),'Independent detached attestation input required')
        data=read_bounded(path); require(sha(data)==pin,'Detached attestation input pin differs')
        external[name]=(path,data)
    paths=[refpath,Path(named_binding[0]).absolute(),Path(ledger_path).absolute(),
           *[x[0] for x in pinned.values()],*[x[0] for x in external.values()]]
    require(len(set(paths))==len(paths),'Attestation inputs alias another artifact')
    result=_attestation_preview(readback,pinned['control'][1],{k:v[1] for k,v in pinned.items() if k!='control'},
            external['commands'][1],command_binding[1],external['decision'][1],decision_binding[1],authority)
    # Do not trust an intermediate readback if inputs or final checkout changed.
    require(read_bounded(refpath)==refraw and all(read_bounded(p)==b for p,b in [*pinned.values(),*external.values()]),
            'Attestation inputs changed during verification')
    require(consume(raw,artifact_pin,repo,ref,ledger_path,ledger_pin,tree_pin,target,evaluator_pins,reference,named_binding)==readback,
            'Scoped readback changed during attestation')
    require(read_bounded(refpath)==refraw and all(read_bounded(p)==b for p,b in [*pinned.values(),*external.values()]),
            'Attestation inputs changed after final verification')
    return result

# The existing independent review envelope is a transport for one command tuple,
# not a whole-clause review, admission, or trusted-origin proof.
REVIEW_KIND = 'scoped-governed-command-attestation'
READ_SCHEMA = 'eveos.dex.scoped-governed-read-input.v1'
REVIEW_DEPS = tuple(sorted(set(PIN_PATHS) | {'tools/dex/'+n+'.py' for n in (
    'cell_review_policy','dex','named_unittest_evidence','qualification_evidence',
    'qualification_log_evidence','role_obligations','runtime_python_trace','unittest_observations',
    'advisory_search','advisory_source','relationships')}))


def _review_envelope(repo, directory, review_pin, authority_file, authority_pin, actors,
                     coordinates, target, dependencies):
    from cell_review_policy import AUTHORITY, SCHEMA as REVIEW_SCHEMA, SCOPE, load_review, read_json
    directory=Path(directory).absolute(); authority_file=Path(authority_file).absolute()
    require(directory.is_dir() and directory.resolve()==directory and not directory.is_relative_to(repo)
            and not authority_file.is_relative_to(repo) and authority_file.parent!=directory
            and not authority_file.is_relative_to(directory), 'Separate external review and authority locations required')
    authority=read_json(authority_file,authority_pin)
    scope,review,witnesses=load_review(directory,review_pin,authority_file,authority_pin)
    require(set(actors)=={'producer','reviewer'} and all(isinstance(v,str) and v for v in actors.values())
            and actors['producer'].casefold()!=actors['reviewer'].casefold()
            and all(review[k]==v for k,v in actors.items()), 'Externally expected review actors differ')
    require(set(authority)=={'schema','commit','tree','ledgerSha256','producer','reviewer','reviewSha256','scopeSha256'}
            and authority['schema']==AUTHORITY, 'Admission or unsupported authority envelope')
    require(set(review)=={'schema','commit','tree','ledgerSha256','producer','reviewer','scopeSha256','witnesses','cells'}
            and review['schema']==REVIEW_SCHEMA and review['cells']==[] and len(review['witnesses'])==1,
            'Scoped command review cannot contain clause or admission decisions')
    require(all(review[k]==v for k,v in coordinates.items()) and set(scope)=={'schema',*coordinates,'scopes'}
            and scope['schema']==SCOPE, 'Scoped review generation differs')
    from governed_subjects import EFFECT_UNIT
    row=dict(id=target['id'],kind=REVIEW_KIND,unit='governed-effect-command-tuple',units=[EFFECT_UNIT],
             applicability='applicable',analyzer='tools/dex/scorecard_scoped.py',dependencies=dependencies)
    require(scope['scopes']==[row] and len(witnesses)==1,'Exact single scoped command review required')
    (name,cid,kind),claim=next(iter(witnesses.items()))
    require((cid,kind)==(target['id'],REVIEW_KIND) and set(claim)=={'id','kind','scopeFingerprint','decisionSha256','evidence'}
            and claim['scopeFingerprint']==sha(canonical(row)), 'Scoped command witness differs')
    return authority,scope,review,name,claim


def _review_dependencies(repo, ref, tree_pin):
    from snapshot import snapshot
    commit,tree,entries=snapshot(repo,ref)
    require((commit,tree)==(ref,tree_pin),'Review dependency snapshot differs')
    exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries if e.kind=='blob'}
    require(all(p in exact and exact[p]['mode']=='100644' for p in REVIEW_DEPS),'Missing review dependency')
    from cell_review import read_bounded
    import cell_review_policy
    require(Path(cell_review_policy.__file__).resolve()==repo/'tools/dex/cell_review_policy.py',
            'Review authority owner must be the installed source')
    for p in REVIEW_DEPS:
        require(read_bounded(repo/p).replace(b'\r\n',b'\n')==git(repo,'cat-file','blob',exact[p]['oid']).replace(b'\r\n',b'\n'),
                'Running review dependency differs: '+p)
    return {p:exact[p] for p in REVIEW_DEPS}


def read_reviewed(repo, inputs, inputs_pin, directory, review_pin, authority_file, authority_pin, actors):
    """Ordinary bounded read, with independently provisioned pins; no origin or settlement grant."""
    from cell_review_policy import read_json
    from cell_review import read_bounded
    repo=Path(repo).resolve(); inputs=Path(inputs).absolute()
    require(not inputs.is_relative_to(repo),'External pinned scope input required')
    request=read_json(inputs,inputs_pin)
    require(set(request)=={'schema','commit','tree','ledger','ledgerSha256','artifact','artifactSha256',
        'target','evaluatorPins','reference','namedBinding','commandBinding','decisionBinding'}
        and request['schema']==READ_SCHEMA,'Unsupported scoped read inputs')
    for key,count in (('reference',2),('namedBinding',3),('commandBinding',2),('decisionBinding',2)):
        bind=request[key]; require(isinstance(bind,list) and len(bind)==count and all(isinstance(v,str) for v in bind)
                                    and Path(bind[0]).is_absolute(),'Exact detached input binding required: '+key)
    require(all(isinstance(request[k],str) and Path(request[k]).is_absolute() for k in ('ledger','artifact')),
            'Absolute exact ledger and artifact paths required')
    paths=[inputs,Path(authority_file).absolute(),*[Path(directory).absolute()/n for n in ('review.json','scope.json')],
           *[Path(request[k]) for k in ('ledger','artifact')],*[Path(request[k][0]) for k in ('reference','namedBinding','commandBinding','decisionBinding')]]
    require(len(set(paths))==len(paths) and all(not p.is_relative_to(repo) for p in paths if p!=Path(request['namedBinding'][0])),
            'Independent scoped read inputs alias or reside inside checkout')
    coordinates={k:request[k] for k in ('commit','tree','ledgerSha256')}
    from governed_subjects import valid_hex, SUCCESSOR_CASE_BLOBS
    target=request['target']
    require(isinstance(target,dict) and target.get('revision') in SUCCESSOR_CASE_BLOBS and
            target==dict(id=CELL,path=TEST_PATH,revision=target['revision'],mode='100644'),
            'Exact supported scoped target required')
    require(valid_hex(coordinates['commit'],(40,)) and valid_hex(coordinates['tree'],(40,))
            and valid_hex(coordinates['ledgerSha256']),'Exact scoped read snapshot required')
    deps=_review_dependencies(repo,request['commit'],request['tree'])
    require(request['evaluatorPins']=={p:deps[p] for p in PIN_PATHS},'Exact scoped evaluator pins required')
    require(deps[TEST_PATH]==dict(mode=target['mode'],oid=target['revision']), 'Scoped target revision differs from pinned input')
    envelope=_review_envelope(repo,directory,review_pin,authority_file,authority_pin,actors,coordinates,request['target'],deps)
    _,_,review,name,claim=envelope
    require(Path(directory).absolute()/name not in paths and claim['decisionSha256']==request['decisionBinding'][1],
            'Review witness or detached decision binding differs')
    result=consume_attestation_preview(read_bounded(Path(request['artifact'])),request['artifactSha256'],
        repo,request['commit'],Path(request['ledger']),request['ledgerSha256'],request['tree'],request['target'],
        request['evaluatorPins'],request['reference'],request['namedBinding'],request['commandBinding'],request['decisionBinding'],actors)
    require(claim['evidence']==result['evidence'] and result['decisionSha256']==claim['decisionSha256']
            and result['previewOnly'] is True and result['result']=='UNKNOWN' and result['sensitivity']=='NOT_SETTLED'
            and result['landingAuthorized'] is False,'Independent command tuple or hold differs')
    require(read_json(inputs,inputs_pin)==request and _review_envelope(repo,directory,review_pin,authority_file,
        authority_pin,actors,coordinates,request['target'],deps)==envelope,'Review inputs changed during consumption')
    return dict(result,reviewEnvelope=dict(schema='eveos.dex.scoped-governed-review-read.v1',reviewSha256=review_pin,
        authoritySha256=authority_pin,scopeSha256=review['scopeSha256'],witnessSha256=review['witnesses'][name],
        inputsSha256=inputs_pin,producer=actors['producer'],reviewer=actors['reviewer'],
        state='EXACT_PINNED_ENVELOPE_VERIFIED',trustedOrigin='EXTERNAL_OPERATOR_AUTHENTICATION_REQUIRED'),
        authorityAttestation='NOT_ESTABLISHED_BY_DIGESTS_OR_ACTOR_LABELS')


def reviewed_read_command(args):
    return read_reviewed(args.repo,args.inputs,args.inputs_sha256,args.evidence,args.review_sha256,args.authority,
                         args.authority_sha256,dict(producer=args.producer,reviewer=args.reviewer))
