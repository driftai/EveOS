"""DEX-0/1 candidate: immutable inventory and provisional identity registry."""
import argparse
import json
import os
import sys
from pathlib import Path
from collections import Counter
from snapshot import snapshot, blob_prefixes
from classification import classify
from identity import MARKER_PREFIX_LINES, identity
from registry import build, report, query


def inventory(root, ref, out):
    commit, tree, entries = snapshot(root, ref)
    if not entries:
        raise ValueError('Empty inventory is not qualification')
    classes = {e.path: classify(e) for e in entries}
    eligible = [e for e in entries if classes[e.path][2] == 'inline-candidate']
    prefixes = blob_prefixes(root, eligible, prefix_lines=MARKER_PREFIX_LINES)
    rows = []
    for e in entries:
        subsystem, category, placement, basis = classes[e.path]
        prefix, lines = prefixes.get(e.oid, (None, None))
        if placement == 'inline-candidate' and prefix is None:
            placement = 'external-proposal'
            basis += '; text unavailable or exceeds scan cap'
        uid, state = identity(e, commit, prefix, placement)
        rows.append((uid,e.path,e.oid,e.mode,e.size,subsystem,category,placement,state,basis,lines,'not-assessed'))
    duplicates = [k for k,v in Counter(r[0] for r in rows).items() if v>1]
    if duplicates:
        raise ValueError('Duplicate identity: ' + ', '.join(duplicates[:10]))
    out.mkdir(parents=True, exist_ok=False)
    db = out/'registry.sqlite3'
    build(db,commit,tree,rows)
    result = report(db)
    result['inventoryExpected'] = len(entries)
    result['inventoryComplete'] = result['inventoryCount'] == len(entries)
    result['identityScope'] = 'snapshot-local proposals; not permanent registrations'
    result['classificationScope'] = 'provisional extension/path heuristics; not semantic validation'
    result['scannedTextObjects'] = len(prefixes)
    result['limits'] = ['No semantic scores','No relationship graph','No lineage/admission enforcement','No existing source modifications','Committed snapshot only; untracked installer files excluded']
    (out/'summary.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    if not result['inventoryComplete']:
        raise ValueError('Incomplete inventory')
    print('DEX_GENESIS_INVENTORY_PASS',json.dumps({k:result[k] for k in ('commit','tree','inventoryCount','categories','identityStates','inventoryComplete','qualification')}))
    return result


def add_reviewed_read_arguments(sub):
    command=sub.add_parser('advisory-scoped-effect',help='Read one pinned governed command review; no whole assessment')
    for name in ('repo','inputs','evidence','authority'):
        command.add_argument('--'+name,type=Path,required=True)
    for name in ('inputs-sha256','review-sha256','authority-sha256','producer','reviewer'):
        command.add_argument('--'+name,required=True,help='Independently provisioned operator expectation')

def main():
    import cli_extensions
    if cli_extensions.fast_dispatch(): return
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    from identity_readiness_preview import arguments as readiness_arguments
    readiness_arguments(sub.add_parser('identity-readiness'))
    for command in ('register-external-identity','register-inline-identity'):
        issuance=sub.add_parser(command, help='Use already provisioned and approved issuance custody')
        for name in ('repo','registry','anchor','allowed-signers','plan','ledger','sidecar',
                     'producer-signature','reviewer-signature','custodian-signature'):
            issuance.add_argument('--'+name,type=Path,required=True)
        for name in ('anchor-sha256','plan-sha256'):
            issuance.add_argument('--'+name,required=True)
    i=sub.add_parser('inventory'); i.add_argument('--repo',type=Path,required=True); i.add_argument('--ref',default='HEAD'); i.add_argument('--out',type=Path,required=True)
    cell_registry = sub.add_parser('build-cell-registry')
    for name in ('repo','ledger','out'):
        cell_registry.add_argument('--'+name,type=Path,required=True)
    cell_registry.add_argument('--ref',default='HEAD')
    cell_registry.add_argument('--ledger-sha256',required=True)
    cell_registry.add_argument('--flow-parser',type=Path)
    cell_registry.add_argument('--cohort',nargs=2,action='append',default=[],metavar=('DIRECTORY','SHA256'))
    cell_registry.add_argument('--producer-run',nargs=2,action='append',default=[],metavar=('DIRECTORY','SHA256'))
    bulk = sub.add_parser('assess-cell-registry',help='Apply pinned bounded observations in resumable registry batches')
    for name in ('repo','registry','scorecard','out'):
        bulk.add_argument('--'+name,type=Path,required=True)
    bulk.add_argument('--ref',default='HEAD')
    for name in ('registry-sha256','scorecard-sha256'):
        bulk.add_argument('--'+name,required=True)
    bulk.add_argument('--batch-size',type=int,default=256)
    bulk.add_argument('--max-batches',type=int)
    merge = sub.add_parser('reconcile-ledgers')
    for name in ('repo','base-ledger','left-ledger','right-ledger'):
        merge.add_argument('--'+name,type=Path,required=True)
    action = merge.add_mutually_exclusive_group(required=True)
    action.add_argument('--out',type=Path)
    action.add_argument('--preview-conflicts',action='store_true',help='Read three pinned endpoints without creating a merge')
    merge.add_argument('--ref')
    for side in ('base','left','right'):
        merge.add_argument('--'+side+'-sha256',help='Exact prior draft SHA-256; supply all three or none')
    merge.add_argument('--restoration',action='append',nargs=5,default=[],
                       metavar=('SIDE','ID','PATH','DRAFT','SHA256'),help='Explicit witness for exact restoration before revision')
    merge.add_argument('--branch-move',action='append',nargs=3,default=[],metavar=('SIDE','ID','COMMIT'))
    merge.add_argument('--branch-step',action='append',nargs=3,default=[],metavar=('SIDE','PACKET_OR_PLAN','SHA256'))
    merge.add_argument('--legacy-two-level-replay',action='store_true',help='Historical compatibility only: use the superseded two-level replay')
    advance = sub.add_parser('advance-ledger-draft')
    for name in ('repo','prior-ledger','out'):
        advance.add_argument('--'+name,type=Path,required=True)
    advance.add_argument('--prior-sha256',required=True)
    advance.add_argument('--ref',default='HEAD')
    advance.add_argument('--move',action='append',nargs=2,default=[],metavar=('FROM','TO'))
    advance.add_argument('--restore',action='append',nargs=2,default=[],metavar=('ID','PATH'))
    advance.add_argument('--derived-from',action='append',nargs=2,default=[],metavar=('BORN_PATH','PARENT_ID'))
    assessment = sub.add_parser('review-cells')
    for name in ('repo','ledger','evidence','out'):
        assessment.add_argument('--'+name,type=Path,required=True)
    assessment.add_argument('--review-sha256',required=True)
    assessment.add_argument('--authority',type=Path)
    assessment.add_argument('--authority-sha256')
    assessment.add_argument('--flow-parser',type=Path,help='Pinned Acorn input for verifying source-derived review scopes')
    assessment.add_argument('--ref',default='HEAD')
    assessment.add_argument('--reviewed-only',action='store_true',help='Write only declared independent review rows; keep full population and hold counts')
    pack = sub.add_parser('prepare-review-pack')
    for name in ('repo','ledger','out'):
        pack.add_argument('--'+name,type=Path,required=True)
    pack.add_argument('--ref',default='HEAD')
    pack.add_argument('--path',action='append',required=True)
    pack.add_argument('--cursor')
    pack.add_argument('--batch-size',type=int,default=16)
    pack.add_argument('--flow-parser',type=Path,help='Pinned Acorn input for exact Python and JavaScript statement units')
    from runtime_statement_evidence import NODE_FIXTURES, PYTHON_FIXTURES
    execution = sub.add_parser('capture-statement-execution')
    for name in ('repo','ledger','flow-parser','out'):
        execution.add_argument('--'+name,type=Path,required=True)
    execution.add_argument('--fixture',required=True,choices=sorted(NODE_FIXTURES.keys()|PYTHON_FIXTURES.keys()))
    execution.add_argument('--path',action='append',required=True)
    parser_check=sub.add_parser('verify-flow-parser',help='Verify a supplied exact Acorn input without launching a fixture')
    parser_check.add_argument('--flow-parser',type=Path,required=True)
    browser = sub.add_parser('bind-browser-execution')
    for name in ('repo','ledger','out'):
        browser.add_argument('--'+name,type=Path,required=True)
    browser.add_argument('--flow-parser',type=Path)
    owner = browser.add_mutually_exclusive_group(required=True)
    owner.add_argument('--fixtures',type=Path)
    owner.add_argument('--initial-route-observation',nargs=2,metavar=('RECEIPT','SHA256'))
    browser.add_argument('--path',action='append',default=[])
    qualification = sub.add_parser('bind-qualification-execution')
    for name in ('repo','ledger','flow-parser','report','capture-dir','out'):
        qualification.add_argument('--'+name,type=Path,required=True)
    qualification.add_argument('--report-sha256',required=True)
    scorecard = sub.add_parser('scorecard')
    for name in ('repo','ledger','out'):
        scorecard.add_argument('--'+name,type=Path,required=True)
    for name in ('prior-ledger','scope-proposals','flow-parser','review-evidence','authority','fixture-receipt'):
        scorecard.add_argument('--'+name,type=Path)
    scorecard.add_argument('--prior-replay-step',action='append',nargs=2,default=[],metavar=('PACKET','SUMMARY_SHA256'))
    for flag in ('merge-packet','left','right'):
        scorecard.add_argument('--prior-'+flag,nargs=2,metavar=('PATH','SHA256'))
    scorecard.add_argument('--prior-branch-step',action='append',nargs=3,default=[],metavar=('SIDE','PACKET_OR_PLAN','SHA256'))
    scorecard.add_argument('--prior-allow-partial-history',action='store_true')
    scorecard.add_argument('--review-sha256')
    scorecard.add_argument('--authority-sha256')
    scorecard.add_argument('--independent-review',action='append',nargs=4,default=[],
                           metavar=('DIRECTORY','REVIEW_SHA256','AUTHORITY','AUTHORITY_SHA256'),
                           help='Add a separately verified exact, non-overlapping independent review')
    scorecard.add_argument('--fixture-receipt-sha256')
    scorecard.add_argument('--responsibility-evidence',nargs=2,metavar=('FILE','SHA256'),
                           help='Exact source-backed context proposals, never context registration')
    scorecard.add_argument('--qualification-receipt',type=Path)
    scorecard.add_argument('--qualification-receipt-sha256')
    scorecard.add_argument('--qualification-run',action='append',nargs=2,default=[],metavar=('REPORT','SHA256'))
    scorecard.add_argument('--advisory',action='store_true',help='Include capability and bounded health evidence')
    scorecard.add_argument('--prior-scorecard',nargs=2,metavar=('DIRECTORY','SHA256'),
                           help='Retain historical cohort review hints with an exact prior ledger')
    scorecard.add_argument('--markdown-reference-pwsh',type=Path,
                           help='Compare native Markdown fragment results with local PowerShell 7 Markdig')
    scorecard.add_argument('--require-complete-admission',action='store_true',
                           help='Fail after reporting unless all cells have verified signed admissions')
    scorecard.add_argument('--runtime-receipt',type=Path,action='append',default=[])
    scorecard.add_argument('--ref',default='HEAD')
    scorecard.add_argument('--cohort',nargs=2,action='append',default=[],metavar=('DIRECTORY','SHA256'))
    scorecard.add_argument('--admitted-cohort',nargs=8,action='append',default=[],
                           metavar=('PACKET','PACKET_PIN','REVIEW','REVIEW_PIN','AUTHORITY','AUTHORITY_PIN',
                                    'RECEIPT','RECEIPT_PIN'))
    scorecard.add_argument('--admission-trust',nargs=6,
                           metavar=('REGISTRY','ANCHOR','ANCHOR_PIN','ALLOWED_SIGNERS','SIGNERS_PIN','EXPECTED_HEAD'))
    advisory_commands=('find-capability','advisory-cell','advisory-context','advisory-impact','compare-advisory',
                       'benchmark-advisory','review-advisory')
    import analyzer_evidence
    for name in advisory_commands:
        command=sub.add_parser(name)
        command.add_argument('--repo',type=Path,required=True)
        command.add_argument('--scorecard',type=Path,required=name not in ('find-capability','advisory-cell','benchmark-advisory','compare-advisory'),
                             help='Advisory directory. Search, benchmark, compare and cell lookup default to committed source only.')
        command.add_argument('--ref',default='HEAD')
        command.add_argument('--scorecard-sha256')
        command.add_argument('--limit',type=int,default=12)
        if name in ('find-capability','advisory-cell'):
            analyzer_evidence.receipt_argument(command)
        if name=='find-capability':
            command.add_argument('--term',required=True)
            command.add_argument('--prefix')
            command.add_argument('--context')
            command.add_argument('--analyzer-evidence',action='store_true',help='Add advisory analyzer observations')
        elif name=='compare-advisory':
            command.add_argument('--prior-scorecard',type=Path)
            command.add_argument('--prior-ref',required=True)
            command.add_argument('--prior-sha256')
            command.add_argument('--prior-fixture-receipt',nargs=2,metavar=('FILE','SHA256'))
            command.add_argument('--staged-preview',nargs=2,metavar=('FILE','SHA256'))
        elif name=='benchmark-advisory':
            command.add_argument('--queries',type=Path,required=True)
        elif name=='review-advisory':
            command.add_argument('--plan',type=Path,required=True)
            command.add_argument('--evidence-root',type=Path,required=True)
            command.add_argument('--flow-parser',type=Path)
        else:
            command.add_argument('--key',required=True)
            if name=='advisory-cell':
                command.add_argument('--analyzer-evidence',action='store_true',help='Add advisory analyzer observations')
                command.add_argument('--flow-parser',type=Path)
                command.add_argument('--qualification-run',nargs=2,metavar=('REPORT','SHA256'),
                                     help='Confirm retained named outcomes from one exact affected run')
    add_reviewed_read_arguments(sub)
    q=sub.add_parser('query'); q.add_argument('--registry',type=Path,required=True); q.add_argument('--term',default=''); q.add_argument('--limit',type=int,default=30)
    for name in ('status', 'cell', 'search', 'plan-index'):
        command = sub.add_parser(name)
        command.add_argument('--repo', type=Path, required=True)
        if name=='plan-index':
            evidence=command.add_mutually_exclusive_group(required=True)
            evidence.add_argument('--diagnostics',type=Path)
            evidence.add_argument('--scorecard',type=Path)
            command.add_argument('--scorecard-sha256')
            command.add_argument('--ledger',type=Path)
        else:
            command.add_argument('--diagnostics', type=Path, required=True)
        if name == 'cell':
            command.add_argument('--key', required=True)
        if name == 'search':
            command.add_argument('--term', required=True)
            command.add_argument('--limit', type=int, default=30)
    from producer_batches import arguments, execute
    arguments(sub)
    from cohort_admission import add_arguments, cli
    add_arguments(sub)
    analyzer_evidence.arguments(sub); import cli_extensions; extensions=cli_extensions.register(sub)
    args=p.parse_args()
    if args.command in ('register-external-identity','register-inline-identity'):
        from identity_issuance import register_external, register_inline
        signatures={role:getattr(args,role+'_signature') for role in ('producer','reviewer','custodian')}
        register = register_inline if args.command == 'register-inline-identity' else register_external
        print(json.dumps(register(args.repo,args.registry,args.anchor,args.anchor_sha256,
              args.allowed_signers,args.plan,args.plan_sha256,args.ledger,args.sidecar,signatures),
              sort_keys=True)); return
    if args.command == 'identity-readiness':
        from identity_readiness_preview import execute
        print(json.dumps(execute(args),sort_keys=True)); return
    if args.command.endswith('-cohort'):
        cli(args)
    elif args.command=='analyzer-evidence' or args.command in extensions:
        extensions.get(args.command,analyzer_evidence).cli(args)
    elif args.command=='inventory':
        inventory(args.repo,args.ref,args.out)
    elif args.command=='build-cell-registry':
        from cell_registry import build
        result=build(args.repo,args.ref,args.ledger,args.ledger_sha256,args.out,parser=args.flow_parser,
                     cohorts=[(Path(folder),pin) for folder,pin in args.cohort],
                     producer_runs=[(Path(folder),pin) for folder,pin in args.producer_run])
        print(json.dumps(result,sort_keys=True))
    elif args.command=='assess-cell-registry':
        from bulk_assessment import apply
        result=apply(args.repo,args.ref,args.registry,args.registry_sha256,args.scorecard,args.scorecard_sha256,
                     args.out,batch_size=args.batch_size,max_batches=args.max_batches)
        print(json.dumps(result,sort_keys=True))
    elif args.command=='produce-cell-assessments':
        result=execute(args.repo,args.ref,args.ledger,args.registry,args.registry_sha256,
            args.scorecard,args.scorecard_sha256,args.release,args.release_sha256,args.out,
            queue=args.queue,queue_pin=args.queue_sha256,producer=args.producer,batch_size=args.batch_size,
            max_batches=args.max_batches,jobs=args.jobs,cells=args.cell,
            flow_parser=args.flow_parser,runtime_paths=args.runtime_receipt,semantic_packets=args.semantic_packet)
        print(json.dumps(result,sort_keys=True))
    elif args.command=='reconcile-ledgers':
        from ledger_genesis import merge_inputs, reconcile_branches
        sources=(args.repo,args.base_ledger,args.left_ledger,args.right_ledger)
        pins=(args.base_sha256,args.left_sha256,args.right_sha256)
        if args.preview_conflicts:
            from ledger import endpoint_conflicts
            if not all(pins) or args.ref is not None or args.restoration or args.branch_move or args.branch_step or args.legacy_two_level_replay:
                raise ValueError('Preview requires all three pins and no merge ref or branch witnesses')
            histories,digests=merge_inputs(*sources,pins)
            result=endpoint_conflicts(*histories)
            result.update(inputLedgerSha256=digests,commits={side:h['commit'] for side,h in zip(('base','left','right'),histories)})
            print(json.dumps(result,sort_keys=True))
        else:
            reconcile_branches(*sources,'HEAD' if args.ref is None else args.ref,args.out,
                               restorations=args.restoration,moves=args.branch_move,branch_steps=args.branch_step,
                               input_pins=pins,allow_depth_three=False if args.legacy_two_level_replay else None)
    elif args.command=='advance-ledger-draft':
        from ledger_genesis import advance_draft
        advance_draft(args.repo,args.prior_ledger,args.prior_sha256,args.ref,args.out,
                      moves=args.move,restorations=args.restore,derivations=args.derived_from)
    elif args.command=='review-cells':
        from cell_review import run
        run(args.repo,args.ref,args.ledger,args.evidence,args.review_sha256,args.out,
            args.authority,args.authority_sha256,flow_parser=args.flow_parser,reviewed_only=args.reviewed_only)
    elif args.command=='prepare-review-pack':
        from review_pack import run
        run(args.repo,args.ref,args.ledger,args.path,args.cursor,args.batch_size,args.out,flow_parser=args.flow_parser)
    elif args.command=='capture-statement-execution':
        from runtime_statement_evidence import acquire
        acquire(args.repo,args.ledger,args.flow_parser,args.fixture,args.path,args.out)
    elif args.command=='verify-flow-parser':
        from js_measurement import PARSER_SHA, verified_flow_parser
        resolved=verified_flow_parser(args.flow_parser)
        print(json.dumps(dict(status='DEX_FLOW_PARSER_OK',path=str(resolved),sha256=PARSER_SHA)))
    elif args.command=='bind-browser-execution':
        from browser_execution_evidence import bind_initial_route, build
        if args.initial_route_observation:
            if args.flow_parser or args.path:
                p.error('An initial route observation cannot request statement mapping')
            receipt, pin = args.initial_route_observation
            bind_initial_route(args.repo.resolve(),args.ledger,Path(receipt),pin,args.out)
        else:
            if args.flow_parser is None:
                p.error('Browser fixture statement mapping requires --flow-parser')
            build(args.repo.resolve(),args.ledger,args.flow_parser,args.fixtures,args.path,args.out)
    elif args.command=='bind-qualification-execution':
        from qualification_evidence import bind
        bind(args.repo,args.ledger,args.flow_parser,args.report,args.report_sha256,args.capture_dir,args.out)
    elif args.command=='scorecard':
        from scorecard import run
        merge=(args.prior_merge_packet,args.prior_left,args.prior_right,args.prior_branch_step)
        if (any(merge) or args.prior_allow_partial_history) and (not all(merge) or not args.prior_ledger or args.prior_replay_step):
            p.error('Merge scorecard replay requires a prior ledger, merge and side pins, branch steps, and no linear steps')
        prior_merge=(*merge[0],*merge[1:],args.prior_allow_partial_history) if all(merge) else None
        review = (args.review_evidence,args.review_sha256,args.authority,args.authority_sha256)
        if any(review) and not all(review):
            p.error('Scorecard independent review requires its evidence, authority and both digests')
        fixture = (args.fixture_receipt,args.fixture_receipt_sha256)
        qualification=(args.qualification_receipt,args.qualification_receipt_sha256)
        if any(fixture) and not all(fixture):
            p.error('Scorecard fixture evidence requires its receipt and digest')
        if any(qualification) and not all(qualification):
            p.error('Scorecard qualification evidence requires its receipt and digest')
        if args.admitted_cohort and not args.admission_trust:
            p.error('Scorecard admitted cohorts require --admission-trust')
        trust=tuple(Path(value) if index in (0,1,3) else value
                    for index,value in enumerate(args.admission_trust)) if args.admission_trust else None
        renderer = args.markdown_reference_pwsh
        if renderer is None and args.advisory and (configured:=os.getenv('EVEOS_DEX_MARKDOWN_REFERENCE_PWSH')):
            renderer=Path(configured)
        report=run(args.repo,args.ref,args.ledger,args.out,prior_path=args.prior_ledger,proposal_path=args.scope_proposals,
            parser=args.flow_parser,review_binding=review if all(review) else None,prior_replay=args.prior_replay_step,
            additional_review_bindings=[(Path(directory),pin,Path(authority),authority_pin)
                                        for directory,pin,authority,authority_pin in args.independent_review],
            prior_merge=prior_merge,
            prior_scorecard_binding=(Path(args.prior_scorecard[0]),args.prior_scorecard[1]) if args.prior_scorecard else None,
            fixture_binding=fixture if all(fixture) else None,
            cohort_bindings=[(Path(directory),digest) for directory,digest in args.cohort],
            admission_bindings=[tuple(Path(value) if index%2==0 else value for index,value in enumerate(binding))
                                for binding in args.admitted_cohort],advisory=args.advisory,runtime_paths=args.runtime_receipt,
            qualification=qualification if all(qualification) else None,
            admission_trust=trust,
            qualification_runs=[(Path(path),pin) for path,pin in args.qualification_run],
            markdown_reference_pwsh=renderer,
            responsibility_binding=(Path(args.responsibility_evidence[0]),args.responsibility_evidence[1])
                                    if args.responsibility_evidence else None)
        if args.require_complete_admission and not report['signedAdmissionCoverage']['complete']:
            raise ValueError('Snapshot has incomplete signed admission coverage')
    elif args.command=='advisory-scoped-effect':
        from scorecard_scoped import reviewed_read_command
        print(json.dumps(reviewed_read_command(args),indent=2,ensure_ascii=True))
    elif args.command in advisory_commands:
        if not 1<=args.limit<=100:
            p.error('Advisory output limit must be 1..100')
        if args.command=='compare-advisory' and args.scorecard and not args.prior_scorecard:
            p.error('Evidence comparison requires --prior-scorecard')
        if args.scorecard is None:
            from checkout_discovery import lookup
            print(json.dumps(lookup(args),indent=2,ensure_ascii=True))
            return
        from advisory_query import View, compare
        view=View(args.repo,args.ref,args.scorecard,args.scorecard_sha256)
        if args.command=='find-capability':
            result=view.search(args.term,prefix=args.prefix,context=args.context,limit=args.limit)
        elif args.command=='benchmark-advisory':
            from advisory_benchmark import evaluate
            result=view.result(benchmark=evaluate(view.search,view.paths,args.queries,args.limit))
        elif args.command=='review-advisory':
            from advisory_reviews import build
            result=build(args.repo,view,args.plan,args.evidence_root,args.flow_parser)
        elif args.command=='compare-advisory':
            earlier=View(args.repo,args.prior_ref,args.prior_scorecard,args.prior_sha256)
            prior_fixture=(Path(args.prior_fixture_receipt[0]),args.prior_fixture_receipt[1]) if args.prior_fixture_receipt else None
            result=compare(args.repo,earlier,view,prior_fixture=prior_fixture)
            if args.staged_preview:
                from index_admission import reconcile_committed_preview
                artifact,digest=args.staged_preview
                result['stagedToCommitted']=reconcile_committed_preview(args.repo,earlier,view,result,Path(artifact),digest)
            result['advisoryPeerCount']=len(result['advisoryPeers'])
            continuity=result['nativeContractContinuity']
            continuity['observations']=continuity['observations'][:args.limit]
            for key in ('advisoryPeers','candidateImpacts'):
                result[key]=result[key][:args.limit]
        else:
            method={'advisory-cell':view.profile,'advisory-context':view.context,'advisory-impact':view.retirement}
            bound={}
            if args.command=='advisory-cell' and args.qualification_run:
                report,digest=args.qualification_run
                bound['qualification_run']=(Path(report),digest)
            result=method[args.command](args.key,args.limit,**bound)
            if args.command=='advisory-cell' and args.flow_parser is not None:
                from markdown_reference_evidence import markdown_consumer_roles
                path=view.locate(view.identify(args.key))['path']
                result['markdownConsumerRoles']=markdown_consumer_roles(args.repo,view.commit,path,args.flow_parser,args.limit)
        if getattr(args,'analyzer_evidence',False) or getattr(args,'execution_receipt',None):
            analyzer_evidence.attach(args,result,view.commit,None if args.command=='find-capability' else view.locate(view.identify(args.key))['path'])
        print(json.dumps(result,indent=2,ensure_ascii=True))
    elif args.command == 'query':
        if not 1<=args.limit<=1000: p.error('limit must be 1..1000')
        print(json.dumps(query(args.registry,args.term,args.limit),indent=2))
    elif args.command=='plan-index' and args.scorecard:
        from index_admission import preview_current
        if not args.scorecard_sha256 or args.ledger is None:
            p.error('Current staged preview requires --scorecard-sha256 and --ledger')
        print(json.dumps(preview_current(args.repo,args.scorecard,args.scorecard_sha256,args.ledger),indent=2))
    else:
        from workbench import Workbench
        from index_admission import preview
        if args.command=='plan-index' and (args.scorecard_sha256 is not None or args.ledger is not None):
            p.error('Historical staged preview does not accept --scorecard-sha256 or --ledger')
        w = Workbench(args.diagnostics)
        w.verify_repo(args.repo)
        if args.command == 'status': result = w.status()
        elif args.command == 'cell': result = w.cell(args.key)
        elif args.command == 'search': result = w.search(args.term,args.limit)
        else: result = preview(args.repo,w)
        print(json.dumps(result,indent=2))


if __name__=='__main__':
    try: main()
    except (ValueError,OSError,RuntimeError,KeyError,TypeError) as exc:
        print('DEX_ERROR:',exc,file=sys.stderr); sys.exit(1)
