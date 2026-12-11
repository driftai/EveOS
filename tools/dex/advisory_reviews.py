"""Replay source-bound advisory findings without exercising admission authority."""
import ast
import json
from pathlib import PurePosixPath
import re

from cell_review import CLAUSES, CRITICALITY, HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git

SCHEMA='eveos.dex.advisory-review-plan.v1'
DISPOSITIONS={'intentional-redundancy','complementary','compatibility-preservation','avoidable-duplication',
              'confirmed-supersession','fragmented-ownership','contract-divergence','compatible-interface','unresolved'}
CONFIDENCE={'bounded-static','observed-fixture','unknown'}
SUPPORTED_FINDINGS={'avoidable-duplication','confirmed-supersession','fragmented-ownership','contract-divergence'}


def evidence(root, binding):
    relative=PurePosixPath(binding['path'])
    require(not relative.is_absolute() and relative.parts and '..' not in relative.parts
            and '\\' not in binding['path'] and ':' not in binding['path'] and HEX.fullmatch(binding['sha256']),
            'Invalid advisory evidence path or digest')
    path=root.joinpath(*relative.parts)
    require(path.resolve()==path,'Advisory evidence path must remain inside its exact directory')
    require(sha(read_bounded(path))==binding['sha256'],'Advisory evidence digest differs')
    return {'path':relative.as_posix(),'sha256':binding['sha256']}


def verified_cell(view, binding):
    cid=view.identify(binding['path'])
    row=view.locate(cid)
    require(row['revision']==binding['revision'],'Advisory assessment source revision changed')
    return row


def qualified_remediation(repo, view, root, repair, tests):
    from qualification_evidence import catalog, parse_report
    supplied=repair['qualification']
    claim=evidence(root,supplied['report'])
    raw=read_bounded(root/claim['path'])
    require(sha(raw)==claim['sha256'],'Remediation qualification report changed')
    gates,_,profile,_=parse_report(repo,dict(commit=view.commit,tree=view.tree),raw)
    name=supplied['fixture']
    policy=catalog(repo,view.commit)[name]
    require(repair['path'] in policy['sources'] and policy['entry'] in {row['path'] for row in tests}
            and policy['marker'] in gates.get(policy['gate'],set()),
            'Remediation qualification must exercise the changed cell through its exact fixture')
    return dict(fixture=name,gate=policy['gate'],profile=profile,report=claim,scope=policy['scope'])


INDEX_DOMAIN='ordered-same-index-stable-data-property-intrinsic-number-safe-limit-v1'


def finite_index_difference(producer, required, domain):
    """Check one representative of each Boolean region and integer subdomain.

    All cut points are bounded integers. Half steps are exactly representable.
    Outside the cuts, inequalities are constant. Inside each interval, they
    are constant except for the optional integer guard.
    """
    def matches(predicate, index, limit):
        low=predicate['lower']
        return ((not predicate['integerOnly'] or index % 1 == 0)
                and (index >= low['value'] if low['inclusive'] else index > low['value'])
                and (index <= limit if predicate['upperInclusive'] else index < limit))

    unresolved=False
    for limit in range(domain['limits'][0],domain['limits'][1]+1):
        cuts={producer['lower']['value'],required['lower']['value'],limit}
        for index in sorted({x+d for x in cuts for d in (-1,-0.5,0,0.5,1)}):
            integer=index % 1 == 0
            if not integer and domain['numeric']=='integer':
                continue
            left,right=matches(producer,index,limit),matches(required,index,limit)
            if left==right:
                continue
            if not integer and domain['numeric']=='fraction-unestablished':
                unresolved=True
                continue
            return ('DIVERGENT','A supported index and limit disagree.',
                    dict(index=index,limit=limit,producerAllows=left,consumerRequires=right))
    if unresolved:
        return 'UNKNOWN','Fractional disagreement found, but its admissibility is not established.',None
    return 'COMPATIBLE','No disagreement in any supported numeric region.',None


def compare_index_signal(group, binding):
    """Compare bounded evidence, never infer a contract from a flag name.

    The domain is producer then consumer with identical inputs, no intervening
    writes, a writable Boolean global, an ordinary stable policy property with
    a positive safe integer value, and the standard Number.isInteger intrinsic.
    """
    simple={'domain','requiredField','upperInclusive'}
    require(isinstance(binding,dict) and simple<=binding.keys()
            and isinstance(binding['requiredField'],str)
            and re.fullmatch(r'[A-Za-z_$][\w$]{0,159}',binding['requiredField'],re.ASCII)
            and type(binding['upperInclusive']) is bool,'Invalid index-signal contract premise')
    domain=binding['domain']
    finite=isinstance(domain,dict)
    if finite:
        limits=domain.get('limits')
        lower=binding.get('lower')
        require(set(binding)==simple|{'lower','integerOnly'} and set(domain)=={'numeric','limits'}
                and domain['numeric'] in ('integer','finite-number','fraction-unestablished')
                and isinstance(limits,list) and len(limits)==2 and all(type(n) is int for n in limits)
                and 1<=limits[0]<=limits[1]<=1000000 and limits[1]-limits[0]<256
                and isinstance(lower,dict) and set(lower)=={'value','inclusive'}
                and type(lower['value']) is int and abs(lower['value'])<=1000000
                and type(lower['inclusive']) is bool and type(binding['integerOnly']) is bool,
                'Invalid bounded numeric producer-consumer domain')
    else:
        require(set(binding)==simple and domain in (None,INDEX_DOMAIN),'Invalid index-signal contract premise')
    unknown=lambda reason:dict(result='UNKNOWN',reason=reason,required=binding)
    if binding['domain'] is None:
        return unknown('The supported runtime/input domain is not established.')
    writes=[s for s in group['signalSites'] if s['role']=='write']
    reads=[s for s in group['signalSites'] if s['role']=='compare']
    if len(writes)!=1 or len(reads)!=1 or writes[0]['cell']==reads[0]['cell']:
        return unknown('The bounded scope does not have one exact publisher and consumer.')
    produced=writes[0].get('closedIndexShape',{})
    consumer=reads[0].get('closedIndexShape',{})
    if produced.get('kind')!='integer-index-publisher' or consumer.get('kind')!='integer-index-selected-by-flag':
        return unknown('The exact wrapper, value, or consumer syntax is unsupported.')
    if produced.get('receiver') not in ('window','globalThis') or produced['receiver']!=consumer.get('receiver'):
        return unknown('The same global receiver is not established by the exact wrappers.')
    if produced['field']!=binding['requiredField']:
        return unknown('No proven relation between distinct configuration properties.')
    if finite:
        if 'lower' not in produced or 'integerOnly' not in produced:
            return unknown('Current numeric comparison requires a pinned predicate-shape measurement.')
        status,reason,witness=finite_index_difference(produced,binding,domain)
        result=dict(result=status,producer=produced,required=binding,reason=reason)
        return dict(result,witness=witness) if witness else result
    if produced.get('lower',{'value':0,'inclusive':True})!={'value':0,'inclusive':True} or not produced.get('integerOnly',True):
        return unknown('The simple bound requires the exact nonnegative integer guard.')
    same=produced['upperInclusive']==binding['upperInclusive']
    result=dict(result='COMPATIBLE' if same else 'DIVERGENT',producer=produced,required=binding,
                reason='Same integer lower/upper conditions for every bound in scope.' if same else
                       'For every permitted positive limit, index equal to that limit yields different results.')
    if not same:
        result['witness']=dict(index='configured-limit',producerAllows=produced['upperInclusive'],
                               consumerRequires=binding['upperInclusive'])
    return result


def index_contract_premise(root, proofs, path, group, cells):
    """Bind required domain/predicate to the reviewed evidence, not the plan author's inline claim."""
    matches=[proof for proof in proofs if proof['path']==path]
    require(isinstance(path,str) and len(matches)==1,'Index-signal premise must name one pinned evidence file')
    claim=matches[0]
    raw=read_bounded(root/claim['path'])
    require(sha(raw)==claim['sha256'],'Index-signal premise evidence changed')
    data=json.loads(raw,object_pairs_hook=unique_fields)
    expected=sorted((dict(id=row['id'],revision=row['revision']) for row in cells),key=lambda row:row['id'])
    require(isinstance(data,dict) and set(data)=={'schema','candidateGroup','cellRevisions','required'}
            and data['schema']=='eveos.dex.index-signal-premise.v1' and data['candidateGroup']==group
            and data['cellRevisions']==expected,'Index-signal premise does not bind the exact group and revisions')
    return data['required'],claim


def historical_supersession(repo, commit, predecessor, successor, binding, revisions):
    require(isinstance(binding,dict) and set(binding)=={'commit','revision','oldFunction','newFunction'}
            and all(isinstance(binding[key],str) and re.fullmatch(r'[0-9a-f]{40}',binding[key])
                    for key in ('commit','revision'))
            and all(isinstance(binding[key],str) and re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]{0,159}',binding[key])
                    for key in ('oldFunction','newFunction'))
            and predecessor.endswith('.py') and successor.endswith('.py')
            and binding['commit']!=commit and binding['revision']!=revisions[predecessor],
            'Historical supersession needs a changed ancestral Python definition')
    git(repo,'merge-base','--is-ancestor',binding['commit'],commit)
    for ref,path,oid,name in (
            (binding['commit'],predecessor,binding['revision'],binding['oldFunction']),
            (commit,successor,revisions[successor],binding['newFunction'])):
        ent=git(repo,'ls-tree','-lz',ref,'--',':(literal)'+path)
        head,sep,tail=ent.partition(b'\t')
        values=head.split()
        require(sep and tail==path.encode()+b'\0' and len(values)==4
                and values[0] in (b'100644',b'100755') and values[1:3]==[b'blob',oid.encode()]
                and int(values[3])<=1024*1024, 'Historical supersession source object differs')
        source=ast.parse(git(repo,'cat-file','blob',oid))
        require(sum(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==name
                    for node in source.body)==1, 'Supersession definition anchor missing or ambiguous')
    return binding


def compare_supersession(repo, root, proofs, premise_path, cells, commit, tree, parser=None):
    """Reconcile evidence-stated obligations, never infer them from source age."""
    matches=[proof for proof in proofs if proof['path']==premise_path]
    require(len(matches)==1,'Supersession must name one pinned evidence file')
    proof=matches[0]
    raw=read_bounded(root/proof['path'])
    require(sha(raw)==proof['sha256'],'Supersession premise evidence changed')
    premise=json.loads(raw,object_pairs_hook=unique_fields)
    expected={row['path']:row['revision'] for row in cells}
    fields={'schema','commit','tree','revisions','predecessor','successor','scope','consumerClosure','obligations'}
    require(isinstance(premise,dict) and fields<=premise.keys()<=fields|{'history','retainedRouteEvidence'}
            and premise['schema']=='eveos.dex.supersession-premise.v1'
            and (premise['commit'],premise['tree'],premise['revisions'])==(commit,tree,expected),
            'Supersession must bind the exact snapshot and cell revisions')
    old,new=premise['predecessor'],premise['successor']
    require(isinstance(old,str) and isinstance(new,str) and (old!=new or 'history' in premise) and {old,new}<=expected.keys()
            and isinstance(premise['scope'],str) and 8<=len(premise['scope'].strip())<=500
            and premise['consumerClosure'] in ('bounded','unresolved'),
            'Invalid supersession relationship or scope')
    history=(historical_supersession(repo,commit,old,new,premise['history'],expected)
             if 'history' in premise else None)
    rows=premise['obligations']
    require(isinstance(rows,dict) and 1<=len(rows)<=32,'Supersession needs a nonempty bounded denominator')
    remaining,unknown=[],[]
    for name,row in sorted(rows.items()):
        require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',name) and isinstance(row,dict)
                and set(row)=={'consumer','coverage','activation','basis'}
                and isinstance(row['consumer'],str) and row['consumer'] in expected
                and row['coverage'] in ('equivalent','retained','unknown')
                and row['activation'] in ('routed','legacy','unknown')
                and isinstance(row['basis'],str) and 8<=len(row['basis'].strip())<=1000,
                'Invalid supersession obligation')
        if row['coverage']=='retained' or row['activation']=='legacy':
            remaining.append(name)
        elif row['coverage']!='equivalent' or row['activation']!='routed':
            unknown.append(name)
    result=('RETAINED_OBLIGATION' if remaining else 'UNKNOWN'
            if unknown or premise['consumerClosure']!='bounded' else 'COVERED_IN_SCOPE')
    corroboration=dict(state='STATED_PREMISES_ONLY')
    if 'retainedRouteEvidence' in premise:
        from structural_measurement import retained_route_observation
        corroboration=retained_route_observation(repo,root,proofs,premise['retainedRouteEvidence'],
                                                 expected,old,new,rows,commit,tree,parser)
        if corroboration['state']=='SOURCE_CORROBORATED':
            remaining=[corroboration['obligation']]
            unknown=sorted(rows.keys()-set(remaining))
            result='RETAINED_OBLIGATION'
        else:
            result,remaining,unknown='UNKNOWN',[],sorted(rows)
    return dict(result=result,scope=premise['scope'],predecessor=old,successor=new,corroboration=corroboration,
                reviewedObligations=len(rows),retained=remaining,unresolved=unknown,
                consumerClosure='unresolved' if 'retainedRouteEvidence' in premise else premise['consumerClosure'],premiseEvidence=proof,
                retirementAuthorized=False,**(dict(history=history) if history is not None else {}))


def compare_representation(repo, root, proofs, premise_path, cells, commit, tree):
    from structural_measurement import canonical_json_byte_contract, canonical_json_representation

    matches=[proof for proof in proofs if proof['path']==premise_path]
    require(len(matches)==1,'Representation comparison must name one pinned evidence file')
    proof=matches[0]
    raw=read_bounded(root/proof['path'])
    require(sha(raw)==proof['sha256'],'Representation premise evidence changed')
    premise=json.loads(raw,object_pairs_hook=unique_fields)
    expected={row['path']:row['revision'] for row in cells}
    require(isinstance(premise,dict) and set(premise)=={'schema','commit','tree','revisions','anchors','consumer',
            'relationship','domain'} and premise['schema']=='eveos.dex.json-representation-premise.v1'
            and (premise['commit'],premise['tree'],premise['revisions'])==(commit,tree,expected),
            'Representation must bind the exact snapshot and cells')
    domain,relationship=premise['domain'],premise['relationship']
    anchors=premise['anchors']
    require(domain in ('printable-ascii-json','ascii-json','unicode-scalar-json','unknown')
            and relationship in ('same-bytes-required','separate-protocols','unknown')
            and isinstance(premise['consumer'],str) and premise['consumer'] in expected
            and isinstance(anchors,list) and len(anchors)==2,'Invalid representation comparison scope')
    forms=[]
    for anchor in anchors:
        require(isinstance(anchor,dict) and set(anchor)=={'path','function'}
                and isinstance(anchor['path'],str) and anchor['path'].endswith('.py') and anchor['path'] in expected
                and isinstance(anchor['function'],str) and re.fullmatch(r'[a-zA-Z_][a-zA-Z_0-9]{0,159}',anchor['function']),
                'Invalid representation function anchor')
        oid=expected[anchor['path']]
        size=int(git(repo,'cat-file','-s',oid).decode())
        source=git(repo,'cat-file','blob',oid) if size<=1024*1024 else b''
        forms.append(canonical_json_representation(source,anchor['function']))
    require(anchors[0]!=anchors[1],'Representation comparison needs two distinct anchors')
    comparison=canonical_json_byte_contract(forms,domain,relationship)
    return dict(**comparison,domain=domain,relationship=relationship,escapeNonAscii=forms,
                premiseEvidence=proof,runtimeBindingEstablished=False,wholeClauseClosed=False)


def compare_delegation(repo, root, proofs, premise_path, cells, commit, tree):
    from relationships import python_delegation_sites, python_direct_call_absence

    matches=[proof for proof in proofs if proof['path']==premise_path]
    require(len(matches)==1,'Delegation must name one pinned evidence file')
    proof=matches[0]
    raw=read_bounded(root/proof['path'])
    require(sha(raw)==proof['sha256'],'Delegation premise evidence changed')
    claim=json.loads(raw,object_pairs_hook=unique_fields)
    revisions={row['path']:row['revision'] for row in cells}
    fields={'schema','commit','tree','revisions','owner','consumer','symbol','caller'}
    require(isinstance(claim,dict) and fields<=claim.keys()<=fields|{'compareDecoderPolicy','observeRowProjection'}
            and all(type(claim.get(k,False)) is bool for k in ('compareDecoderPolicy','observeRowProjection'))
            and claim['schema']=='eveos.dex.delegation-premise.v1'
            and (claim['commit'],claim['tree'],claim['revisions'])==(commit,tree,revisions),
            'Delegation must bind the exact snapshot and cells')
    owner,consumer,symbol,caller=(claim[key] for key in ('owner','consumer','symbol','caller'))
    require(all(isinstance(x,str) for x in (owner,consumer,symbol,caller)) and owner!=consumer
            and {owner,consumer}<=revisions.keys()
            and PurePosixPath(owner).parent==PurePosixPath(consumer).parent
            and owner.endswith('.py') and consumer.endswith('.py')
            and re.fullmatch(r'[A-Za-z_]\w{0,159}',symbol,re.ASCII)
            and re.fullmatch(r'[A-Za-z_]\w{0,159}(?:\.[A-Za-z_]\w{0,159})?',caller,re.ASCII),
            'Invalid bounded Python delegation anchors')
    def source(path):
        oid=revisions[path]
        return (git(repo,'cat-file','blob',oid)
                if int(git(repo,'cat-file','-s',oid))<=262144 else b'')
    target,consuming=source(owner),source(consumer)
    calls=python_delegation_sites(target,consuming,PurePosixPath(owner).stem)
    lines=[line for name,target_symbol,line in calls if (name,target_symbol)==(caller,symbol)]
    supplemental={}
    if not lines and (absence:=python_direct_call_absence(target,consuming,symbol,caller)):
        supplemental['directCallAbsence']=absence
    if claim.get('compareDecoderPolicy'):
        from advisory_source import written_json_decoder_comparison
        supplemental['decoderComparison']=written_json_decoder_comparison(consuming,caller,target,symbol)
    if claim.get('observeRowProjection'):
        from advisory_source import written_row_projection
        supplemental['writtenResultProjection']=written_row_projection(target,consuming,PurePosixPath(owner).stem,symbol,caller)
    return dict(result='WRITTEN_DELEGATION' if lines else 'UNKNOWN',
                owner=owner,consumer=consumer,symbol=symbol,caller=caller,
                lines=lines,premiseEvidence=proof,
                effectiveBindingEstablished=False,wholeClauseClosed=False,**supplemental)


def build(repo, view, plan, evidence_root, parser=None):
    root=evidence_root.absolute()
    require(root.is_dir() and root.resolve()==root,'Use an exact external evidence directory')
    raw=read_bounded(plan.absolute())
    source=json.loads(raw,object_pairs_hook=unique_fields)
    require(source['schema']==SCHEMA and (source['commit'],source['tree'])==(view.commit,view.tree)
            and source['scorecardSha256']==view.scorecard_sha256,'Review plan belongs to a stale advisory snapshot')
    items=source['items']
    require(isinstance(items,list) and 0<len(items)<=48,'Use one to 48 advisory investigations per batch')
    groups={group['id']:group for group in view.candidates['groups']}
    seen=set()
    output=[]
    for item in items:
        label, clause = item['key'],item['clause']
        require(re.fullmatch(r'[a-z0-9][a-z0-9-]{1,63}',label) and label not in seen and clause in CLAUSES,
                'Invalid or repeated advisory finding key or clause')
        seen.add(label)
        cells=[verified_cell(view,binding) for binding in item['cells']]
        require(0<len(cells)<=96 and len({row['id'] for row in cells})==len(cells),'Invalid advisory cell scope')
        group=item.get('candidateGroup')
        if group is not None:
            require(group in groups and set(groups[group]['members'])=={cell['id'] for cell in cells},
                    'Adjudication must cover the exact candidate group')
        require(item['disposition'] in DISPOSITIONS and item['confidence'] in CONFIDENCE
                and item['criticality'] in CRITICALITY,'Invalid advisory finding disposition')
        fields=('population','responsibilities','contracts','sideEffects','platformLimits','uncertainty','nextAction')
        require(all(isinstance(item[field],str) and 8<=len(item[field].strip())<=2000 for field in fields),
                'Advisory finding needs bounded responsibilities, contracts and uncertainty')
        proofs=[evidence(root,value) for value in item['proofs']]
        tests=[verified_cell(view,value) for value in item['tests']]
        require(proofs and len(proofs)<=16 and len(tests)<=24,'Invalid advisory finding evidence bounds')
        require(item['confidence']!='observed-fixture' or tests,'Fixture claims require exact tracked test sources')
        repair=item.get('remediation')
        disposition=item['disposition']
        comparison=None
        prerequisite=None
        supersession=None
        representation=None
        delegation=None
        if 'consumerPrerequisite' in item:
            relation=item['consumerPrerequisite']
            require(isinstance(relation,dict) and set(relation)=={'producer','consumer'}
                    and all(isinstance(path,str) for path in relation.values())
                    and len(cells)==2 and set(relation.values())=={cell['path'] for cell in cells}
                    and clause=='contract-divergence' and disposition=='compatible-interface'
                    and 'indexSignalContract' not in item,
                    'Consumer prerequisite must bind two exact compatible interface roles')
            prerequisite=dict(relation,kind='necessary-prerequisite',dependentExecution='NOT_INFERRED',
                              durableAcknowledgement='NOT_INFERRED')
        if 'indexSignalContract' in item:
            require(clause=='contract-divergence' and group is not None
                    and groups[group]['kind']=='boolean-signal-contract' and not repair,
                    'Index-signal comparison needs the exact candidate group')
            premise,proof=index_contract_premise(root,proofs,item['indexSignalContract'],group,cells)
            comparison=dict(compare_index_signal(groups[group],premise),premiseEvidence=proof)
            require(disposition=={'COMPATIBLE':'compatible-interface','DIVERGENT':'contract-divergence',
                                  'UNKNOWN':'unresolved'}[comparison['result']],
                    'Advisory disposition contradicts the bounded index-signal comparison')
        if 'supersessionContract' in item:
            require(clause=='outdated-code' and not repair and comparison is None and prerequisite is None,
                    'Supersession comparison needs an Outdated Code investigation')
            supersession=compare_supersession(repo,root,proofs,item['supersessionContract'],cells,view.commit,view.tree,parser)
            require(disposition=='unresolved',
                    'Bounded supersession evidence does not issue a finding or retirement decision')
        if 'representationContract' in item:
            require(clause=='contract-divergence' and disposition=='unresolved'
                    and not repair and comparison is None and prerequisite is None,
                    'Representation comparison needs a bounded Contract Divergence investigation')
            representation=compare_representation(repo,root,proofs,item['representationContract'],
                                                  cells,view.commit,view.tree)
        if 'delegatedDecision' in item:
            require(clause=='fragmentation' and disposition=='unresolved' and not repair,
                    'A written delegation is a bounded Fragmentation investigation, not clause closure')
            delegation=compare_delegation(repo,root,proofs,item['delegatedDecision'],cells,view.commit,view.tree)
        if disposition=='compatible-interface':
            require(clause=='contract-divergence' and len(cells)>=2
                    and item['confidence']!='unknown' and not repair
                    and (group is None or groups[group]['kind'] in ('shared-api-literal','boolean-signal-contract')),
                    'Bounded compatibility requires an exact interface comparison, not whole-clause closure')
        state=('REMEDIATION_REQUIRED' if disposition in SUPPORTED_FINDINGS else
               'INVESTIGATED_UNRESOLVED' if disposition=='unresolved' else 'SUPPORTED_FINDING')
        if repair:
            require(re.fullmatch(r'[0-9a-f]{40}',repair['beforeCommit']) and repair['beforeCommit']!=view.commit
                    and repair['before'] and repair['after'] and tests,
                    'Include before and after evidence and a tracked regression check')
            git(repo,'merge-base','--is-ancestor',repair['beforeCommit'],view.commit)
            revisions={row['path']:row['revision'] for row in cells}
            require(repair['path'] in revisions,'Remediation path is outside the reviewed scope')
            previous=git(repo,'rev-parse','--verify',repair['beforeCommit']+':'+repair['path']).decode().strip()
            require(previous==repair['beforeRevision'] and previous!=revisions[repair['path']],
                    'Remediation must bind the prior and changed source revisions')
            repair=dict(repair,before=evidence(root,repair['before']),after=evidence(root,repair['after']))
            state='REMEDIATION_RECORDED'
            if 'qualification' in repair:
                repair['qualification']=qualified_remediation(repo,view,root,repair,tests)
                state='REMEDIATION_QUALIFIED'
        stable=sha(canonical([clause,label,sorted(row['id'] for row in cells)]))
        ids={row['id'] for row in cells}
        consumers={edge['source'] for cid in ids for edge in view.incoming[cid]}-ids
        contexts={context for cid in ids for context in view.memberships[cid]}
        output.append(dict(id=stable,key=label,clause=clause,cells=cells,candidateGroup=group,proofs=proofs,
            tests=tests,disposition=item['disposition'],confidence=item['confidence'],criticality=item['criticality'],
            state=state,remediation=repair,consumerCandidates=[view.locate(cid) for cid in sorted(consumers)],
            **(dict(indexSignalComparison=comparison) if comparison is not None else {}),
            **(dict(consumerPrerequisite=prerequisite) if prerequisite is not None else {}),
            **(dict(supersessionComparison=supersession) if supersession is not None else {}),
            **(dict(representationComparison=representation) if representation is not None else {}),
            **(dict(delegationComparison=delegation) if delegation is not None else {}),
            functionalContexts=sorted(contexts),**{field:item[field] for field in fields}))
    return view.result(schema='eveos.dex.advisory-review.v1',planSha256=sha(raw),findings=output,
                       authority='PRODUCER_ADVISORY',admission='HELD')
