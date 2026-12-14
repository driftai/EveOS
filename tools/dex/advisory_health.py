"""Evidence bounds for separately defined unit populations."""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from cell_review import canonical, require, sha

# Candidate grouping is a shared hint, not a measured clause outcome.
CANDIDATE_GROUP_CLAUSES = {
    'exact-definition':'dup-code', 'binding-name-independent-definition':'dup-code',
    'multiple-state-writers':'fragmentation', 'competing-global-owners':'fragmentation',
    'shared-api-literal':'contract-divergence', 'boolean-signal-contract':'contract-divergence',
}
OUTCOMES = ('beneficial','adverse','unknown','dormant','complementary','excluded')
MEASURES = {
    'tracked-markdown-destinations':dict(clause='documentation-vitality',unit='literal tracked link destination',
        contract='Destination resolves to a tracked regular file.',healthThresholds=True),
    'tracked-markdown-fragments':dict(clause='documentation-vitality',unit='tracked fragment reference',
        contract='Renderer-aligned supported destination anchor evidence.',healthThresholds=False),
    'first-party-line-policy':dict(clause='structural-hygiene',unit='cell subject to native line policy',
        contract='Source passes the owning first-party physical line policy.',healthThresholds=True),
    'direct-suite-reachability':dict(clause='dead-code',unit='enumerated direct-suite statement site',
        contract='Exact entry observed or static direct-suite unreachable witness.',healthThresholds=False),
    'direct-fixture-results':dict(clause='test-vitality',unit='cell and registered passing fixture pair',
        contract='Exact direct input participates in the pinned fixture result.',healthThresholds=False),
    'registered-functional-use':dict(clause='dead-file',unit='scanned first-party source cell',
        contract='Registered command, pinned direct fixture input, validated native contract or exact statement entry supplies bounded use evidence.',
        healthThresholds=False),
    'native-qualification-contract':dict(clause='test-vitality',unit='exact cell and named native qualification contract',
        contract='Bound marker and inputs from fresh release/verify or a sealed affected gate log (not release qualification).',healthThresholds=False),
}

def attach_independent_subjects(rows, scope, review, witnesses, review_pin):
    """Show validated named subjects without claiming whole-clause or current applicability."""
    scopes={(row['id'],row['kind']):row for row in scope['scopes']}
    cells={row['id']:row['clauses'] for row in rows}
    for cell in review['cells']:
        cid=cell['id']
        for ref in cell['clauses']:
            kind, witness_name=ref['kind'],ref['witness']
            observation=witnesses[witness_name,cid,kind]
            results=observation['results']
            failed=sorted(unit for unit,result in results.items() if result=='FAIL')
            bound=scopes[cid,kind]
            pins=dict(reviewCommit=review['commit'],scopeSha256=review['scopeSha256'],
                scopeFingerprint=observation['scopeFingerprint'],reviewSha256=review_pin,
                witness=witness_name,witnessSha256=review['witnesses'][witness_name],claimSha256=ref['claimSha256'])
            dependency_inputs=dict(**pins,dependencies=bound['dependencies'],absentPaths=bound.get('absentPaths',[]))
            if bound.get('populationMethod')=='artifact-contract-subjects':
                dependency_inputs['subjectPopulationMeasured']=True
            if bound.get('unit')=='artifact-contract-subjects' and bound.get('populationEvidenceSha256'):
                dependency_inputs['subjectPopulationEvidenceSha256']=bound['populationEvidenceSha256']
            if 'applicability' in bound:
                dependency_inputs['reviewPopulation']=dict(unit=bound.get('unit'),units=sorted(bound['units']),
                                                            applicability=bound['applicability'])
            if links:=observation.get('reassesses'):
                dependency_inputs['reassesses']=links
            cells[cid][kind]['reviewedInputs']=dependency_inputs
            if bound.get('unit')=='artifact-contract-subjects':
                named=sorted(bound['units'])
                note=observation.get('interpretation')
                cells[cid][kind]['subjectReview']=dict(**pins,state='INDEPENDENT_BOUNDED_SUBJECTS',
                    subjects={unit:results.get(unit,'UNKNOWN') for unit in named[:64]},
                    omittedSubjects=max(0,len(named)-64),
                    reviewerNote=note[:1200] if isinstance(note,str) else None,wholeClauseCarried=False)
            if failed:
                cells[cid][kind]['adverseReview']=dict(**dependency_inputs,subjects=failed,state='INDEPENDENT_BOUNDED_ADVERSE',
                    correctionAuthority='NOT_GRANTED_BY_REVIEW')

def verified_independent_scope(repo, entries, ledger, ledger_hash, binding, parser):
    from cell_review_policy import assess, load_review
    from review_pack_measurement import measure_review_scopes
    directory, review_hash, authority, authority_hash = binding
    scope, review, witnesses = load_review(directory.resolve(),review_hash,authority,authority_hash)
    require(review['ledgerSha256']==ledger_hash, 'Independent review refers to a different scorecard ledger')
    measured = measure_review_scopes(repo,entries,ledger,scope,parser)
    rows, report = assess(entries,ledger,scope,review,witnesses,measured_scopes=measured)
    attach_independent_subjects(rows,scope,review,witnesses,review_hash)
    by_cell={row['id']:row for row in rows}
    scopes={(row['id'],row['kind']) for row in scope['scopes']}
    claimed={row['id'] for row in review['cells']}
    meta=dict(producer=review['producer'],reviewer=review['reviewer'],reviewSha256=review_hash,
              authoritySha256=authority_hash,scopeSha256=review['scopeSha256'],declaredScopeAggregates=report['aggregates'])
    return by_cell,scopes,claimed,meta

def independent_scopes(repo, entries, ledger, ledger_hash, binding, parser, *, additional=()):
    bindings=([binding] if binding is not None else [])+list(additional)
    require(len(bindings)<=8, 'Independent scorecard review bundle limit exceeded')
    if not bindings:
        return {}, None
    joined, seen, authorities = {},set(),[]
    for item in bindings:
        rows,scopes,claimed,meta=verified_independent_scope(repo,entries,ledger,ledger_hash,item,parser)
        if len(bindings)==1:
            return rows,meta
        require(not seen.intersection(scopes),'Overlapping independent review scopes are not merged')
        require(not any(old['reviewSha256']==meta['reviewSha256'] for old in authorities),
                'Duplicate independent review bundle')
        authorities.append(meta)
        for cid in claimed|{cid for cid,_ in scopes}:
            row=rows[cid]
            if cid not in joined:
                joined[cid]=row
            else:
                prior=joined[cid]['criticality']
                current=row['criticality']
                require(prior==current or 'unreviewed' in (prior,current),'Inconsistent independent criticality')
                if prior=='unreviewed':
                    joined[cid]['criticality']=current
        for cid,kind in scopes:
            joined[cid]['clauses'][kind]=rows[cid]['clauses'][kind]
        seen.update(scopes)
    from cell_review_policy import review_disposition
    for row in joined.values():
        row.update(review_disposition(row['clauses'],row['criticality']))
    return joined,dict(state='SEPARATELY_BOUND_REVIEWS',reviews=authorities,admissionAuthority='NOT_GRANTED')

def independent_adverse_work_queue(reviewed):
    cells=sorted(cid for cid,row in reviewed.items()
                 if any('adverseReview' in clause for clause in row['clauses'].values()))
    return {'independently-reviewed-adverse-work':cells} if cells else {}

def reviewed_scopes(rows):
    for cid,row in sorted(rows.items()):
        for kind,clause in sorted(row.get('clauses',{}).items()):
            scope=clause.get('independentScope',{})
            adverse=scope.get('adverseReview')
            evidence=adverse or scope.get('reviewedInputs')
            if evidence or scope.get('coverage') in ('COMPLETE','INCOMPLETE','NOT_APPLICABLE'):
                yield cid,row,kind,evidence,bool(adverse)

def independent_review_impact_reasons(observation):
    if observation['state']==INDEPENDENT_PENDING:
        if observation.get('verifiedTargetRestoration'):
            yield 'historical-independent-review-restored-target:'+observation['clause']
        for field,reason in (('changedDependencies','input'),('verifiedPresenceInputs','presence')):
            if observation.get(field):
                yield 'historical-independent-review-'+reason+':'+observation['clause']


def merge_review_reassessments(candidates, rechecks, *, exact_reasons=False):
    queue={row['id']:row for row in candidates}
    for cid,path,reason in rechecks:
        reasons=reason if exact_reasons else ('historical-independent-review-input:'+reason,)
        row=queue.setdefault(cid,dict(id=cid,path=path,state='reassessment-candidate',reasons=[]))
        queue[cid]=dict(row,reasons=sorted(set(row['reasons'])|set(reasons)))
    return [queue[cid] for cid in sorted(queue)]


INDEPENDENT_PENDING='HISTORICAL_REASSESSMENT_REQUIRED'
INDEPENDENT_DORMANT='HISTORICAL_REASSESSMENT_DORMANT'
INDEPENDENT_UNVERIFIED='HISTORICAL_REASSESSMENT_RESTORE_UNVERIFIED'
INDEPENDENT_ADVERSE_WATCH='HISTORICAL_ADVERSE_NOT_RENEWED'
INDEPENDENT_INPUTS_UNAVAILABLE='HISTORICAL_DEPENDENCY_EVIDENCE_UNAVAILABLE'
INDEPENDENT_TARGET_INACTIVE='HISTORICAL_TARGET_NOT_ACTIVE'


def historical_watch(row):
    return bool(row.get('prior')) and row.get('state') in (
        'HISTORICAL_REVIEW_NOT_RENEWED',INDEPENDENT_ADVERSE_WATCH,INDEPENDENT_INPUTS_UNAVAILABLE,INDEPENDENT_TARGET_INACTIVE)


def pending_independent_review_rows(summary, *, include_dormant=False, include_historical_watches=False):
    continuity=summary.get('historicalCohortContinuity',{}).get('independentReviewContinuity',{})
    states=(INDEPENDENT_PENDING,INDEPENDENT_DORMANT,INDEPENDENT_UNVERIFIED) if include_dormant else (INDEPENDENT_PENDING,)
    return (row for row in continuity.get('observations',()) if row.get('reviewCarried') is False
            and (row.get('state') in states or include_historical_watches and historical_watch(row)))


def staged_review_reassessments(rows, events, *, summary=None, on_match=None):
    from itertools import chain
    if not events:
        return [],[]
    paths={event['path'] for event in events}
    retired={event['id'] for event in events if event['kind']=='retirement-proposal'}
    rechecks,unavailable=[],[]
    existing=((cid,kind,evidence,None) for cid,_,kind,evidence,_ in reviewed_scopes(rows))
    historical=((r['cell'],r['clause'],r.get('prior'),r) for r in
                pending_independent_review_rows(summary or {},include_historical_watches=True))
    for cid,kind,evidence,prior in chain(existing,historical):
        if cid in retired or cid not in rows:
            continue
        if not evidence:
            unavailable.append(dict(id=cid,clause=kind,state='HISTORICAL_REVIEW_INPUTS_UNAVAILABLE'))
        elif touched:=paths.intersection(evidence['dependencies'].keys()|set(evidence['absentPaths'])):
            rechecks.append((cid,rows[cid]['path'],kind))
            if on_match:
                on_match(cid,kind,evidence,prior,sorted(touched))
    return sorted(set(rechecks)),unavailable


def review_source_objects(rows):
    return {row['path']:dict(mode=row.get('mode'),oid=row.get('revision')) for row in rows.values()}


def review_input_changes(exact, evidence, verified_presence_inputs):
    inputs=evidence['dependencies'] if evidence else {}
    absent=evidence['absentPaths'] if evidence else []
    unavailable=sorted(path for path in inputs if path in exact and None in exact[path].values())
    changed=sorted({path for path,obj in inputs.items() if path not in unavailable and exact.get(path)!=obj}
                   | {path for path in absent if path in exact})
    interrupted=sorted((set(inputs)|set(absent)).intersection(verified_presence_inputs))
    return changed,unavailable,interrupted


def independent_review_continuity(before, after, *, verified_presence_inputs=()):
    """Select only exact review dependency changes; retain evidence without renewing it."""
    exact=review_source_objects(after)
    observations,recheck = [],set()
    for cid,prior_row,kind,evidence,is_adverse in reviewed_scopes(before):
        changed,unavailable,interrupted=review_input_changes(exact,evidence,verified_presence_inputs)
        if cid not in after:
            subject=prior_row['path']
            changed=[p for p in changed if p!=subject]
            interrupted=[p for p in interrupted if p!=subject]
            state=INDEPENDENT_DORMANT if evidence and (changed or interrupted) else 'HISTORICAL_TARGET_NOT_ACTIVE'
        elif not evidence:
            state='HISTORICAL_REVIEW_INPUTS_UNAVAILABLE'
        elif changed or interrupted:
            state='HISTORICAL_REASSESSMENT_REQUIRED'
            recheck.add(cid)
        elif unavailable:
            state=INDEPENDENT_INPUTS_UNAVAILABLE
        else:
            state=INDEPENDENT_ADVERSE_WATCH if is_adverse else 'HISTORICAL_REVIEW_NOT_RENEWED'
        observations.append(dict(cell=cid,clause=kind,prior=evidence,state=state,changedDependencies=changed,
                                 unavailableDependencies=unavailable,verifiedPresenceInputs=interrupted,reviewCarried=False,isAdverse=is_adverse,
                                 subjectPath=prior_row['path'],
                                 correctionAuthority='NOT_GRANTED_BY_REVIEW'))
    return dict(observations=observations,reassessmentCandidates=sorted(recheck),reviewCarried=False)


def reassessment_obligation(row, identity, exact):
    fields=('changedDependencies','verifiedPresenceInputs','unavailableDependencies')
    reasons={key:sorted(set(row.get(key,()))) for key in fields}
    affected={path:exact.get(path) for paths in reasons.values() for path in paths}
    return sha(canonical(dict(identity=identity,reasons=reasons,affectedObjects=affected)))


def reassessment_covers_obligation(row, evidence, link):
    prior=row['prior']
    impacted=set(row['changedDependencies'])|set(row['verifiedPresenceInputs'])
    subject_pin=prior.get('subjectPopulationEvidenceSha256')
    if not subject_pin and any(item.get('subjectPopulationMeasured') is True for item in (prior,evidence)):
        return False
    return (subject_pin==evidence.get('subjectPopulationEvidenceSha256')
            and link['obligationSha256']==row['obligationSha256'] and not row['unavailableDependencies']
            and prior.get('reviewPopulation') is not None and prior['reviewPopulation']==evidence.get('reviewPopulation')
            and impacted<=(evidence['dependencies'].keys()|set(evidence['absentPaths'])))


def retain_pending_independent_reviews(report, predecessor, current, *, commit, scorecard, verified_presence_inputs=(),
                                       verified_restorations=()):
    """Retain unresolved history; only an exact restored identity can reenter the active queue."""
    from cell_review_policy import REASSESSMENT_PINS, reassessment_pins, stable_adverse_replacement
    pending=INDEPENDENT_PENDING
    active=current.keys()
    restored=set()
    def scope_key(row):
        if pins:=reassessment_pins(row.get('prior') or {}):
            return row['cell'],row['clause'],*pins
        return None

    unique={}
    exact=None
    for row in pending_independent_review_rows(predecessor,include_dormant=True,include_historical_watches=True):
        cid=row['cell']
        # A pre-provenance report binds its observation, not any unavailable earlier packet.
        if not (key:=scope_key(row)):
            continue
        retained=dict(row,origin=row.get('origin',dict(commit=commit,scorecardSha256=scorecard,
                                                       binding='FIRST_AVAILABLE_PENDING_SCORECARD')))
        unique[key]=retained
        if exact is None:
            exact=review_source_objects(current)
        changed,unavailable,interrupted=review_input_changes(exact,row['prior'],verified_presence_inputs)
        if cid not in active:
            subject=row.get('subjectPath')
            changed=[p for p in changed if p!=subject]
            interrupted=[p for p in interrupted if p!=subject]
        retained.update(changedDependencies=sorted(set(row['changedDependencies'])|set(changed)),
                        unavailableDependencies=unavailable,
                        verifiedPresenceInputs=sorted(set(row.get('verifiedPresenceInputs',()))|set(interrupted)))
        if cid not in active:
            retained['state']=(INDEPENDENT_TARGET_INACTIVE if historical_watch(row)
                               and not retained['changedDependencies'] and not retained['verifiedPresenceInputs']
                               else INDEPENDENT_DORMANT)
            continue
        if historical_watch(row) and row['state']!=INDEPENDENT_TARGET_INACTIVE:
            retained['state']=(pending if changed or interrupted else INDEPENDENT_INPUTS_UNAVAILABLE if unavailable
                               else INDEPENDENT_ADVERSE_WATCH if row['isAdverse'] else 'HISTORICAL_REVIEW_NOT_RENEWED')
            continue
        if row['state']!=pending:
            if cid not in verified_restorations:
                retained.update(state=INDEPENDENT_UNVERIFIED)
                continue
            restored.add(cid)
            retained.update(state=pending,verifiedTargetRestoration=True)
    for row in report['observations']:
        if (row['state'] in (pending,INDEPENDENT_DORMANT) or historical_watch(row)) and (key:=scope_key(row)):
            previous_row=unique.pop(key,None)
            if previous_row:
                if historical_watch(row) and not historical_watch(previous_row):
                    row['state']=previous_row['state']
                    if previous_row.get('verifiedTargetRestoration'):
                        row['verifiedTargetRestoration']=True
                for field in ('changedDependencies','verifiedPresenceInputs'):
                    row[field]=sorted(set(previous_row.get(field,()))|set(row[field]))
            row['origin']=(previous_row or {}).get('origin',dict(commit=commit,scorecardSha256=scorecard,
                                                               binding='REVIEW_SOURCE_SCORECARD'))
    report['observations'].extend(row for _,row in sorted(unique.items()))
    for row in report['observations']:
        if row['state']!=INDEPENDENT_ADVERSE_WATCH or not row.get('isAdverse'):
            continue
        scope=current.get(row['cell'],{}).get('clauses',{}).get(row['clause'],{}).get('independentScope',{})
        prior=row['prior']
        pin=prior.get('subjectPopulationEvidenceSha256')
        if prior.get('reviewPopulation',{}).get('unit')=='artifact-contract-subjects' and (
                not pin or pin!=(scope.get('reviewedInputs') or {}).get('subjectPopulationEvidenceSha256')):
            continue
        if replacement:=stable_adverse_replacement(prior,scope):
            row.update(state='HISTORICAL_ADVERSE_SUPERSEDED',supersededBy=replacement)
    if restored:
        report['verifiedRestoredTargets']=sorted(restored)
    unresolved={key:row for row in report['observations'] if row['state']==pending and (key:=scope_key(row))}
    if unresolved and exact is None:
        exact=review_source_objects(current)
    for key,row in unresolved.items():
        row['obligationSha256']=reassessment_obligation(row,key,exact)
    targets={key[0]:current[key[0]] for key in unresolved}
    for cid,_,kind,evidence,is_adverse in reviewed_scopes(targets):
        for link in (evidence or {}).get('reassesses',()):
            pins=reassessment_pins(link)
            if pins and (row:=unresolved.get((cid,kind,*pins))) and reassessment_covers_obligation(row,evidence,link):
                row.update(state='HISTORICAL_REASSESSMENT_RESOLVED',
                    resolvedBy=dict({field:evidence[field] for field in (*REASSESSMENT_PINS,'reviewCommit','witnessSha256')},
                        rationale=link['rationale'],currentAdverse=is_adverse,correctionAuthority='NOT_GRANTED_BY_REVIEW'))
    report['reassessmentCandidates']=sorted({row['cell'] for row in report['observations'] if row['state']==pending})
    return report


def adverse_continuity_view(report):
    observations=[{k:v for k,v in row.items() if k!='isAdverse' and (k!='verifiedPresenceInputs' or v)}
                  for row in report['observations'] if row['isAdverse']]
    return dict(observations=observations,
        reassessmentCandidates=sorted({row['cell'] for row in observations if row['state']=='HISTORICAL_REASSESSMENT_REQUIRED'}),
        reviewCarried=False)


def independent_adverse_continuity(before, after):
    return adverse_continuity_view(independent_review_continuity(before,after))


def band(value,total):
    if value==total:
        return 'fully-fresh'
    percentage=value*100
    if percentage>=total*55:
        return 'maintainable'
    if percentage>=total*50:
        return 'critical-maintenance-boundary'
    return 'near-dead-review' if percentage<=total*20 else 'at-risk'


def percent(value,total,rounding):
    return float((Decimal(value)*100/total).quantize(Decimal('0.01'),rounding=rounding))


def bounds(outcomes, *, thresholds):
    require(outcomes.keys()<=set(OUTCOMES) and all(type(value) is int and value>=0 for value in outcomes.values()),
            'Invalid advisory unit outcomes')
    counts={key:outcomes.get(key,0) for key in OUTCOMES}
    denominator=sum(counts.values())-counts['excluded']
    result=dict(eligible=denominator,**counts)
    if denominator==0:
        return dict(result,boundsPercent=None,evidenceCoveragePercent=None,thresholdBand=None)
    favorable=counts['beneficial']
    best=denominator-counts['adverse']
    low,high=band(favorable,denominator),band(best,denominator)
    return dict(result,boundsPercent=[percent(favorable,denominator,ROUND_FLOOR),
                                      percent(best,denominator,ROUND_CEILING)],
                evidenceCoveragePercent=percent(favorable+counts['adverse'],denominator,ROUND_FLOOR),
                thresholdBand=(low if low==high else 'crosses-thresholds') if thresholds else None)


def cell_outcomes(row, statements, execution, scanned, contracts):
    clauses=row['clauses']
    result={}
    doc=clauses['documentation-vitality'].get('reproducibleObservation')
    size=clauses['structural-hygiene'].get('reproducibleObservation')
    if doc:
        result['tracked-markdown-destinations']={'beneficial':doc['eligible']-doc['failed'],'adverse':doc['failed']}
        if fragments:=doc.get('fragments'):
            result['tracked-markdown-fragments']={dict(PASS='beneficial',FAIL='adverse',UNASSESSED='unknown')[status]:count
                                                   for status,count in fragments.items()}
    if size:
        result['first-party-line-policy']={dict(PASS='beneficial',FAIL='adverse',UNRESOLVED='unknown')[size['result']]:1}
    fixtures=clauses['test-vitality'].get('producerFixtureObservations',[])
    if fixtures:
        result['direct-fixture-results']={'beneficial':len(fixtures)}
    if contracts:
        result['native-qualification-contract']={'beneficial':len(contracts)}
    if scanned and row['category']=='source-candidate':
        witnessed=bool(clauses['dead-file'].get('registeredCommandRoles') or fixtures or execution or contracts)
        result['registered-functional-use']={'beneficial' if witnessed else 'unknown':1}
    if statements and statements['state']=='MEASURED':
        total,adverse=statements['eligible'],statements['directlyUnreachable']
        positive=len(execution)
        require(positive+adverse<=total,'Statement outcomes exceed the enumerated denominator')
        result['direct-suite-reachability']={'beneficial':positive,'adverse':adverse,'unknown':total-adverse-positive}
    return result


def summarize(populations):
    return {key:bounds(outcomes,thresholds=MEASURES[key]['healthThresholds'])
            for key,outcomes in sorted(populations.items())}


def scope_bounds(rows):
    populations=defaultdict(Counter)
    for row in rows:
        for key,outcomes in row['advisory']['populations'].items():
            populations[key].update(outcomes)
    return summarize(populations)


def aggregate(rows, scope_cells):
    repository=defaultdict(Counter)
    subsystems=defaultdict(lambda:defaultdict(Counter))
    by_id={row['id']:row for row in rows}
    cell_counts=Counter()
    for row in rows:
        for key,outcomes in row['advisory']['populations'].items():
            repository[key].update(outcomes)
            cell_counts[key]+=1
            subsystems[row['subsystem']][key].update(outcomes)

    return dict(methods=MEASURES,cellCoverage=cell_counts,repository=summarize(repository),
                subsystems={key:summarize(value) for key,value in sorted(subsystems.items())},
                contexts={key:scope_bounds(by_id[cell] for cell in members) for key,members in sorted(scope_cells.items())},
                wholeHealthScore=None,semanticRedundancyBurden=None,obsolescenceBurden=None)
