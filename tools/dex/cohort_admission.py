"""Verify a distinct reviewer and authority for exact cohort admission."""
from cell_review import canonical, require, sha, ARTIFACT_NAME
from cell_review_policy import assess, load_review
from cohort_packet import verified_packet, external
from scorecard import exact_ledger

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
    approval_rows = reviewed.get('denominatorApprovals',[])
    approvals = {(row['id'],row['kind']):row for row in approval_rows}
    require(len(approvals)==len(approval_rows) and approvals.keys()==scope_keys.keys(),
            'Every cohort clause requires one independent denominator approval')
    for key,row in approvals.items():
        require(row.get('scopeFingerprint')==sha(canonical(scope_keys[key]))
                and isinstance(row.get('closureRationale'),str) and len(row['closureRationale'].strip())>=24
                and row.get('disposition')=='WHOLE_CLAUSE_DENOMINATOR'
                and row.get('openObjections')==[], 'Whole-clause closure or objections require review')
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


def admit(repo, ref, ledger_path, packet_dir, packet_hash, review_dir, review_hash, authority_file, authority_hash):
    from cell_review_policy import read_json
    packet,scope = verified_packet(repo,ref,ledger_path,packet_dir,packet_hash)
    review_scope,review,witnesses = load_review(review_dir.resolve(),review_hash,authority_file,authority_hash)
    require(review_scope==scope,'Independent review defines a different denominator')
    authority = read_json(authority_file.absolute(),authority_hash)
    ledger, entries, _ = exact_ledger(repo,ref,ledger_path)
    rows,_ = assess(entries,ledger,scope,review,witnesses)
    report = authorize(packet,scope,review,rows,authority,packet_hash,review_hash)
    return dict(report,authoritySha256=authority_hash)


def cli(args):
    from cohort_packet import prepare, change_report
    if args.command=='prepare-cohort':
        packet = prepare(args.repo,args.ref,args.ledger,args.plan,args.out,args.release)
        print('DEX_COHORT_PREPARED',len(packet['cells']),packet['readyForReviewCells'],sha(canonical(packet)))
        return
    bundle = (args.repo,args.ref,args.ledger,args.packet,args.packet_sha256)
    if args.command=='admit-cohort':
        result = admit(*bundle,args.review_evidence,args.review_sha256,args.authority,args.authority_sha256)
    else:
        packet,scope = verified_packet(*bundle)
        result = change_report(args.repo,args.target,packet,scope) if args.command=='compare-cohort' else packet
    target = external(args.out,args.repo)
    with target.open('xb') as stream:
        stream.write(canonical(result))
    print('DEX_COHORT_'+args.command.split('-')[0].upper(),sha(canonical(result)))


def add_arguments(sub):
    from pathlib import Path
    for name in ('prepare-cohort','verify-cohort','admit-cohort','compare-cohort'):
        cmd = sub.add_parser(name)
        for key in ('repo','ledger','out'):
            cmd.add_argument('--'+key,type=Path,required=True)
        cmd.add_argument('--ref',default='HEAD')
        if name=='prepare-cohort':
            cmd.add_argument('--plan',type=Path,required=True)
            cmd.add_argument('--release',type=Path)
            continue
        cmd.add_argument('--packet',type=Path,required=True)
        cmd.add_argument('--packet-sha256',required=True)
        if name=='compare-cohort':
            cmd.add_argument('--target',required=True)
        if name=='admit-cohort':
            for key in ('review-evidence','authority'):
                cmd.add_argument('--'+key,type=Path,required=True)
            for key in ('review-sha256','authority-sha256'):
                cmd.add_argument('--'+key,required=True)
