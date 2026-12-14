"""Join advisory profiles to the native scorecard without issuing admission."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from advisory_source import bind_written_node_children, retain_retired_producer_scopes
from advisory_search import advisory_use_indexes
from advisory_health import (aggregate, cell_outcomes, independent_review_continuity,
                             independent_review_impact_reasons, retain_pending_independent_reviews)
from cell_review import canonical, require, sha
from clause_evidence import cohort_reassessment_inputs
from interconnectivity import context_index, scoped_memberships
from invalidation import cohort_lifecycle_events, cohort_presence_inputs, pending_cohort_changes
from relationships import GENERIC
from runtime_statement_evidence import verify_receipts
SCHEMA='eveos.dex.advisory.v1'
METHODS=('advisory.py','assessment.py','advisory_health.py','advisory_source.py','awareness.py','js_ast_sensor.cjs',
         'markdown_fragments.py','clause_evidence.py',
         'flow_sensor.cjs','flow_evidence.py','unittest_observations.py','python_assertion_bindings.py','review_pack_measurement.py','relationships.py','structural_measurement.py',
         'scorecard.py','asset_discovery.py','advisory_query.py','advisory_search.py','invalidation.py','interconnectivity.py',
         'qualification_evidence.py','qualification_log_evidence.py','qualification_observations.json','role_obligations.py','manifest_observations.py','snapshot.py','cohort_populations.py')
GROUP_LIMIT=96
ORDER={'exact-blob':0,'exact-definition':1,'binding-name-independent-definition':2,
       'multiple-state-writers':3,'competing-global-owners':4,'shared-api-literal':5,'boolean-signal-contract':6,
       'guarded-owner-route':7,'same-symbol':8}


def cohort_hint_key(cohort):
    return (cohort.get('reassessmentInputs') or {}).get('scopeFingerprint') or cohort.get('assessmentId')


def historical_cohort_sources(clause):
    past=clause.get('historicalProducerCohorts') or [clause.get('historicalProducerCohort',{})]
    unique={}
    for cohort in (*past,clause.get('producerCohort',{})):
        if cohort:
            unique.setdefault(cohort_hint_key(cohort),cohort)
    return unique.values()


def has_cohort_evidence(cohort):
    scoped=(cohort.get('assessmentId') and cohort.get('populationEstablished')
            and (cohort.get('eligible') or cohort.get('applicability')=='not-applicable'))
    legacy_ready=cohort.get('assessmentId') and cohort.get('disposition') in ('READY_FOR_REVIEW','FINDING')
    return bool(scoped or legacy_ready or cohort.get('observedUnits') or cohort.get('runtimeObservedUnits'))


def cohort_object(row):
    return row['id'],row['path'],row['revision'],row.get('mode')


def cohort_change_events(previous,current):
    old,new=({row['path']:cohort_object(row) for row in rows} for rows in (previous,current))
    return [dict(path=path) for path in sorted(old.keys()|new.keys()) if old.get(path)!=new.get(path)]


def predecessor_view(repo,prior,prior_pin,directory,pin):
    from advisory_query import View
    require(isinstance(pin,str) and bool(pin),'Predecessor scorecard needs exact digest')
    view=View(repo,prior['commit'],directory,pin)
    view.verify_ledger(prior,prior_pin,'Predecessor scorecard')
    return view


def inherit_historical_cohorts(view, prior_pin, rows, impacts=None, current_pin=None):
    if view is None:
        return dict(state='PREDECESSOR_SCORECARD_NOT_SUPPLIED',hintsRetained=0)
    pin=view.scorecard_sha256
    events=cohort_change_events(view.rows.values(),rows)
    verified=cohort_lifecycle_events(impacts,prior_pin,current_pin)
    interrupted=cohort_presence_inputs(view,impacts,prior_pin,current_pin)
    current={row['id']:row for row in rows}
    reviews=retain_pending_independent_reviews(independent_review_continuity(view.rows,current,verified_presence_inputs=interrupted),
                                               view.summary,current,commit=view.commit,scorecard=pin,verified_presence_inputs=interrupted,
                                               verified_restorations={cid for cid,kinds in verified.items() if 'restore' in kinds})
    for observation in reviews['observations']:
        if reasons:=set(independent_review_impact_reasons(observation)):
            row=current[observation['cell']]
            row['candidateImpactReasons']=sorted(reasons|set(row.get('candidateImpactReasons',())))
    from cell_review_policy import project_reassessments
    project_reassessments(reviews,rows,current)
    retired_pending=sum(any(hint.get('pendingChanges',{}).values()) for cid,kinds in verified.items()
        if cid in view.rows and cid not in current and 'retire' in kinds
        for clause in view.rows[cid]['clauses'].values() for hint in historical_cohort_sources(clause))
    compared=include_historical_cohort_dependencies(view,dict(events=events,affectedCandidates=[]),revised_subjects=True)
    changes={(r['id'],r['clause'],r['scopeFingerprint']):r for r in compared.get('historicalCohortRechecks',())}
    count=pending_count=0
    for row in rows:
        old=view.rows.get(row['id'])
        if old is None:
            continue
        revised=cohort_object(old)!=cohort_object(row)
        for kind,clause in row['clauses'].items():
            carried=[]
            current_key=cohort_hint_key(clause.get('producerCohort',{}))
            for previous in historical_cohort_sources(old.get('clauses',{}).get(kind,{})):
                if not (previous.get('reassessmentInputs') or has_cohort_evidence(previous)):
                    continue
                hint={key:previous[key] for key in ('assessmentId','populationEstablished','applicability','eligible',
                      'disposition','observedUnits','runtimeObservedUnits','reassessmentInputs') if key in previous}
                change=changes.get((row['id'],kind,cohort_hint_key(previous)),{})
                pending=pending_cohort_changes(previous,change,interrupted,subject=old['path'] if revised else None)
                outstanding=any(pending.values())
                if not outstanding and (revised or cohort_hint_key(previous)==current_key):
                    continue
                subject_state=('REVISED_SUBJECT_REVIEW_REQUIRED' if old['path']==row['path'] else
                    'VERIFIED_MOVE_REVIEW_REQUIRED' if 'move' in verified.get(row['id'],()) else 'MOVED_SUBJECT_REVIEW_REQUIRED')
                hint.update(sourceCommit=previous.get('sourceCommit',view.commit),
                            sourceScorecardSha256=previous.get('sourceScorecardSha256',pin),
                            state='HISTORICAL_REVIEW_HINT_ONLY',wholeAssessmentCarried=False,
                            sourceSubject=previous.get('sourceSubject',dict(path=old['path'],revision=old['revision'],mode=old.get('mode'))),
                            subjectState=subject_state if revised else previous.get('subjectState','UNCHANGED_SUBJECT'),
                            pendingChanges=pending)
                carried.append(hint)
                count+=1
                pending_count+=int(outstanding)
            if carried:
                clause['historicalProducerCohorts']=carried
    return dict(state='PINNED_PREDECESSOR_REVIEW_HINTS',hintsRetained=count,pendingReviewHints=pending_count,
                retiredPendingScopes=retired_pending,retiredProducerScopes=retain_retired_producer_scopes(view,current,verified),priorCommit=view.commit,
                priorScorecardSha256=pin,independentReviewContinuity=reviews,wholeAssessmentCarried=False)


def include_historical_cohort_dependencies(view, result, *, revised_subjects=False, verified_presence_inputs=(), current_rows=None):
    """Use the pinned scorecard's verified scope and receipt dependencies for targeted review."""
    changed={event['path'] for event in result['events']}
    retired={e['id'] for e in result['events'] if e.get('kind')=='retirement-proposal'}
    presence=set(verified_presence_inputs)
    if not (changed or presence):
        return result
    affected={row['id']:dict(row,reasons=list(row['reasons'])) for row in result['affectedCandidates']}
    rechecks,unavailable=[],[]
    for cid,row in sorted(view.rows.items()):
        if cid in retired or current_rows is not None and cid not in current_rows: continue
        path=(current_rows[cid] if current_rows is not None else row)['path']
        # Only subtract the ordinary subject change from matched inputs, not the entire delta.
        subject=set() if revised_subjects else {row['path']}
        for kind,clause in sorted(row.get('clauses',{}).items()):
            for cohort in historical_cohort_sources(clause):
                inputs=cohort.get('reassessmentInputs')
                if not inputs:
                    if not (subject & changed) and has_cohort_evidence(cohort):
                        unavailable.append(dict(id=cid,path=path,clause=kind,assessmentId=cohort.get('assessmentId'),
                                                state='PROVENANCE_UNAVAILABLE'))
                    continue
                assessment=sorted(changed.intersection(inputs['assessmentPaths'])-subject)
                runtime={pin:sorted(hit) for pin,paths in inputs['runtimePaths'].items() if (hit:=changed.intersection(paths)-subject)}
                interrupted=sorted(presence.intersection(set(inputs['assessmentPaths']).union(*inputs['runtimePaths'].values()))-subject)
                if not (assessment or runtime or interrupted):
                    continue
                target=affected.setdefault(cid,dict(id=cid,path=path,state='reassessment-candidate',reasons=[]))
                target['reasons']=sorted(set(target['reasons'])
                    | ({'historical-assessment-input:'+kind} if assessment else set())
                    | ({'historical-runtime-input:'+kind} if runtime else set())
                    | ({'historical-producer-input-presence:'+kind} if interrupted else set()))
                rechecks.append(dict(id=cid,path=path,clause=kind,scopeFingerprint=inputs['scopeFingerprint'],
                    historicalSubjectState=cohort.get('subjectState','UNCHANGED_SUBJECT'),
                    changedAssessmentInputs=assessment,changedRuntimeInputs=runtime,wholeAssessmentCarried=False,
                    **({'verifiedPresenceInputs':interrupted} if interrupted else {}),
                    **{key:inputs[key] for key in ('provenance','producerScopeFingerprint') if key in inputs}))
    return dict(result,affectedCandidates=[affected[cid] for cid in sorted(affected)],affectedCandidateCount=len(affected),
                historicalCohortRechecks=rechecks,historicalCohortProvenanceUnavailable=unavailable)


def receipt_ids(receipts):
    ids=set()
    for _,raw in receipts:
        cells=json.loads(raw)['cells']
        require(isinstance(cells,list) and 0<len(cells)<=48,'Invalid advisory runtime receipt population')
        ids.update(cell['id'] for cell in cells)
    return ids


def storage_write_groups(rows, source):
    groups=defaultdict(list)
    for cid,facts in source.items():
        row=rows[cid]
        for operation in facts.get('storageWrites',[]):
            family=operation['family']
            key=operation.get('keySha256')
            # A computed key cannot establish shared state across owners.
            # Scope it to the originating cell until the receiver and key are resolved.
            scope=key or cid
            disposition=('TEST_CANDIDATE' if row['category']=='test-candidate' else
                         'SESSION_STORAGE_CANDIDATE' if family=='sessionStorage' else 'WRITER_AUTHORITY_UNVERIFIED')
            groups[family,operation['operation'],scope,disposition].append(
                dict(cell=cid,line=operation['line'],column=operation['column'],dynamic=operation['dynamic']))
    return [
        dict(id=sha(canonical([family,operation,scope,disposition])),family=family,operation=operation,
             scope=scope,disposition=disposition,sites=sorted(sites,key=lambda row:(row['cell'],row['line'],row['column'])),
             cellCount=len({row['cell'] for row in sites}))
        for (family,operation,scope,disposition),sites in sorted(groups.items(),
            key=lambda pair:(-len(pair[1]),pair[0]))
    ]


def guarded_owner_routes(rows, source):
    owners=defaultdict(list)
    for cell,facts in source.items():
        if rows[cell]['category']=='test-candidate':
            continue
        for symbol in facts['symbols']:
            owners[symbol['name']].append((cell,symbol))
    for name,declared in sorted(owners.items()):
        if len(declared)!=1:
            continue
        predecessor,symbol=declared[0]
        if not (route:=symbol.get('ownerRoute')):
            continue
        target=route['target']
        if not symbol.get('topLevelMember') or target.rsplit('.',1)[-1]!=name.rsplit('.',1)[-1]:
            continue
        destinations=owners.get(target,())
        if len(destinations)!=1 or destinations[0][0]==predecessor:
            continue
        successor,definition=destinations[0]
        if not definition.get('topLevelMember') or definition.get('ownerRoute'):
            continue
        sites=dict(predecessor=predecessor,successor=successor,sourceDefinitionLine=symbol['line'],
                   successorDefinitionLine=definition['line'],**route)
        yield dict(id=sha(canonical(['guarded-owner-route',name,target,predecessor,successor])),
                   kind='guarded-owner-route',key=name,members=[predecessor,successor],
                   subsystems=sorted({rows[c]['subsystem'] for c in (predecessor,successor)}),
                   status='INVESTIGATE',ownerRoute=sites)


def candidates(rows, source, graph):
    groups=defaultdict(set)
    writers=defaultdict(set)
    shapes,signals=defaultdict(list),defaultdict(list)
    omitted=Counter()
    for item in graph['groups']:
        if item['kind']=='exact-blob-candidate' and len(item['ids'])>1:
            groups['exact-blob',item['key']].update(item['ids'])
    for cid,facts in source.items():
        for symbol in facts['symbols']:
            name=symbol['name'].casefold()
            if len(name)>=5 and name not in GENERIC:
                groups['same-symbol',name].add(cid)
        for route in facts['apiLiterals']:
            groups['shared-api-literal',route].add(cid)
        for role in facts['roles']:
            if role['operation']=='write' and role['family'] in ('browser-storage','global-function'):
                kind='multiple-state-writers' if role['family']=='browser-storage' else 'competing-global-owners'
                writers[kind,role['key']].add(cid)
        if rows[cid]['category']!='test-candidate':
            for signal in facts.get('globalBooleanSignals',()):
                if len(sites:=signals[signal['key']])<=GROUP_LIMIT:
                    sites.append(dict(cell=cid,**{k:v for k,v in signal.items() if k!='key'}))
        for unit in facts['definitions']:
            # Test peers and production peers are separate eligible populations.
            category='test' if rows[cid]['category']=='test-candidate' else 'source'
            key=category+':'+unit['fingerprint']
            shapes['exact-definition',key].append((cid,unit))
            if 'bindingIndependentFingerprint' in unit:
                key=category+':'+unit['bindingIndependentFingerprint']
                shapes['binding-name-independent-definition',key].append((cid,unit))
    groups.update(writers)
    for key,units in shapes.items():
        members={cid for cid,_ in units}
        if len(members)<2:
            continue
        if key[0]=='binding-name-independent-definition' and len({u.get('symbol') for _,u in units})<2:
            continue
        groups[key]=members
    for key,sites in signals.items():
        if len(sites)>GROUP_LIMIT:
            omitted['boolean-signal-contract']+=1
            continue
        writers={row['cell'] for row in sites if row['role']=='write'}
        readers={row['cell'] for row in sites if row['role']=='compare'}
        if writers and readers and len(writers|readers)>1:
            groups['boolean-signal-contract',key]=writers|readers
    result=[]
    for (kind,key),cells in groups.items():
        if len(cells)<2:
            continue
        if len(cells)>GROUP_LIMIT:
            omitted[kind]+=1
            continue
        domains=sorted({rows[cid]['subsystem'] for cid in cells})
        members=sorted(cells,key=lambda cid:rows[cid]['path'])
        group=dict(id=sha(canonical([kind,key,members])),kind=kind,key=key,members=members,
                   subsystems=domains,status='INVESTIGATE')
        if kind=='boolean-signal-contract':
            group['signalSites']=sorted(signals[key],key=lambda row:(row['cell'],row['line'],row['column']))
        if (kind,key) in shapes:
            group['definitions']=[dict(cell=cid,line=unit['startLine'],endLine=unit['endLine'],
                                      symbol=unit.get('symbol'))
                                  for cid,unit in sorted(shapes[kind,key],key=lambda item:(item[0],item[1]['ordinal']))]
        result.append(group)
    result.extend(guarded_owner_routes(rows,source))
    result.sort(key=lambda group:(ORDER[group['kind']],-len(group['subsystems']),len(group['members']),group['key']))
    peers=Counter()
    for (kind,_),units in shapes.items():
        if kind=='exact-definition' and len({cid for cid,_ in units})>1:
            peers.update(cid for cid,_ in units)
    return result,dict(omitted),peers


def clause_coverage(rows, groups):
    def grouped(*kinds):
        return len({cid for group in groups if group['kind'] in kinds for cid in group['members']})

    def supporting(field):
        return sum(bool(row['advisory'].get(field)) for row in rows)

    def population(name):
        return sum(name in row['advisory']['populations'] for row in rows)

    definition_candidates={row['id'] for row in rows if row['advisory'].get('definitionOverlap',{}).get('withExactPeer',0)>0}
    definition_candidates.update(cid for group in groups if group['kind'] in
                                 ('exact-definition','binding-name-independent-definition') for cid in group['members'])

    return {
        'dead-file':dict(cells=population('registered-functional-use'),method='registered commands, exact fixture inputs and runtime entry',
                        limit='Unknown source cells may have indirect or dormant use'),
        'dead-code':dict(cells=population('direct-suite-reachability'),method='parsed direct-suite statement sites',limit='Dynamic control flow and unexecuted sites remain open'),
        'documentation-vitality':dict(cells=population('tracked-markdown-destinations'),method='literal link destination census',limit='Meaning and documentation coverage require review'),
        'structural-hygiene':dict(cells=population('first-party-line-policy'),method='native first-party line policy',limit='Responsibility splits require review'),
        'test-vitality':dict(cells=population('direct-fixture-results'),method='exact fixture and direct input pairs',limit='Behavior coverage requires exact assertions and interfaces'),
        'dup-code':dict(cells=len(definition_candidates),scannedCells=supporting('definitionOverlap'),
                        method='exact and binding-name-independent parsed definitions',limit='Behavioral substitutability requires review'),
        'outdated-code':dict(cells=len({row['id'] for row in rows if row['advisory'].get('deprecationLines')}
            | {group['ownerRoute']['predecessor'] for group in groups if group['kind']=='guarded-owner-route'}),
            method='source deprecation annotations and exact guarded delegation leads',
            limit='Written route only; actual ownership, compatibility and retirement are unverified'),
        'categorization':dict(cells=len(rows),method='native physical classifier and effective context membership',limit='Logical ownership requires review'),
        'fragmentation':dict(cells=grouped('multiple-state-writers','competing-global-owners'),method='shared lexical state writers and global owners',limit='Overlap may be intentional and uses lexical reachability'),
        'contract-divergence':dict(cells=grouped('shared-api-literal','boolean-signal-contract'),method='shared literal routes and parsed global Boolean signals',limit='Verify receiver scope, ownership, timing, consumer meaning and failure behavior'),
    }


def attach(repo, entries, ledger, ledger_hash, rows, graph, contexts, roles, source, receipts, qualifications=()):
    from qualification_evidence import acquisition, catalog, contract_observations, verify_origin
    from qualification_log_evidence import partition_fixture_contracts
    engineering={}
    contracts,reports=contract_observations(repo,entries,ledger,qualifications,engineering=engineering)
    native_contracts,reported_contracts=partition_fixture_contracts(contracts)
    policies=catalog(repo,ledger['commit']) if reports else {}
    used=set()
    for _,raw in receipts:
        document=json.loads(raw)
        fixture=document['fixture']
        if fixture.startswith('qualification:'):
            pin=document['qualificationReportSha256']
            require(pin in reports,'Qualification runtime receipt requires its exact gate report')
            key=(pin,verify_origin(document,reports[pin],policies))
            require(key not in used,'Qualification execution was bound more than once for the same report')
            used.add(key)
    by_id={row['id']:row for row in rows}; delegated_uses=bind_written_node_children(source.cells,by_id,roles)
    context_by_id,memberships,effective,_=context_index(contexts)
    commands=defaultdict(set)
    for role in roles:
        commands[role['targetId']].add(role['script'])
    require(receipt_ids(receipts)<=source.measurements.keys(),'Runtime receipt cell was outside the source scan')
    execution=verify_receipts(repo,entries,ledger,ledger_hash,source.measurements,receipts)
    from assessment import attach_definition_evidence, statement_window_index
    indexed_uses=advisory_use_indexes(repo,entries,engineering,receipts)
    indexed_uses+=(('pythonStatementOverlap',statement_window_index(by_id,source.cells)),)
    groups,oversized,definition_peers=candidates(by_id,source.cells,graph)
    group_counts=Counter(group['kind'] for group in groups)
    availability=Counter()
    deprecations=[]
    for row in rows:
        cid=row['id']
        facts=source.cells.get(cid,{})
        symbols=facts.get('symbols',[])
        contract_paths=facts.get('apiLiterals',[])
        statement=facts.get('statements')
        found=execution.get(cid,{})
        contracts=native_contracts.get(row['path'],[])
        counts=cell_outcomes(row,statement,found,bool(facts),contracts)
        profile=dict(lifecycle='active-draft',statements=statement,populations=counts)
        for field,index in indexed_uses:
            if use:=index.get((row['path'],row['revision'])):
                profile[field]=use
        if facts:
            profile.update({field:facts[field] for field in ('symbols','protocolTags','apiLiterals','headings',
                            'roles','deprecationLines','storageWrites','storageWritesOmitted','writtenNodeChildLaunches',
                            'writtenOrderPreconditionLeads') if facts.get(field)})
        if cid in delegated_uses: profile['writtenDelegatedUse']=dict(leads=delegated_uses[cid][:24],omitted=max(0,len(delegated_uses[cid])-24))
        if commands[cid]:
            profile['commands']=sorted(commands[cid])
        if found:
            profile['executionReceipts']=sorted({item['receiptSha256'] for observations in found.values() for item in observations})
        if contracts:
            profile['nativeContracts']=contracts
        if reported:=reported_contracts.get(row['path']):
            profile['reportedFixtureContracts']=reported
        if 'registered-functional-use' in counts:
            profile['useWitnesses']=[key for key,seen in (
                ('registered-command',commands[cid]),('registered-fixture',row['clauses']['test-vitality'].get('producerFixtureObservations')),
                ('native-contract',contracts),('exact-statement-entry',found)) if seen]
        if facts.get('symbolsOmitted') or facts.get('literalsOmitted') or facts.get('globalBooleanSignalsOmitted'):
            profile['facetBudgetLimited']=True
        attach_definition_evidence(profile,facts,definition_peers[cid])
        if facts.get('deprecationLines'):
            deprecations.append(dict(cell=cid,lines=facts['deprecationLines'],
                                     currentCandidateConsumers=row['relationshipObservations']['incomingFunctionalCandidates'],
                                     status='SUCCESSOR_UNVERIFIED'))
        row['advisory']=profile
        availability.update({
            'scannedSourceCells':int(bool(facts)),
            'discoverableCells':int(bool(symbols or commands[cid] or contract_paths or facts.get('headings') or facts.get('protocolTags'))),
            'symbolCells':int(bool(symbols)),
            'apiLiteralCells':int(bool(contract_paths)),
            'functionalContextCells':int(bool(memberships[cid])),
            'statementCells':int(bool(statement and statement['state']=='MEASURED')),
            'statementEntryWitnesses':len(found),
            'cellsWithBoundedPopulations':int(bool(counts)),
            'storageWriteCandidateCells':int(bool(facts.get('storageWrites'))),
            'storageWriteCandidateSites':len(facts.get('storageWrites',[])),
            'storageWriteSitesOmitted':facts.get('storageWritesOmitted',0),
        })
    health=aggregate(rows,scoped_memberships(contexts,context_by_id,effective))
    write_groups=storage_write_groups(by_id,source.cells)
    assert sum(len(group['sites']) for group in write_groups)==availability['storageWriteCandidateSites']
    availability['identityProfiles']=len(rows)
    context_kinds=Counter(item['kind'] for item in context_by_id.values())
    cross=sum(by_id[edge['source']]['subsystem']!=by_id[edge['target']]['subsystem'] for edge in graph['edges'])
    instrument=dict(source.instrument,sourceHashes={name:sha(Path(__file__).with_name(name).read_bytes().replace(b'\r\n',b'\n'))
                                                   for name in METHODS})
    report=dict(schema=SCHEMA,commit=ledger['commit'],tree=ledger['tree'],instrument=instrument,
                completeness=dict(availability),contextKinds=dict(context_kinds),crossSubsystemCandidateEdges=cross,
                contextsWithoutProvenClosure=len(context_by_id),contextClosure='UNPROVEN',
                groups=dict(group_counts),omittedOversizedGroups=oversized,deprecationCandidates=len(deprecations),
                storageWriteGroups=len(write_groups),
                runtimeReceiptDigests=[digest for digest,_ in receipts],publication='HELD',health=health,
                clauseCoverage=clause_coverage(rows,groups),
                nativeQualification=dict(boundCells=len(native_contracts),validatedPairs=sum(map(len,native_contracts.values())),
                    reportedOnlyPairs=sum(map(len,reported_contracts.values())),
                    fixtures=sorted({row['fixture'] for contracts in native_contracts.values() for row in contracts}),
                    executionCaptures=sorted({name for _,name in used}),
                    acquisition=acquisition(repo,ledger['commit'],policies,reports,native_contracts,execution,by_id),
                    reports=[dict(sha256=pin,profile=data[2]) for pin,data in sorted(reports.items())]))
    if engineering:
        report['nativeQualification']['affectedEngineeringGates']=[dict(reportSha256=pin,**item) for pin,item in sorted(engineering.items())]
    return report,dict(groups=groups,deprecations=deprecations,storageWriteGroups=write_groups)
