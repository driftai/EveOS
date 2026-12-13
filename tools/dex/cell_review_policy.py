"""DEX review policy for independently pinned scopes and exact observations."""
from collections import Counter, defaultdict
import json
from pathlib import Path

from cell_review import (ARTIFACT_NAME, CLAUSES, CRITICALITY, HEX, canonical,
                         percent, read_bounded, require, sha, unique_fields, validate)

AUTHORITY = 'eveos.dex.review-authority.v1'
SCHEMA = 'eveos.dex.independent-cell-review.v2'
SCOPE = 'eveos.dex.review-scope.v1'
WITNESS = 'eveos.dex.review-observations.v1'
BURDEN = frozenset({'dup-code','outdated-code','fragmentation','contract-divergence'})
DOC_FORMATS = {'.md','.rst','.adoc','.txt'}
ROUTE_DATA_EXCLUSION = 'registered-storage-route-data-excludes-executable-statements'
ROUTE_DATA_PATH = 'tools/fixtures/storage/store-scripts.json'
# The reviewed declaration and its two consuming entry points are data-only
# premises, not an extension rule or a whole-clause approval.
ROUTE_DATA_PINS = {
    ROUTE_DATA_PATH:'78a4a724481b59cc8144eed8ca0a9c5f77968f5b',
    'tools/fixtures/storage/eveos_storage_fixture_inputs.py':'a2a86f2f5f169b51c3f07fa73ed8b9454a79ec6d',
    'tools/fixtures/storage/server.py':'d09011f7c01fe6a6a998527d8714cc97702594cc',
    'tools/fixtures/storage/drive.py':'562642911a3ca7c15899bbf72fa7553395371385',
}


_ROUTE_DATA_235_PINS = {
    ROUTE_DATA_PATH:'162f8288a3e0d2622db83848e49f24167f6df675',
    'tools/fixtures/storage/eveos_storage_fixture_inputs.py':'c89f6c5b4da2afad7f7ce1d7169905586f909193',
    'tools/fixtures/storage/server.py':'075b644c26ab46299adb51fd022d14f0a09a7685',
    'tools/fixtures/storage/drive.py':'b3b07e559cdf4629ef7aaf9ac5047a030b62f905',
    'tools/fixtures/run.py':'bee25ac074670f6bff93414828fca71a87616d51',
    'tools/fixtures/catalog.json':'f2fb036835bb4ea3a635b5e23272ce0d52ee5040',
    'tools/qualification/eveos_affected_selection.py':'dc03921cf8cd1b23de4a932b70f28da50c08c369',
}


# Each route-data revision is correlated: never accept a mix of its premises.
_ROUTE_DATA_PIN_SETS = (
    ROUTE_DATA_PINS,
    {**ROUTE_DATA_PINS,
     ROUTE_DATA_PATH:'d7bee60b9800eec7c7077a5252f1869055cb1f8c',
     'tools/fixtures/storage/eveos_storage_fixture_inputs.py':'35a9c5ec23439da2c46e338203dec7b20291fa56'},
    _ROUTE_DATA_235_PINS,
    {**_ROUTE_DATA_235_PINS,
     'tools/qualification/eveos_affected_selection.py':'193231ed767134e78b18b76b460c4731e7a5e7db'},
    {**_ROUTE_DATA_235_PINS,
     'tools/fixtures/storage/drive.py':'31f6fbd8ef35d18db0006e5d9ea99feb9cc6d639',
     'tools/qualification/eveos_affected_selection.py':'095b39c8fbf2cdb46d348e5383c6e556d7ed8bfe'},
    {**_ROUTE_DATA_235_PINS,
     'tools/fixtures/storage/eveos_storage_fixture_inputs.py':'b4b7d6796d6a48e64d9ce8493c62f76a53adbfae',
     'tools/fixtures/storage/drive.py':'31f6fbd8ef35d18db0006e5d9ea99feb9cc6d639',
     'tools/fixtures/run.py':'5f3aa64e057cbade0895548006e5dad10d599295',
     'tools/qualification/eveos_affected_selection.py':'bdedae9cb8adda37b3d2d9909734e2572f294804',
     'tools/fixtures/fixture_catalog_reader.py':'6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8'},
)


def registered_route_premises(dependencies):
    return next((tuple(pins) for pins in _ROUTE_DATA_PIN_SETS if all(
        dependencies.get(src)==dict(mode='100644',oid=oid) for src,oid in pins.items())), ())


def documented_exclusion_population(repo, commit, path, exact):
    # A suffix is a structural eligibility check, not a justification for a
    # current executable-population exclusion in a native cohort.
    from invalidation import markdown_applicability
    from cohort_populations import DOC_POLICY, FRAGMENT_POLICY, require_evaluator

    analyzers=('tools/dex/invalidation.py',DOC_POLICY,FRAGMENT_POLICY)
    for name in analyzers:
        require_evaluator(repo,exact,name)
    proof=markdown_applicability(repo,commit,commit,path,exact,exact)
    require(proof['state']=='UNCHANGED_EXCLUSION_PREMISES' and not proof['trackedLiteralConsumersAfter'],
            'Markdown exclusion premises are not established; review the artifact and its consumers')
    return dict(unit='documented-exclusion',units=[],observations={},dependencies=analyzers,
                semantics='No executable material or tracked literal consumer in the bounded Markdown scope. '+proof['limits'])


def excludes_executable_scope(path, mode, reason, dependencies):
    if mode not in ('100644','100755'):
        return False
    if reason=='documentation-excluded-from-executable-scope':
        return Path(path).suffix.lower() in DOC_FORMATS
    return (mode=='100644' and reason==ROUTE_DATA_EXCLUSION and path==ROUTE_DATA_PATH
            and bool(registered_route_premises(dependencies)))
HARD_FINDINGS = {'authority-violation','data-loss','privacy-violation','broken-required-contract'}
MAX_UNITS = 100000
REASSESSMENT_PINS = ('reviewSha256','scopeFingerprint','claimSha256')


def objects(value, label):
    require(isinstance(value, list) and all(isinstance(row, dict) for row in value),
            'Invalid '+label+' inventory')
    return value


def read_json(path, digest):
    require(isinstance(digest,str) and HEX.fullmatch(digest), 'Exact independent digest required')
    raw = read_bounded(path)
    require(sha(raw) == digest, 'Pinned artifact hash mismatch: '+path.name)
    obj = json.loads(raw, object_pairs_hook=unique_fields)
    require(isinstance(obj,dict), 'Evidence must be a JSON object')
    return obj


def load_review(directory, review_digest, authority_file, authority_digest):
    authority = read_json(authority_file.absolute(), authority_digest)
    review = read_json(directory/'review.json', review_digest)
    require(authority.get('schema')==AUTHORITY and review.get('schema')==SCHEMA, 'Unsupported authority or review schema')
    actors = [authority.get(key) for key in ('producer','reviewer')]
    require(all(isinstance(actor,str) and ARTIFACT_NAME.fullmatch(actor) for actor in actors)
            and actors[0].casefold()!=actors[1].casefold(), 'Self-reviewed evidence cannot establish independence')
    require(authority.get('reviewSha256')==review_digest and
            all(authority[key]==review[key] for key in ('commit','tree','ledgerSha256','producer','reviewer')),
            'Authority does not bind this review')
    require(authority.get('scopeSha256')==review.get('scopeSha256'), 'Authority does not bind this scope')
    scope = read_json(directory/'scope.json', authority['scopeSha256'])
    require(scope.get('schema')==SCOPE and all(scope[k]==review[k] for k in ('commit','tree','ledgerSha256')),
            'Scope belongs to a different snapshot')
    inventory = review.get('witnesses')
    require(isinstance(inventory,dict) and 0<len(inventory)<=64, 'Invalid witness inventory')
    witnesses = {}
    for name, digest in inventory.items():
        require(ARTIFACT_NAME.fullmatch(name) and name not in ('review.json','scope.json'), 'Invalid observation path')
        document = read_json(directory/name, digest)
        require(document.get('schema')==WITNESS and document.get('scopeSha256')==authority['scopeSha256'],
                'Observation artifact belongs to another scope')
        for row in objects(document['observations'], 'observation'):
            key = (name,row['id'],row['kind'])
            require(key not in witnesses, 'Duplicate observation claim')
            witnesses[key] = row
    return scope,review,witnesses


def documentation_corpus_pin(exact):
    return sha(canonical({p:obj for p,obj in exact.items()
                          if obj['mode'] in ('100644','100755') and p.lower().endswith('.md')}))


def documentation_corpus_status(basis, exact):
    require(isinstance(basis,dict) and set(basis)=={'receiptSha256','objectsSha256'}
            and all(isinstance(x,str) and HEX.fullmatch(x) for x in basis.values()),
            'Invalid documentation discovery corpus binding')
    current=documentation_corpus_pin(exact)
    return dict(state='MATCH' if current==basis['objectsSha256'] else 'RECHECK_REQUIRED',
                expected=basis['objectsSha256'],current=current,receiptSha256=basis['receiptSha256'],
                wholeAssessmentCarried=False)


def index_scopes(scope, records, exact, measured_scopes):
    from ledger import valid_path
    by_cell = {}
    for row in objects(scope['scopes'], 'scope'):
        cid,kind = row['id'],row['kind']
        key = (cid,kind)
        require(cid in records and kind in CLAUSES and key not in by_cell, 'Duplicate or unsupported scope')
        cell = records[cid]
        deps = row['dependencies']
        require(isinstance(deps,dict) and row['analyzer'] in deps and deps.get(cell['path'])==exact[cell['path']]
                and all(exact.get(path)==object_id and path in exact for path,object_id in deps.items()),
                'Scope includes stale or incomplete dependency evidence')
        if 'documentationCorpus' in row:
            require(kind=='documentation-vitality' and documentation_corpus_status(row['documentationCorpus'],exact)['state']=='MATCH',
                    'Documentation discovery corpus differs from the exact source')
        absent = row.get('absentPaths', [])
        require(isinstance(absent,list) and len(absent)<=MAX_UNITS
                and all(valid_path(path) and path not in exact for path in absent)
                and len(set(absent))==len(absent), 'Invalid scoped absent paths')
        units = row['units']
        require(isinstance(units,list) and len(units)<=MAX_UNITS
                and all(isinstance(unit,str) and ARTIFACT_NAME.fullmatch(unit) for unit in units)
                and len(set(units))==len(units), 'Invalid scoped units')
        mode = row['applicability']
        if mode=='not-applicable':
            require(not units and kind=='dead-code'
                    and excludes_executable_scope(cell['path'],cell['mode'],row.get('reason'),deps),
                    'Unsupported not-applicable claim')
        else:
            require(mode=='eligible' and len(units)>0 and ARTIFACT_NAME.fullmatch(row['unit']),
                    'Eligible population needs explicit units')
        basis = row.get('basis')
        if basis is not None:
            measured = measured_scopes.get(cid)
            require(isinstance(basis,dict) and measured is not None and kind=='dead-code' and mode=='eligible',
                    'Source-derived scope unavailable or unsupported')
            measurement = measured['measurement']
            require(basis == dict(kind='direct-suite-statement-sites', analyzerSha256=measured['analyzerSha256'],
                                  measurementSha256=sha(canonical(measurement)))
                    and measurement['state']=='MEASURED' and row['unit']=='direct-suite-statement-sites',
                    'Source-derived scope fingerprint mismatch')
            require(units==[f"statement-{value['ordinal']}" for value in measurement['units']],
                    'Source-derived scope omits, adds or reorders statement units')
        by_cell[key]=row
    return by_cell


def verified_presence_events(paths, history):
    if history is None:
        return []
    bound,events=history['bindings'],history['events']
    return [dict(event,dependency=path) for path in sorted(paths) for event in events.get(bound.get(path),())
            if event['kind'] in ('retire','restore','move')
            and (event.get('path')==path or (event['kind']=='move' and event.get('priorPath')==path))]

def file_use_applicability(scope, changed, history=None):
    """Compare a point-in-time file witness without revising its finding."""
    if (scope.get('kind'),scope.get('populationMethod'),scope.get('units'))!=(
            'dead-file','registered-file-execution-witness',['registered-file-use']) or not scope.get('runtimeEvidenceSha256'):
        return None
    presence=verified_presence_events(scope['dependencies'],history)
    state=('STALE_DEPENDENCY_BINDING' if changed else 'CURRENT_APPLICABILITY_REVIEW_REQUIRED' if presence else
           'NO_BOUND_INTERRUPTION_OBSERVED' if history is not None else 'HISTORY_NOT_SUPPLIED')
    return dict(unit='registered-file-use',state=state,contract='POINT_IN_TIME_EXECUTION',
                originalScopeFingerprint=sha(canonical(scope)),runtimeEvidenceSha256=scope['runtimeEvidenceSha256'],
                changedDependencies=list(changed),verifiedPresenceEvents=presence,wholeAssessmentCarried=False,
                targetLedgerSha256=history['targetLedgerSha256'] if history is not None else None)


def reassessment_pins(value):
    pins=tuple(value.get(field) for field in REASSESSMENT_PINS)
    return pins if all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in pins) else None


def stable_adverse_replacement(prior, scope):
    """A complete verified successor population may supersede an unchanged adverse watch."""
    new=scope.get('reviewedInputs') or {}
    population=prior.get('reviewPopulation')
    subjects=scope.get('subjectReview',{}).get('subjects',{})
    if (not population or population!=new.get('reviewPopulation') or not reassessment_pins(new)
            or new.get('reviewCommit')==prior.get('reviewCommit')
            or subjects.keys()!=set(population['units']) or not set(subjects.values())<={'PASS','FAIL'}
            or not (prior['dependencies'].keys()|set(prior['absentPaths']))<=(new['dependencies'].keys()|set(new['absentPaths']))):
        return None
    return {key:new[key] for key in (*REASSESSMENT_PINS,'reviewCommit','witnessSha256')}


def project_reassessments(report, candidates, current):
    """Expose distinct obligations on existing rows without inferring cross-cell credit."""
    grouped=defaultdict(list)
    for row in report['observations']:
        if row['state'] not in ('HISTORICAL_REASSESSMENT_REQUIRED','HISTORICAL_REASSESSMENT_RESOLVED'):
            continue
        prior=row['prior']
        item=dict(clause=row['clause'],state=row['state'],reviewCommit=prior.get('reviewCommit'),
                  **{key:prior.get(key) for key in REASSESSMENT_PINS})
        if 'obligationSha256' in row:
            item['obligationSha256']=row['obligationSha256']
        if 'resolvedBy' in row:
            item['resolvedBy']=row['resolvedBy']
        else:
            clause=current[row['cell']].get('clauses',{}).get(row['clause'],{})
            scope=clause.get('independentScope',{})
            inputs=scope.get('reviewedInputs',{})
            if not inputs:
                item['currentEvidence']='NO_CURRENT_REVIEW'
            elif not prior.get('reviewPopulation') or not inputs.get('reviewPopulation'):
                item['currentEvidence']='POPULATION_UNAVAILABLE'
            elif (prior['reviewPopulation']!=inputs['reviewPopulation'] or
                  prior.get('subjectPopulationEvidenceSha256')!=inputs.get('subjectPopulationEvidenceSha256')):
                item['currentEvidence']='DIFFERENT_POPULATION'
            elif scope.get('coverage')=='INCOMPLETE':
                item['currentEvidence']='INCOMPLETE_SCOPE'
            else:
                item['currentEvidence']='NO_COVERING_LINK'
        grouped[row['cell']].append(item)
    for candidate in candidates:
        if items:=grouped.get(candidate['id']):
            candidate['independentReassessments']=sorted(items,key=lambda x:(x['clause'],*(reassessment_pins(x) or ())))


def validate_reassessment_links(observation, units):
    """An exact claim may explicitly address earlier review obligations, not authorize changes."""
    links=objects(observation.get('reassesses',[]), 'historical reassessment link')
    keys=[reassessment_pins(link) for link in links]
    require(len(links)<=32 and all(keys) and len(set(keys))==len(keys)
            and all(set(link)==set(REASSESSMENT_PINS)|{'obligationSha256','rationale'}
                    and isinstance(link['obligationSha256'],str) and HEX.fullmatch(link['obligationSha256'])
                    and isinstance(link['rationale'],str) and 24<=len(link['rationale'].strip())<=1200 for link in links),
            'Invalid historical reassessment link')
    if links:
        results=observation['results']
        require(results.keys()==units and 'UNKNOWN' not in results.values(),
                'Historical reassessment link needs complete current scoped observations')


def score_scope(scope, observation):
    units = set(scope['units'])
    if observation is None:
        return dict(coverage='UNREVIEWED',range=[0,100],observed=0,eligible=len(units),
                    numerator=0,unknown=len(units),unit=scope.get('unit'))
    require(observation['scopeFingerprint']==sha(canonical(scope)), 'Claim does not match witnessed scope')
    results = observation['results']
    require(isinstance(results,dict) and results.keys()<=units
            and all(value in ('PASS','FAIL','UNKNOWN') for value in results.values()), 'Invalid observed units')
    validate_reassessment_links(observation,units)
    findings = observation['disqualifying']
    require(isinstance(findings,dict) and set(findings.values())<=HARD_FINDINGS
            and all(results.get(unit)=='FAIL' for unit in findings), 'Unbound disqualifying finding')
    if scope['applicability']=='not-applicable':
        require(not results and not findings and observation.get('reason')==scope['reason'],
                'Not-applicable claim lacks matching evidence')
        return {'coverage':'NOT_APPLICABLE','eligible':0,'observed':0}
    observed = Counter(results.values())
    total = len(units)
    unknown = total-observed['PASS']-observed['FAIL']
    burden = scope['kind'] in BURDEN
    numerator = observed['FAIL' if burden else 'PASS']
    low,high = percent(numerator,total),percent(numerator+unknown,total)
    disposition = 'UNRESOLVED'
    if not unknown:
        if burden:
            disposition = 'PRIORITY_INVESTIGATION' if low>=55 else 'MEASURED'
        else:
            floors = ((100,'FULLY_FRESH'),(55,'MAINTAINABLE'),(50,'BOUNDARY'),(0,'AT_RISK'))
            disposition = 'NEAR_DEAD' if low<=20 else next(label for floor,label in floors if low>=floor)
    if findings:
        disposition = 'DISQUALIFYING_FINDING'
    return dict(coverage='INCOMPLETE' if unknown else 'COMPLETE',metric='burden' if burden else 'freshness',
                unit=scope['unit'],eligible=total,observed=total-unknown,unknown=unknown,numerator=numerator,
                range=[low,high],observedPercent=percent(numerator,total-unknown),
                coveragePercent=percent(total-unknown,total),
                disposition=disposition,disqualifying=findings)


def population(rows, entries):
    weights = {entry.path:max(entry.size or 0,1) for entry in entries}
    for kind in sorted(CLAUSES):
        candidates = [(weights[row['path']],row['clauses'][kind]) for row in rows]
        eligible = [(weight,value) for weight,value in candidates if value['coverage']!='NOT_APPLICABLE']
        totals = Counter(value['coverage'] for _,value in candidates)
        comparable = defaultdict(list)
        for _,value in eligible:
            if value.get('unit'):
                comparable[value['unit']].append(value)
        def bounds(size_weighted):
            denominator = sum(weight if size_weighted else 1 for weight,_ in eligible)
            return [round(sum((weight if size_weighted else 1)*value['range'][i] for weight,value in eligible)/denominator,4)
                    for i in (0,1)] if denominator else [None,None]
        units = []
        for unit, values in sorted(comparable.items()):
            count = sum(v['eligible'] for v in values)
            measured = sum(v['observed'] for v in values)
            low = sum(v['numerator'] for v in values)
            units.append(dict(unit=unit,scopedCells=len(values),eligible=count,observed=measured,
                              bounds=[percent(low,count),percent(low+count-measured,count)]))
        yield dict(kind=kind, metric='burden' if kind in BURDEN else 'freshness',
                   totalCells=len(rows), coverageCounts=dict(totals), eligibleOrUnknownCells=len(eligible),
                   eligibleCells=sum(value.get('eligible') not in (None,0) for _,value in eligible),
                   unreviewedOrUnscopedCells=totals['UNREVIEWED']+totals['UNSCOPED'],
                   notApplicableCells=totals['NOT_APPLICABLE'],
                   applicabilityUnknownCells=sum(value.get('eligible') in (None,0) for _,value in eligible),
                   equalCellBounds=bounds(False),sizeWeightedBounds=bounds(True),
                   units=units)


def reviewed_denominators(review, scope_keys, *, require_all=False):
    """Exact per-clause declaration, never signed admission or an outcome."""
    approval_rows = objects(review.get('denominatorApprovals',[]), 'denominator approval')
    require(all(isinstance(row.get('id'),str) and isinstance(row.get('kind'),str) for row in approval_rows),
            'Unsupported denominator approval identity')
    approvals = {(row.get('id'),row.get('kind')):row for row in approval_rows}
    require(len(approvals)==len(approval_rows) and approvals.keys()<=scope_keys.keys()
            and (not require_all or approvals.keys()==scope_keys.keys()),
            'Every cohort clause requires one independent denominator approval')
    for key,row in approvals.items():
        observed_scope = scope_keys[key]
        require(row.get('scopeFingerprint')==sha(canonical(observed_scope))
                and isinstance(row.get('closureRationale'),str) and len(row['closureRationale'].strip())>=24
                and row.get('disposition')=='WHOLE_CLAUSE_DENOMINATOR'
                and row.get('openObjections')==[], 'Whole-clause closure or objections require review')
        if observed_scope.get('semantics'):
            closure = row.get('closureEvidence')
            require(isinstance(closure,list) and closure and all(isinstance(path,str) for path in closure)
                    and len(set(closure))==len(closure) and set(closure)<=observed_scope['dependencies'].keys(),
                    'Whole-clause approval needs exact evidence beyond the measured population')
    return approvals


def review_disposition(clauses, criticality):
    holds = []
    if criticality=='unreviewed' or any(row['coverage'] not in ('COMPLETE','NOT_APPLICABLE') for row in clauses.values()):
        holds.append('EVIDENCE_INCOMPLETE')
    if any(row.get('disqualifying') for row in clauses.values()):
        holds.append('DISQUALIFYING_FINDING')
    if any(row.get('disposition') in ('BOUNDARY','AT_RISK','NEAR_DEAD') for row in clauses.values()):
        holds.append('FRESHNESS_REVIEW_REQUIRED')
    # Exact signatures bind claims, not exhaustiveness of the declared denominator.
    # Until a source-derived, independently governed clause inventory exists,
    # even a complete reviewed scope cannot authorize whole-cell admission.
    scope_disposition = 'HELD' if holds else 'REVIEWED_SCOPE_ELIGIBLE'
    holds.append('CLAUSE_DENOMINATOR_UNVERIFIED')
    return dict(holds=holds,scopeDisposition=scope_disposition,admission='HELD')


def assess(entries, ledger, scope, review, witnesses, *, measured_scopes=None):
    validate(ledger)
    require(all((doc['commit'],doc['tree'])==(ledger['commit'],ledger['tree']) for doc in (scope,review)),
            'Snapshot mismatch')
    records = {row['id']:row for row in ledger['records'] if row['state']=='active'}
    exact = {entry.path:dict(mode=entry.mode,oid=entry.oid) for entry in entries}
    require({row['path']:dict(mode=row['mode'],oid=row['oid']) for row in records.values()}==exact,
            'Ledger does not cover exact snapshot')
    measured_scopes = measured_scopes or {}
    scopes = index_scopes(scope,records,exact,measured_scopes)
    denominators = reviewed_denominators(review,scopes)
    claims = {row['id']:row for row in objects(review['cells'], 'cell review')}
    require(len(claims)==len(review['cells']) and claims.keys()<=records.keys(), 'Duplicate or foreign review identity')
    rows = []
    for cid,cell in sorted(records.items()):
        claim = claims.get(cid)
        refs, criticality = {}, 'unreviewed'
        if claim:
            criticality = claim['criticality']
            require(criticality in CRITICALITY, 'Invalid criticality')
            for ref in objects(claim['clauses'], 'clause'):
                kind = ref['kind']
                require((cid,kind) in scopes and kind not in refs, 'Unscoped or duplicate clause claim')
                observation = witnesses.get((ref['witness'],cid,kind))
                require(observation and sha(canonical(observation))==ref['claimSha256'], 'Claim-to-witness binding mismatch')
                if scopes[cid,kind].get('basis') is not None:
                    units = measured_scopes[cid]['measurement']['units']
                    require(all(observation['results'].get(f"statement-{unit['ordinal']}") != 'PASS'
                                for unit in units if unit['observation']=='DIRECTLY_UNREACHABLE'),
                            'Review contradicts direct-suite statement witness')
                refs[kind] = observation
        clauses = {kind:(score_scope(scopes[cid,kind],refs.get(kind)) if (cid,kind) in scopes else
                         {'coverage':'UNSCOPED','range':[0,100]}) for kind in sorted(CLAUSES)}
        for kind, result in clauses.items():
            if closure:=denominators.get((cid,kind)):
                require(kind in refs,'Denominator declaration lacks an independent scoped clause claim')
                result['reviewedDenominator']=dict(state='EXACT_REVIEW_DECLARATION',
                    scopeFingerprint=closure['scopeFingerprint'],closureRationale=closure['closureRationale'],
                    closureEvidence=closure.get('closureEvidence',[]),wholeQualificationCarried=False)
            if (cid,kind) in scopes and scopes[cid,kind].get('basis') is not None:
                result['basis'] = scopes[cid,kind]['basis']
        rows.append(dict(id=cid,path=cell['path'],revision=cell['oid'],mode=cell['mode'],criticality=criticality,
                         clauses=clauses,**review_disposition(clauses,criticality)))
    report = dict(schema=SCHEMA,commit=ledger['commit'],tree=ledger['tree'],activeCells=len(rows),
                  heldCells=sum(bool(row['holds']) for row in rows),aggregates=list(population(rows,entries)),
                  sourceDerivedScopes=sum(row.get('basis') is not None for row in scopes.values()),
                  aggregateScope='DECLARED_REVIEWED_UNITS_NOT_WHOLE_CLAUSES',
                  wholeClauseBounds={kind:[0,100] for kind in sorted(CLAUSES)},
                  identityIssuance='DRAFT_NOT_ISSUED',publicationQualification='HELD_FOR_INDEPENDENT_ADMISSION')
    return rows,report
