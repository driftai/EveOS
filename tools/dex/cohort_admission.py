"""Verify a distinct reviewer and authority for exact cohort admission."""
import os
import tempfile

from cell_review import CLAUSES, canonical, require, sha, ARTIFACT_NAME
from cell_review_policy import reviewed_denominators, assess, load_review, read_json
from cohort_packet import ROLE_PACKET, verified_packet, external
from cohort_populations import ASSET_DECLARATION, DOC_LINKS, EXECUTED_FILE, FIXTURE_ROUTES, STRUCTURE
from review_pack_measurement import measure_review_scopes
from scorecard import exact_ledger
from snapshot import git

AUTHORITY = 'eveos.dex.cohort-admission-authority.v1'


def authorize(packet, scope, reviewed, results, authority, packet_hash, review_hash):
    actors = [authority.get(key) for key in ('producer','reviewer','admitter')]
    require(authority.get('cohortAuthoritySchema')==AUTHORITY
            and all(isinstance(name,str) and ARTIFACT_NAME.fullmatch(name) for name in actors)
            and len({name.casefold() for name in actors})==3
            and actors[:2]==[packet['producer'],reviewed['reviewer']], 'Three distinct authorized roles are required')
    require(authority.get('packetSha256')==packet_hash and authority.get('reviewSha256')==review_hash
            and authority.get('releaseSha256')==packet['releaseSha256'] and packet['releaseSha256'] is not None
            and authority.get('decision')=='ADMIT_EXACT_COHORT_ONLY', 'Authority does not bind the exact cohort and fresh release')
    scope_keys = {(r['id'],r['kind']):r for r in scope['scopes']}
    approvals = reviewed_denominators(reviewed,scope_keys,require_all=True)
    claimed = {row['id']:row for row in reviewed['cells']}
    require(claimed.keys()=={row['id'] for row in packet['cells']}, 'Review covers a different cohort')
    indexed = {row['id']:row for row in results}
    decision = []
    for cell in packet['cells']:
        seen = indexed[cell['id']]
        require(claimed[cell['id']]['criticality']==cell['criticality'],
                'Criticality change requires an updated packet')
        require(seen['scopeDisposition']=='REVIEWED_SCOPE_ELIGIBLE'
                and all(result.get('disposition')!='PRIORITY_INVESTIGATION' for result in seen['clauses'].values()),
                'Independent assessments contain unresolved or ineligible results')
        for kind,clause in cell['clauses'].items():
            require(clause['disposition']!='UNRESOLVED'
                    and (clause['disposition']!='FINDING'
                         or approvals[cell['id'],kind].get('findingDisposition')=='RESOLVED_ACCEPTABLE'
                         and len(approvals[cell['id'],kind].get('findingResolution','').strip())>=24),
                    'Producer shortages or findings must be resolved before exact admission')
        decision.append(dict(id=cell['id'],path=cell['path'],revision=cell['revision'],mode=cell['mode'],
                             wholeClauses={key:value['coverage'] for key,value in seen['clauses'].items()},
                             status='INDEPENDENTLY_QUALIFIED_EXACT_COHORT'))
    return dict(schema='eveos.dex.admitted-cohort.v1',commit=packet['commit'],tree=packet['tree'],
                ledgerSha256=packet['ledgerSha256'],packetSha256=packet_hash,
                reviewSha256=review_hash,producer=actors[0],reviewer=actors[1],admitter=actors[2],
                releaseSha256=packet['releaseSha256'],cells=decision,independentlyQualifiedCells=len(decision),
                independentlyQualifiedClauses=sum(len(row['wholeClauses']) for row in decision),
                genesis='HELD',identityIssuance='DRAFT_NOT_ISSUED',publication='HELD')


def admit(repo, ref, ledger_path, packet_dir, packet_hash, review_dir, review_hash, authority_file, authority_hash,
          *, flow_parser=None):
    packet,scope = verified_packet(repo,ref,ledger_path,packet_dir,packet_hash,flow_parser=flow_parser)
    require(packet['schema']==ROLE_PACKET,'Legacy criterion-only cohorts require a source-based reassessment before admission')
    require(packet['cellsWithCompleteProducerAssessments']==len(packet['cells']),
            'Producer shortages must be resolved before exact admission')
    review_dir = review_dir.absolute()
    require(review_dir.resolve()==review_dir,'Review evidence directory must not redirect')
    review_scope,review,witnesses = load_review(review_dir,review_hash,authority_file,authority_hash)
    require(review_scope==scope,'Independent review defines a different denominator')
    authority = read_json(authority_file.absolute(),authority_hash)
    ledger, entries, _ = exact_ledger(repo,ref,ledger_path)
    measured = measure_review_scopes(repo,entries,ledger,scope,flow_parser)
    rows,_ = assess(entries,ledger,scope,review,witnesses,measured_scopes=measured)
    cells = {item['id']:item for item in packet['cells']}
    for claim in review['cells']:
        for ref in claim['clauses']:
            clause = cells[claim['id']]['clauses'][ref['kind']]
            if clause['populationMethod'] in (ASSET_DECLARATION,DOC_LINKS,EXECUTED_FILE,FIXTURE_ROUTES,STRUCTURE):
                results = witnesses[ref['witness'],claim['id'],ref['kind']]['results']
                require(results=={key:entry['result'] for key,entry in clause['observations'].items()},
                        'Independent claim contradicts native deterministic evidence')
    report = authorize(packet,scope,review,rows,authority,packet_hash,review_hash)
    return dict(report,authoritySha256=authority_hash)


def inspect(packet, scope, digest):
    indexed = {(item['id'],item['kind']):item for item in scope['scopes']}
    return dict(schema='eveos.dex.cohort-review-queue.v1',commit=packet['commit'],tree=packet['tree'],
                packetSha256=digest,scopeSha256=packet['scopeSha256'],releaseSha256=packet['releaseSha256'],
                producer=packet['producer'],authority='EXTERNAL_AUTHORIZATION_REQUIRED',
                cells=[dict(id=cell['id'],path=cell['path'],revision=cell['revision'],role=cell['role'],criticality=cell['criticality'],
                            decisions=[dict(kind=kind,assessment=clause,scope=indexed.get((cell['id'],kind)),
                                options=['REVIEW_DENOMINATOR','REJECT','REQUEST_EVIDENCE','OBJECT']
                                if (cell['id'],kind) in indexed else ['REQUEST_EVIDENCE','OBJECT'])
                                for kind,clause in sorted(cell['clauses'].items())]) for cell in packet['cells']])


def worksheet(repo, packet, scope, digest, clauses=()):
    """Render a compact human view of the exact review queue."""
    queue = inspect(packet,scope,digest)
    selected = set(clauses) or CLAUSES
    lines = ['# DEX independent review worksheet','',
             f"Commit `{queue['commit']}` · tree `{queue['tree']}`",
             f"Packet SHA-256 `{digest}` · scope SHA-256 `{queue['scopeSha256']}`",
             f"Release SHA-256 `{queue['releaseSha256']}` · producer `{queue['producer']}`",'',
             '## Verify this packet','',
             'Use this repository at the exact commit. Supply the ledger, original packet directory, and pinned parser.',
             'The command rebuilds the denominator and observations from their registered inputs.','',
             '```text',
             f"python -B tools/dex/dex.py verify-cohort --repo <checkout> --ref {queue['commit']} "
             f"--ledger <ledger> --packet <packet-directory> --packet-sha256 {digest} "
             '--flow-parser <pinned Acorn> --out <new external JSON>',
             '```','',
             'Record individual decisions through the existing review scope and witness artifacts. '
             'Use review-cells for partial technical review and retain the separately authorized digest. '
             'Permanent registry admission has a separate authorization step.','']
    for cell, packet_cell in zip(queue['cells'],packet['cells'],strict=True):
        lines.extend([f"## `{cell['path']}`",'',f"Identity `{cell['id']}` · Git blob `{cell['revision']}`",
                      f"Packet cell row SHA-256 `{sha(canonical(packet_cell))}`",
                      f"Criticality `{cell['criticality']}` · {cell['role']}",''])
        if int(git(repo,'cat-file','-s',cell['revision']))<=64*1024:
            source = git(repo,'cat-file','blob',cell['revision']).decode('utf-8-sig',errors='replace').splitlines()
            lines.extend(['Source excerpt from lines 1–'+str(min(len(source),24)),'',
                          *['    '+line for line in source[:24]],''])
        for row in cell['decisions']:
            kind = row['kind']
            if kind not in selected:
                continue
            decision = row['assessment']
            native_scope = row['scope']
            if native_scope:
                require(sha(canonical(native_scope))==decision['scopeFingerprint'],'Worksheet scope fingerprint differs')
            units = decision['units']
            lines.extend([f'### {kind}','',f"Scope fingerprint `{decision['scopeFingerprint']}`",
                          f"{decision['disposition']} · {decision['applicability']} · "
                          f"{len(units)} units · {decision.get('populationMethod','cohort-criteria')}",'',
                          decision['denominator'],decision.get('semantics',''),decision['counterevidence'],
                          decision.get('populationHold',''),''])
            if not native_scope:
                lines.extend(['The verified packet holds this scope for additional evidence.',''])
            if decision.get('releaseGates'):
                lines.extend(['Required release gates '+', '.join(decision['releaseGates']), ''])
            if decision.get('missingReleaseGates'):
                lines.extend(['Missing release gates '+', '.join(decision['missingReleaseGates']), ''])
            if native_scope and units:
                lines.extend(['Exact review subjects (copy literally; do not paraphrase):','',
                              '```text',*units,'```',''])
            for unit in units:
                observation = decision['observations'][unit]
                subject = (decision.get('subjects') or {}).get(unit)
                anchor = f" · {subject['path']} · {subject['contract']}" if subject else ''
                lines.append(f"- `{unit}` · {observation['result']} · {observation['reason']}{anchor}")
            dependencies = (native_scope or {}).get('dependencies',{})
            displayed = [path for path in decision['evidence'] if path in dependencies]
            if displayed:
                lines.extend(['','Evidence source objects']+
                    [f"- `{path}` · `{dependencies[path]['oid']}`" for path in displayed])
            if dependencies.keys()-set(displayed):
                lines.append('The pinned scope lists the remaining exact source objects.')
            lines.extend(['','Available decisions '+', '.join(row['options']), ''])
    return '\n'.join(lines)


def replay(repo, ref, ledger, packet, packet_hash, review, review_hash, authority, authority_hash,
           receipt, receipt_hash, *, flow_parser=None):
    sealed = read_json(receipt.absolute(),receipt_hash)
    actual = admit(repo,ref,ledger,packet,packet_hash,review,review_hash,authority,authority_hash,flow_parser=flow_parser)
    require(sealed==actual,'Replayed admission differs from the exact sealed record')
    return actual


def write_result(target, content, *, conflict='Existing cohort record differs'):
    # A complete record becomes visible at once and an earlier record cannot be replaced.
    require(target.is_absolute() and target.resolve()==target and not target.is_symlink(),
            'Evidence output must use its exact canonical path')
    with tempfile.TemporaryDirectory(prefix='.dex-cohort-',dir=target.parent) as directory:
        candidate = target.__class__(directory)/'result'
        with candidate.open('xb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(candidate,target)
        except FileExistsError:
            require(target.resolve()==target and target.is_file() and not target.is_symlink()
                    and target.read_bytes()==content, conflict)


def verify_historical_cohort(repo, ref, ledger, directory, digest, *, flow_parser, scratch_parent):
    """Recompute evidence with its exact historical Git owner before current comparison."""
    import hashlib
    import io
    import json
    import subprocess
    import sys
    import tarfile
    from pathlib import Path
    from runtime_statement_evidence import read_receipts
    from snapshot import snapshot

    repo,ledger,directory=(Path(p).resolve() for p in (repo,ledger,directory))
    packet=read_json(directory/'packet.json',digest)
    commit,tree,entries=snapshot(repo,ref)
    require((ref,commit,tree)==(packet['commit'],packet['commit'],packet['tree']),
            'Historical verification needs the exact full packet commit and tree')
    require(not any(p.is_relative_to(repo) for p in (ledger,directory)),
            'Historical evidence must be outside the checkout')
    from cell_review import HEX, unique_fields
    scope=read_json(directory/'scope.json',packet['scopeSha256'])
    pins=packet.get('executionReceipts',[])
    require(isinstance(pins,list) and all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in pins),
            'Invalid execution receipt digest')
    execution=read_receipts([directory/'execution'/(pin+'.json') for pin in pins],pins)
    referenced={path for item in scope.get('scopes',()) for path in item.get('dependencies',())}
    for _,raw in execution:
        referenced.update(json.loads(raw,object_pairs_hook=unique_fields)['dependencies'])
    # Only known locally loaded evaluator owners; never execute arbitrary receipt paths.
    size_policy='tools/smoke/first_party_file_size_smoke.js'
    browser_support=referenced & {'tools/fixtures/storage/eveos_storage_fixture_inputs.py','tools/fixtures/storage/drive.py'}
    support={size_policy,*browser_support}
    entrypoint='tools/dex/dex.py'
    expected={e.path:e for e in entries if e.path.startswith('tools/dex/') or e.path in support}
    require(support<=expected.keys(),'Historical evaluator support is absent from the pinned tree')
    blob_hash=hashlib.sha1 if len(commit)==40 else hashlib.sha256
    archive_bytes=git(repo,'archive','--format=tar',commit,'tools/dex',*sorted(support))
    with tempfile.TemporaryDirectory(prefix='.dex-historical-',dir=scratch_parent) as temporary:
        stage=Path(temporary)
        with tarfile.open(fileobj=io.BytesIO(archive_bytes)) as archive:
            members=archive.getmembers()
            names=[m.name for m in members if m.isfile()]
            require(all(m.isfile() or m.isdir() for m in members) and sorted(names)==sorted(expected),
                    'Historical evaluator export differs from the tracked file inventory')
            for member in members:
                if not member.isfile():
                    continue
                raw=archive.extractfile(member).read()
                require(blob_hash(f'blob {len(raw)}\0'.encode()+raw).hexdigest()==expected[member.name].oid,
                        'Historical evaluator export does not match Git: '+member.name)
            archive.extractall(stage,filter='data')
        entry=stage/entrypoint
        verified=stage/'verified.json'
        runner='import runpy,sys; from pathlib import Path; p=sys.argv.pop(1); sys.path.insert(0,str(Path(p).parent)); runpy.run_path(p,run_name="__main__")'
        command=[sys.executable,'-I','-B','-c',runner,str(entry),'verify-cohort','--repo',str(repo),
                 '--ref',commit,'--ledger',str(ledger),'--packet',str(directory),'--packet-sha256',digest,'--out',str(verified)]
        if flow_parser is not None:
            command.extend(['--flow-parser',str(flow_parser.resolve())])
        try:
            check=subprocess.run(command,cwd=stage,capture_output=True,text=True,timeout=120)
        except subprocess.TimeoutExpired as error:
            raise ValueError('Exact historical evaluator timed out; no comparison was made') from error
        require(check.returncode==0,'Exact historical evaluator refused: '+check.stderr.strip()[-1200:])
        require(read_json(verified,digest)==packet,'Historical evaluator result differs from the pinned packet')
    support_roles=[(entrypoint,'invoked-entrypoint'),(size_policy,'verified-archive-support')]
    support_roles.extend((path,'verified-fixture-evaluator') for path in sorted(browser_support))
    reproducibility=[dict(path=path,mode=expected[path].mode,revision=expected[path].oid,
                         state='HISTORICAL_REPRODUCIBILITY_DEPENDENCY',role=role)
                     for path,role in support_roles]
    return packet,scope,execution,reproducibility


def compare_history(repo, target, old_path, old_pin, target_ledger, steps, *, allow_bounded_merge=False):
    from collections import defaultdict
    from ledger_branch_replay import bind_linear_range
    from snapshot import snapshot

    repo,old,new,verify=bind_linear_range(repo,old_path,old_pin,*target_ledger,steps,
                                        allow_bounded_merge=allow_bounded_merge)
    require((new['commit'],new['tree'])==snapshot(repo,target)[:2],
            'Cohort replay does not describe the exact comparison target')
    observed=defaultdict(list)
    merges=[]

    def observe(_relations,events,proof):
        if proof['kind']=='merge':
            merges.append({key:proof[key] for key in ('commit','parents','summarySha256','eventsSha256')})
        for event in events:
            bound=dict(event,commit=proof['commit'],eventsSha256=proof['eventsSha256'])
            if proof.get('scope'):
                bound['branchScope']=proof['scope']
            observed[event['id']].append(bound)

    verify(observe)
    active=lambda ledger:{r['path']:r['id'] for r in ledger['records'] if r['state']=='active'}
    return dict(baseLedgerSha256=old_pin,targetCommit=new['commit'],targetLedgerSha256=target_ledger[1],
                bindings=active(old),targetBindings=active(new),events=observed,verifiedMerges=merges)


def cli(args):
    from cohort_packet import prepare, change_report
    if args.command=='prepare-cohort':
        packet = prepare(args.repo,args.ref,args.ledger,args.plan,args.out,args.release,flow_parser=args.flow_parser,
                         runtime_receipts=args.runtime_receipt,sensitivity_report=args.test_sensitivity_report)
        print('DEX_COHORT_PREPARED',len(packet['cells']),packet['readyForReviewCells'],sha(canonical(packet)))
        return
    bundle = (args.repo,args.ref,args.ledger,args.packet,args.packet_sha256)
    if args.command in ('admit-cohort','register-admission-cohort'):
        result = admit(*bundle,args.review_evidence,args.review_sha256,args.authority,args.authority_sha256,
                       flow_parser=args.flow_parser)
        if args.command=='register-admission-cohort':
            from admission_registry import register
            print('DEX_COHORT_REGISTERED',register(args,result))
            return
    elif args.command=='replay-admission-cohort':
        result = replay(*bundle,args.review_evidence,args.review_sha256,args.authority,args.authority_sha256,
                        args.receipt,args.receipt_sha256,flow_parser=args.flow_parser)
    else:
        if args.command=='compare-cohort':
            if args.historical_evaluator:
                scratch=external(args.out,args.repo).parent
                packet,scope,execution,reproducibility=verify_historical_cohort(
                    *bundle,flow_parser=args.flow_parser,scratch_parent=scratch)
            else:
                packet,scope,execution = verified_packet(*bundle,flow_parser=args.flow_parser,include_execution=True)
            history=None
            if args.replay_step or args.target_ledger or args.allow_bounded_merge_replay:
                require(args.replay_step and args.target_ledger,'Cohort replay requires ordered steps and an exact target ledger pin')
                history=compare_history(args.repo,args.target,args.ledger,packet['ledgerSha256'],args.target_ledger,args.replay_step,
                                        allow_bounded_merge=args.allow_bounded_merge_replay)
            result = change_report(args.repo,history['targetCommit'] if history else args.target,packet,scope,
                                   execution=execution,lifecycle_history=history)
            if history and history['verifiedMerges']:
                result['verifiedMergeHistory']=dict(merges=history['verifiedMerges'],
                    targetLedgerSha256=history['targetLedgerSha256'],wholeAssessmentCarried=False)
            from qualification_evidence import (SENSITIVITY_ARTIFACT, SENSITIVITY_PIN, read_historical_contrast_reference,
                                                verify_producer_sensitivity)
            witness=getattr(args,'sensitivity_report',None)
            if witness is None and SENSITIVITY_PIN in packet:
                witness=(args.packet.absolute()/SENSITIVITY_ARTIFACT,packet[SENSITIVITY_PIN])
            contrast=read_historical_contrast_reference(args.repo,witness,packet,scope,result['commit'])
            if contrast is not None:
                result['historicalTestContrastEvidence']=contrast
            elif (sensitivity:=verify_producer_sensitivity(args.repo,packet,scope,result['commit'],witness,lifecycle=history)) is not None:
                result['testSensitivityEvidence']=sensitivity
            if args.historical_evaluator:
                result['historicalVerification']=dict(commit=packet['commit'],tree=packet['tree'],packetSha256=args.packet_sha256,
                    scopeSha256=packet['scopeSha256'],executionReceiptCount=len(execution),currentAuthorityCarried=False,
                    reproducibilityDependencies=reproducibility)
        else:
            packet,scope = verified_packet(*bundle,flow_parser=args.flow_parser)
            result = inspect(packet,scope,args.packet_sha256) if args.command=='inspect-cohort' else packet
    target = external(args.out,args.repo)
    if args.command=='inspect-cohort' and args.worksheet:
        content = worksheet(args.repo,packet,scope,args.packet_sha256,args.clause).encode('utf-8')
    else:
        content = canonical(result)
    write_result(target,content)
    print('DEX_COHORT_'+args.command.split('-')[0].upper(),sha(content))


def add_arguments(sub):
    from pathlib import Path
    for name in ('prepare-cohort','verify-cohort','inspect-cohort','admit-cohort','register-admission-cohort',
                 'replay-admission-cohort','compare-cohort'):
        cmd = sub.add_parser(name)
        for key in ('repo','ledger','out'):
            cmd.add_argument('--'+key,type=Path,required=True)
        cmd.add_argument('--ref',default='HEAD')
        cmd.add_argument('--flow-parser',type=Path,help='Pinned Acorn input for source-derived scopes')
        if name=='prepare-cohort':
            cmd.add_argument('--plan',type=Path,required=True)
            cmd.add_argument('--release',type=Path)
            cmd.add_argument('--runtime-receipt',type=Path,action='append',default=[])
            cmd.add_argument('--test-sensitivity-report',type=Path,help='Bundle the exact structured Test Vitality report pinned by the plan')
            continue
        cmd.add_argument('--packet',type=Path,required=True)
        cmd.add_argument('--packet-sha256',required=True)
        if name=='inspect-cohort':
            cmd.add_argument('--worksheet',action='store_true',help='Write a Markdown review worksheet')
            cmd.add_argument('--clause',action='append',choices=sorted(CLAUSES),default=[])
        if name=='compare-cohort':
            cmd.add_argument('--target',required=True)
            cmd.add_argument('--sensitivity-report',nargs=2,metavar=('PATH','SHA256'),
                             help='Verify a recorded legacy control or pinned historical contrast reference')
            cmd.add_argument('--historical-evaluator',action='store_true',
                             help='Isolate and verify the exact pinned historical Git evaluator before comparing')
            cmd.add_argument('--target-ledger',nargs=2,metavar=('PATH','SHA256'))
            cmd.add_argument('--replay-step',action='append',nargs=2,default=[],metavar=('PACKET_OR_PLAN','SHA256'))
            cmd.add_argument('--allow-bounded-merge-replay',action='store_true',
                             help='Opt in to pinned merge plans with complete replay of both parents')
        if name in ('admit-cohort','register-admission-cohort','replay-admission-cohort'):
            for key in ('review-evidence','authority'):
                cmd.add_argument('--'+key,type=Path,required=True)
            for key in ('review-sha256','authority-sha256'):
                cmd.add_argument('--'+key,required=True)
        if name=='register-admission-cohort':
            for key in ('registry','registry-anchor','allowed-signers','producer-signature','reviewer-signature','admitter-signature'):
                cmd.add_argument('--'+key,type=Path,required=True)
            for key in ('allowed-signers-sha256','registry-anchor-sha256','expected-registry-head'):
                cmd.add_argument('--'+key,required=True)
        if name=='replay-admission-cohort':
            cmd.add_argument('--receipt',type=Path,required=True)
            cmd.add_argument('--receipt-sha256',required=True)
