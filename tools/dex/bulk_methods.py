"""Project source-bound scorecard observations into bounded bulk clause evidence."""
from collections import defaultdict

from advisory_health import CANDIDATE_GROUP_CLAUSES, MEASURES, bounds
from cell_review import CLAUSES, HEX, canonical, require, sha
from documentation_observations import UNIT

NEXT_EVIDENCE = {
    'categorization':'Verify functional ownership, effective contexts and legitimate multi-context membership.',
    'contract-divergence':'Compare actual inputs, results, error behavior and authority at matching interfaces.',
    'dead-code':'Verify unobserved paths, dynamic entry, deferred work and justified dormant behavior.',
    'dead-file':'Verify external, dynamic, recovery and dormant use before deciding retirement.',
    'documentation-vitality':'Verify accuracy, functional coverage and renderer-dependent destinations.',
    'dup-code':'Review behavioral equivalence, ownership, call sites and intentional redundancy.',
    'fragmentation':'Review ownership and coordination across candidate writers, callers and functional contexts.',
    'outdated-code':'Verify current consumers, supported replacements, compatibility and retirement evidence.',
    'structural-hygiene':'Review responsibility boundaries, coupling and exceptions to physical measurements.',
    'test-vitality':'Map actual assertions and counterexamples to each supported behavior and environment.',
}
assert NEXT_EVIDENCE.keys() == CLAUSES

GROUP_METHODS = {**CANDIDATE_GROUP_CLAUSES, 'guarded-owner-route':'outdated-code'}


def group_index(candidates, known):
    index = defaultdict(lambda: defaultdict(list))
    for group in candidates['groups']:
        kind = group['kind']
        if kind not in GROUP_METHODS:
            continue
        members = group['members']
        require(len(set(members)) == len(members) and set(members) <= known,
                'Bulk source group contains invalid or duplicate members')
        # The stable group ID does not bind the current evidence observations.
        observation_pin = sha(canonical(group))
        if kind=='guarded-owner-route':
            route=group['ownerRoute']
            require({route['predecessor'],route['successor']}==set(members),'Guarded route members differ')
            index[route['predecessor']]['outdated-code'].append(
                dict(method=kind,group=group['id'],population=len(members),observationsSha256=observation_pin,**route))
        else:
            for cell in members:
                index[cell][GROUP_METHODS[kind]].append(
                    dict(method=kind, group=group['id'], population=len(members), observationsSha256=observation_pin))
    return index


def documentation_backlinks(documents, inventory):
    """Index exact file-destination observations by their tracked target."""
    paths = {row[0]:(cell, *row[1:3]) for cell,row in inventory.items()}
    backlinks = defaultdict(dict)
    for path,report in documents.items():
        require(path in paths and path.lower().endswith('.md'), 'Bulk link source is not tracked Markdown')
        source,revision,mode = paths[path]
        require(report['revision']==revision and report['unit']==UNIT and mode in ('100644','100755'),
                'Bulk link source revision or method differs')
        for link in report['links']:
            if link['result']!='PASS':
                continue
            destination=link['destination']
            require(destination in paths, 'Bulk link target is not tracked')
            target,target_revision,mode = paths[destination]
            require(link['targetRevision']==target_revision and mode in ('100644','100755'),
                    'Bulk link target revision or mode differs')
            if target==source:
                continue
            witness = dict(cell=source,path=path,revision=revision,line=link['line'])
            existing = backlinks[target].get(source)
            if existing is None or witness['line']<existing['line']:
                backlinks[target][source] = witness
    return {target:sorted(proofs.values(),key=lambda proof:proof['path']) for target,proofs in backlinks.items()}


def independent_references(row, commit, review_pins):
    """Link exact ordinary reviews without copying or renewing their decisions."""
    if commit is None:
        return {}
    references = {}
    for kind, clause in row.get('clauses', {}).items():
        scope = clause.get('independentScope', {})
        bound = scope.get('reviewedInputs', {})
        if not bound:
            continue
        pins = {key:bound.get(key) for key in (
            'reviewSha256','scopeSha256','scopeFingerprint','claimSha256','witnessSha256')}
        require(kind in CLAUSES and bound.get('reviewCommit') == commit and
                all(isinstance(pin, str) and HEX.fullmatch(pin) for pin in pins.values()) and
                (pins['reviewSha256'],pins['scopeSha256']) in review_pins and
                clause.get('wholeClause') == 'UNKNOWN' and
                bound.get('dependencies', {}).get(row['path']) == dict(mode=row['mode'],oid=row['revision']),
                'Bulk independent scope is not bound to the exact cell and snapshot')
        require(scope.get('coverage') in ('COMPLETE','INCOMPLETE','NOT_APPLICABLE'),
                'Bulk independent scope lacks reviewed coverage')
        references[kind] = dict(state='EXACT_BOUNDED_REVIEW_REFERENCE',commit=commit,
                                reviewScopeCoverage=scope['coverage'],wholeClauseCarried=False,
                                adverseSubjectCount=len(scope.get('adverseReview',{}).get('subjects',())),
                                unresolvedScopeUnits=scope.get('unknown'),
                                correctionAuthority='NOT_GRANTED_BY_REVIEW',**pins)
    return references


def held_producer_rechecks(clause):
    """Reuse verified scorecard leads without awarding assessment or execution credit."""
    pending=[]
    for hint in clause.get('historicalProducerCohorts',()):
        inputs=hint.get('reassessmentInputs') or {}
        changes=hint.get('pendingChanges') or {}
        if inputs.get('provenance')!='HELD_PRODUCER_ONLY' or not any(changes.values()):
            continue
        assess,presence,runtime=(changes[key] for key in ('assessmentInputs','presenceInputs','runtimeInputs'))
        paths=set(inputs['assessmentPaths'])
        receipts=inputs['runtimePaths']
        digests=[inputs.get(key) for key in ('scopeFingerprint','producerScopeFingerprint')]+[hint.get('sourceScorecardSha256')]
        require(hint.get('state')=='HISTORICAL_REVIEW_HINT_ONLY' and hint.get('wholeAssessmentCarried') is False
                and all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in digests)
                and set(assess)<=paths and runtime.keys()<=receipts.keys()
                and all(set(changed)<=set(receipts[pin]) for pin,changed in runtime.items())
                and set(presence)<=paths.union(*receipts.values()),
                'Bulk held producer recheck differs from its verified input bindings')
        pending.append(dict(provenance='HELD_PRODUCER_ONLY',scopeFingerprint=digests[0],producerScopeFingerprint=digests[1],
            sourceScorecardSha256=digests[2],changedAssessmentInputs=assess,verifiedPresenceInputs=presence,
            changedRuntimeInputs=runtime,wholeClauseCarried=False))
    return sorted(pending,key=lambda item:item['scopeFingerprint'])


def scoped_next_evidence(row, pending):
    """Use existing exact obligation and fixture owners; never infer a gap from absence."""
    advice = {}
    for claim in row.get('independentReassessments',()):
        if claim.get('state') != 'HISTORICAL_REASSESSMENT_REQUIRED':
            continue
        kind, pin = claim['clause'], claim.get('obligationSha256')
        record = pending.get(pin)
        if record is None:
            continue
        require((record['cell'],record['clause']) == (row['id'],kind),
                'Bulk reassessment obligation differs from its scorecard subject')
        item = advice.setdefault(kind,dict(kind='CHANGED_REVIEW_INPUTS',
            action='Reassess the exact changed inputs before relying on this historical review.',
            obligations=[]))
        item['obligations'].append(dict(sha256=pin,changedInputs=record['changedDependencies'],
            interruptedInputs=record['verifiedPresenceInputs'],currentEvidence=claim.get('currentEvidence')))
    vitality = 'test-vitality'
    observations = row.get('clauses',{}).get(vitality,{}).get('producerFixtureObservations',())
    fixtures = sorted({(item['fixture'],item['receiptSha256']) for item in observations
                       if item.get('closure') == 'DIRECT_INPUTS_ONLY' and item.get('observations',0)>0})
    if fixtures and vitality not in advice:
        require(all(isinstance(pin,str) and HEX.fullmatch(pin) for _,pin in fixtures),
                'Bulk fixture next evidence lacks exact receipt pins')
        advice[vitality] = dict(kind='EXACT_FIXTURE_ASSERTION_SCOPE',
            action='Reuse the exact fixture results. Map their assertions to the outstanding behavior and environment before running more.',
            receipts=[dict(fixture=fixture,sha256=pin) for fixture,pin in fixtures])
    for kind,clause in row.get('clauses',{}).items():
        if scopes:=held_producer_rechecks(clause):
            primary=advice.setdefault(kind,dict(kind='RECHECK_HELD_PRODUCER_INPUTS',
                action='Recheck the bound changed or interrupted inputs for this historical producer observation; it does not establish whole-clause coverage.'))
            primary.update(heldProducerRechecks=scopes[:8],omittedHeldProducerRechecks=max(0,len(scopes)-8))
    kind='documentation-vitality'
    doc=row.get('clauses',{}).get(kind,{})
    if 'literalDestinationScan' in doc:
        scan=doc['literalDestinationScan']
        require(isinstance(scan,dict) and scan.keys()=={'state','eligible'} and isinstance(scan['state'],str)
                and (scan['eligible'] is None or type(scan['eligible']) is int),'Invalid literal destination scan')
        actions={'EMPTY':'No eligible literal file links. Review content and unsupported destination forms.',
                 'BYTE_LIMIT':'Source exceeds the Markdown byte bound. Obtain a bounded complete scan.',
                 'SIZE_UNAVAILABLE':'Recover the exact source size before scanning literal destinations.',
                 'UNSUPPORTED_TEXT':'Inspect encoding or binary content before assessing literal destinations.'}
        state=scan['state']
        observation=doc.get('reproducibleObservation',{})
        measured=state=='MEASURED'
        population=row['advisory']['populations'].get('tracked-markdown-destinations')
        rendered=None
        if not measured:
            require('tracked-markdown-fragments' not in row['advisory']['populations'],
                    'Literal destination scan has unbound fragment outcomes')
        if 'reproducibleObservation' in doc:
            require(isinstance(observation,dict) and observation.get('unit')==UNIT
                    and observation.get('revision')==row['revision'],'Literal destination scan source differs')
            observed,failed=observation.get('eligible'),observation.get('failed')
            require(type(observed) is int and type(failed) is int and 0<=failed<=observed
                    and observed==scan['eligible'] and population==dict(beneficial=observed-failed,adverse=failed),
                    'Literal destination scan population differs')
            rendered=observation.get('renderedFileLinks')
            if 'renderedFileLinks' in observation:
                require(isinstance(rendered,dict) and bool(rendered) and rendered.keys()<={'PASS','FAIL','UNASSESSED'}
                        and all(type(n) is int and n>0 for n in rendered.values()),'Literal destination scan renderer mismatch')
            require((state=='EMPTY' and rendered) or (measured and observed>0),'Literal destination scan state differs')
        else:
            require(not measured and population is None,'Literal destination scan has unbound outcomes')
        require(measured or (state in actions and scan['eligible']==(0 if state=='EMPTY' else None)),
                'Literal destination scan differs from scorecard evidence')
        if state in actions:
            item=advice.setdefault(kind,dict(kind='LITERAL_DESTINATION_SCAN',action=actions[state]))
            item['literalDestinationScan']=scan
        if rendered:
            item=advice.setdefault(kind,dict(kind='RENDERED_FILE_LINKS',
                action='Review rendered links separately from literal links and verify document accuracy.'))
            item['renderedFileLinks']=rendered
    return advice


def exact_execution_references(advisory, revision, inputs):
    """Keep the scorecard's validated witnesses addressable; do not infer new outcomes."""
    if inputs is None:
        return {}
    populations = advisory['populations']
    runtime, reports = inputs
    references = {}
    receipts = advisory.get('executionReceipts', [])
    positive = populations.get('direct-suite-reachability', {}).get('beneficial', 0)
    if receipts or positive:
        require(bool(receipts) and len(receipts)==len(set(receipts))
                and all(pin in runtime for pin in receipts),
                'Bulk runtime receipt differs from its scorecard evidence')
        references['dead-code'] = dict(runtimeReceiptSha256=sorted(receipts))
    contracts = advisory.get('nativeContracts', [])
    count = populations.get('native-qualification-contract', {}).get('beneficial', 0)
    require(count==len(contracts), 'Bulk native contract population differs')
    if contracts:
        from qualification_log_evidence import fixture_contract_kind
        witnesses = []
        seen = set()
        for contract in contracts:
            fixture = contract['fixture']
            dependencies = contract['dependenciesSha256']
            bindings = contract['qualificationReports']
            require(fixture not in seen and contract['revision']==revision
                    and contract['evidenceKind']=='VALIDATED_FIXTURE_CONTRACT'
                    and isinstance(dependencies,str) and HEX.fullmatch(dependencies)
                    and bool(bindings) and len({b['sha256'] for b in bindings})==len(bindings)
                    and all(reports.get(b['sha256'])==b['profile'] for b in bindings)
                    and fixture_contract_kind(bindings)=='VALIDATED_FIXTURE_CONTRACT',
                    'Bulk native contract differs from its scorecard evidence')
            seen.add(fixture)
            witnesses.append(dict(fixture=fixture,dependenciesSha256=dependencies,
                                  qualificationReports=sorted(bindings,key=lambda b:b['sha256'])))
        references['test-vitality'] = dict(nativeFixtureContracts=sorted(witnesses,key=lambda b:b['fixture']))
    return references


def project(row, groups, backlinks=(), file_uses=(), *, commit=None, review_pins=(), pending=None, execution_inputs=None, historical_pins=None):
    """Return one shared witness per evidenced clause. Whole-clause state stays separate."""
    advisory = row['advisory']
    retained = exact_execution_references(advisory, row.get('revision'), execution_inputs)
    populations = defaultdict(dict)
    for method, outcomes in advisory['populations'].items():
        definition = MEASURES.get(method)
        require(definition is not None,'Unknown bounded scorecard evidence method')
        counts = bounds(outcomes, thresholds=False)
        populations[definition['clause']][method] = {
            key:counts[key] for key in ('eligible','beneficial','adverse','unknown','dormant','complementary','excluded')
        }
    if backlinks:
        populations['documentation-vitality']['tracked-documentation-backlinks'] = dict(
            eligible=len(backlinks),beneficial=len(backlinks),adverse=0,unknown=0,dormant=0,complementary=0,excluded=0)
    candidates = {clause:list(items) for clause,items in groups.items()}
    if file_uses:
        require(all((use['path'],use['revision'])==(row['path'],row['revision']) and use['state'] in
                    ('REGISTERED_NOT_EXECUTION','DOCUMENTED_OPERATOR_INVOCATION') for use in file_uses),
                'Bulk file-use evidence is not bound to its current revision or method')
        candidates['dead-file'] = [dict(method='source-bound-file-use',**use) for use in file_uses]
    if row['category'] != 'unclassified':
        candidates['categorization'] = [dict(method='native-classification',category=row['category'],
            functionalMemberships=row['functionalMemberships'])]
    if (shape := advisory.get('definitionOverlap')) and shape['withExactPeer']>0:
        candidates.setdefault('dup-code',[]).append(dict(method='parsed-definition-overlap',**shape))
    if deprecated := advisory.get('deprecationLines'):
        candidates.setdefault('outdated-code',[]).append(dict(method='source-deprecation-annotation',lines=deprecated))
    historical = advisory.get('historicalFixtureContracts', [])
    seen = set()
    for prior in historical:
        pin = prior['reportSha256']
        key = (pin,prior['fixture'])
        require(key not in seen and prior['state']=='HISTORICAL_BOUNDED_FIXTURE_REFERENCE'
                and prior['wholeClauseCarried'] is False and prior['cell']==row['id']
                and prior['sourceRevision']==row['revision'] and prior['originalCommit']!=commit
                and (historical_pins or {}).get(pin)==(prior['originalCommit'],prior['originalTree'])
                and HEX.fullmatch(prior['registeredDependenciesSha256'])
                and type(prior['registeredDependencyCount']) is int and prior['registeredDependencyCount']>0,
                'Bulk historical qualification reference differs from its exact bindings')
        seen.add(key)
        candidates.setdefault('test-vitality',[]).append(dict(method='historical-bounded-fixture',**prior))
    references = independent_references(row, commit, review_pins)
    advice = scoped_next_evidence(row, pending or {})
    records = []
    for clause in sorted(populations.keys() | candidates.keys() | references.keys() | advice.keys() | retained.keys()):
        measures = populations.get(clause,{})
        observations = sorted(candidates.get(clause,()),key=canonical)
        measured = sum(counts['beneficial']+counts['adverse'] for counts in measures.values())
        adverse = any(counts['adverse'] for counts in measures.values())
        status = ('BOUNDED_FINDING' if adverse else 'BOUNDED_MEASURED' if measured else
                  'CANDIDATE' if observations else 'UNRESOLVED')
        evidence = dict(clause=clause,populations=measures,candidates=observations)
        if clause in retained:
            evidence['retainedExecutionReference'] = dict(sourceRevision=row['revision'],
                wholeClauseCarried=False, **retained[clause])
        if clause in references:
            evidence['independentReviewReference'] = references[clause]
        if clause in advice:
            evidence['nextEvidence'] = advice[clause]
        if clause=='documentation-vitality' and backlinks:
            evidence['trackedDocumentationBacklinks'] = dict(targetPath=row['path'],targetRevision=row['revision'],
                sources=backlinks)
        witness = canonical(evidence)
        records.append((clause,status,measured,sha(witness),witness))
    return records
