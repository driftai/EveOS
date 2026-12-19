"""Exact population scorecard over native DEX lineage, graph and review evidence."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys
from advisory_health import independent_scopes, independent_adverse_work_queue
from assessment import assess as assess_candidates
from cell_review import CLAUSES, canonical, read_bounded, require, sha, unique_fields
from discovery import build_enriched
from documentation_observations import observations as documentation_observations
from interconnectivity import build as build_contexts, context_index
from invalidation import plan
from ledger import SnapshotBindingError, bound_active_records
from role_obligations import command_roles
from snapshot import blob_prefixes, git, snapshot

SCHEMA = 'eveos.dex.cellular-scorecard.v1'
SIZE_POLICY = 'tools/smoke/first_party_file_size_smoke.js'
SCOPE_COUNTERS = ('wholeClauseUnknown','proposedScopes','declaredApplicability','independentlyReviewedScopes',
                  'declaredScopeComplete','declaredScopeIncomplete','declaredScopeNotApplicable',
                  'passUnits','failUnits','unresolvedUnits','policyPass','policyFail','policyUnresolved')

def exact_ledger(repo, ref, path):
    raw = read_bounded(path.absolute())
    ledger = json.loads(raw, object_pairs_hook=unique_fields)
    commit, tree, entries = snapshot(repo, ledger['commit'] if ref is None else ref)
    try: bound_active_records(commit,tree,entries,ledger)
    except SnapshotBindingError as error:
        raise ValueError('Scorecard ledger snapshot mismatch' if error.kind=='snapshot' else 'Scorecard ledger differs from Git inventory') from error
    return ledger, entries, sha(raw)

def scoped_written_effect(*args, **kwargs):
    from scorecard_scoped import construct
    return construct(*args, **kwargs)

def structural_observations(repo, entries):
    policy = next((entry for entry in entries if entry.path == SIZE_POLICY),None)
    require(policy and policy.mode=='100644' and policy.kind=='blob', 'Owning size policy unavailable')
    evaluator = (Path(__file__).resolve().parents[2]/SIZE_POLICY)
    committed = git(repo,'cat-file','blob',policy.oid)
    require(evaluator.read_bytes().replace(b'\r\n',b'\n')==committed.replace(b'\r\n',b'\n'),
            'Running size policy differs from the scored Git snapshot')
    regular = {entry.path:entry for entry in entries if entry.mode in ('100644','100755') and entry.kind=='blob'}
    env = {k:v for k,v in os.environ.items() if k.upper() not in ('NODE_OPTIONS','NODE_PATH')}
    result = subprocess.run(['node',str(evaluator),'--classify-snapshot-paths'], input=canonical(sorted(regular)),
                            capture_output=True, check=True, env=env, timeout=30)
    policy_result = json.loads(result.stdout)
    eligible = policy_result['eligible']
    require(len(set(eligible))==len(eligible) and set(eligible)<=regular.keys(), 'Invalid size policy coverage')
    counts = blob_prefixes(repo,[regular[name] for name in eligible],physical_lines=True)
    evidence = {}
    for name in eligible:
        entry = regular[name]
        lines = counts.get(entry.oid,(None,None))[1]
        result = 'UNRESOLVED' if lines is None else 'FAIL' if lines>policy_result['limit'] else 'PASS'
        evidence[name] = dict(unit='first-party-physical-line-limit',result=result,lines=lines,
                              limit=policy_result['limit'],headroom=policy_result['headroom'],
                              policyPath=SIZE_POLICY,policyRevision=policy.oid,revision=entry.oid)
    return evidence

def proposed_scopes(repo, entries, ledger, ledger_hash, proposal_path, parser):
    if proposal_path is None:
        return {}
    from cell_review_policy import index_scopes
    from review_pack_measurement import measure_review_scopes
    proposal = json.loads(read_bounded(proposal_path.absolute()), object_pairs_hook=unique_fields)
    require(proposal['schema']=='eveos.dex.review-scope-proposal.v1' and
            (proposal['commit'],proposal['tree'],proposal['ledgerSha256'])==(ledger['commit'],ledger['tree'],ledger_hash),
            'Scorecard proposal is stale or for a different ledger')
    records = {row['id']:row for row in ledger['records'] if row['state']=='active'}
    exact = {entry.path:dict(mode=entry.mode,oid=entry.oid) for entry in entries}
    indexed = {}
    for offset in range(0,len(proposal['scopes']),64):
        chunk = dict(proposal,scopes=proposal['scopes'][offset:offset+64])
        measured = measure_review_scopes(repo,entries,ledger,chunk,parser)
        checked = index_scopes(chunk,records,exact,measured)
        require(not checked.keys() & indexed.keys(), 'Duplicate scope across scorecard batches')
        for key, row in checked.items():
            population = dict(unit=row['unit'],eligible=len(row['units']))
            if row.get('basis') is not None:
                measurement = measured[key[0]]['measurement']
                unreachable = len(measurement['witnesses'])
                population.update(directUnreachabilityWitnesses=unreachable,
                                  unresolvedReachability=len(row['units'])-unreachable)
            indexed[key] = population
    return indexed

def fixture_observations(repo, ledger, binding):
    if binding is None:
        return {}, None
    path, expected = binding
    raw = read_bounded(path.absolute())
    require(sha(raw)==expected, 'Fixture receipt pin mismatch')
    receipt = json.loads(raw,object_pairs_hook=unique_fields)
    commit, tree = ledger['commit'], ledger['tree']
    require(receipt.get('schema')==1 and receipt.get('status')=='PASS' and receipt.get('sourceUnchanged') is True
            and receipt.get('source')==dict(commit=commit,tree=tree), 'Fixture evidence is stale or not qualified')
    catalog_raw = git(repo,'show',commit+':tools/fixtures/catalog.json')
    require(sha(catalog_raw)==receipt.get('catalogSha256'), 'Fixture catalog identity mismatch')
    catalog = json.loads(catalog_raw,object_pairs_hook=unique_fields)
    definitions = {item['id']:item for item in catalog['fixtures']}
    require(len(definitions)==len(catalog['fixtures']) and isinstance(receipt['results'],dict)
            and receipt['results'].keys()<=definitions.keys(), 'Unknown fixture in scorecard receipt')
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'fixtures/storage'))
    try:
        from eveos_storage_fixture_inputs import bind_browser_inputs
    finally:
        sys.path.pop(0)
    from browser_execution_evidence import (fixture_intake_identity, named_outcomes,
                                            native_initial_script_responses, native_request_containment)
    from cohort_populations import BROWSER_CONTRACTS
    registry = None
    rows, findings = defaultdict(list), []
    for name, result in sorted(receipt['results'].items()):
        definition = definitions[name]
        if definition['adapter']!='browser':
            continue
        binding = bind_browser_inputs(repo,commit,definition['lane'],git)
        environment = result.get('environment')
        require(result.get('status')=='PASS' and result.get('observations')==definition['expected']
                and result.get('directInputs')==binding and isinstance(environment,dict)
                and all(isinstance(environment.get(key),str) and environment[key] for key in
                        ('python','platform','node','playwright','chromium')),
                'Fixture direct inputs or observations differ: '+name)
        observation = dict(fixture=name,observations=result['observations'],inputSha256=binding['sha256'],
                           closure=binding['closure'],receiptSha256=expected)
        named = {}
        report_pin = result.get('browserReportSha256',result.get('executionReportSha256'))
        if 'browserReportSha256' in result or 'executionReportSha256' in result:
            require(result.get('executionReportSha256',report_pin)==report_pin,
                    'Browser detail and execution report pins differ: '+name)
            receipt_root=path.absolute().parent
            report=receipt_root/name/(definition['lane']+'-browser.json')
            require(report.parent.parent==receipt_root and report.resolve()==report,
                    'Browser detail path must not redirect: '+name)
            if report.exists():
                raw_report=read_bounded(report)
                require(sha(raw_report)==report_pin,'Browser detail report pin mismatch: '+name)
                observation['browserReportSha256']=report_pin
                if registry is None:
                    registry = json.loads(git(repo,'show',commit+':'+BROWSER_CONTRACTS),object_pairs_hook=unique_fields)
                named['namedBrowserOutcomes'] = named_outcomes(raw_report,definition['lane'],
                    registry[definition['lane']],definition['expected'],
                    containment=lambda receipt: native_request_containment(repo,binding,receipt),
                    initial_responses=(lambda receipt: native_initial_script_responses(repo,binding,receipt))
                    if definition['lane']=='selection-native' else None)
            else:
                observation['browserDetail']='DETAIL_NOT_AVAILABLE'
        findings.append(dict(observation,environment=environment,directInputCount=len(binding['entries']),**named))
        for entry in binding['entries']:
            rows[entry['path']].append(observation)
    require(findings, 'Receipt has no measured browser fixture')
    return rows,dict(receiptSha256=expected,fixturePassCount=len(findings),boundCells=len(rows),fixtures=findings,
                     interpretation=fixture_intake_identity(repo,commit))
def render(ledger, graph, contexts, structure, documents, fixture_links,
           proposed, reviewed, candidates, roles, prior=None, impacts=None):
    incoming = {row['id']:row for row in prior['records']} if prior else {}
    impacted = {row['id']:row['reasons'] for row in impacts['candidates']} if impacts else {}
    _, memberships, _, _ = context_index(contexts)
    nodes = {row['id']:row for row in graph['nodes']}
    by_id = {row['id']:row for row in candidates}
    registered = defaultdict(list)
    for role in roles:
        registered[role['targetId']].append(role['fingerprint'])
    systems = defaultdict(lambda:dict(activeCells=0,revisedCells=0,clauses=defaultdict(Counter),criticality=Counter()))
    rows = []
    for cell in sorted((r for r in ledger['records'] if r['state']=='active'), key=lambda row:row['id']):
        identity, path = cell['id'], cell['path']
        node, previous = nodes[identity], incoming.get(identity)
        candidate, role_ids = by_id[identity], registered.get(identity,[])
        independent = reviewed.get(identity)
        system = systems[node['subsystem']]
        system['activeCells'] += 1
        prior_revision = {key:previous[key] for key in ('path','oid','mode','state')} if previous else None
        changed = previous is not None and (previous['oid'],previous['mode'],previous['path'])!=(cell['oid'],cell['mode'],path)
        system['revisedCells'] += changed
        criticality = independent['criticality'] if independent else 'unreviewed'
        system['criticality'][criticality] += 1
        clauses = {}
        for kind in sorted(CLAUSES):
            status = system['clauses'][kind]
            if not status:
                status.update({key:0 for key in SCOPE_COUNTERS})
            status['wholeClauseUnknown'] += 1
            clause = dict(wholeClause='UNKNOWN',denominator=None,score=None)
            measured = proposed.get((identity,kind))
            if measured:
                clause['proposedScope'] = measured
                status['proposedScopes'] += 1
            if kind=='documentation-vitality' and path in documents:
                witness = documents[path]
                clause['reproducibleObservation'] = dict(unit=witness['unit'],revision=witness['revision'],
                    eligible=len(witness['links']),failed=sum(link['result']=='FAIL' for link in witness['links']))
                fragments=Counter(link['fragmentStatus'] for link in witness['links'] if 'fragmentStatus' in link)
                if fragments:
                    clause['reproducibleObservation']['fragments']=dict(fragments)
                reference=Counter(link['referenceFragmentStatus'] for link in witness['links']
                                  if 'referenceFragmentStatus' in link)
                if reference:
                    clause['reproducibleObservation']['referenceFragments']=dict(reference)
                if 'referenceLinks' in witness:
                    clause['reproducibleObservation']['renderedFileLinks']=dict(
                        Counter(link['result'] for link in witness['referenceLinks']))
            if kind=='test-vitality' and path in fixture_links:
                clause['producerFixtureObservations'] = fixture_links[path]
            if kind=='dead-file' and role_ids:
                clause['registeredCommandRoles'] = role_ids
            if kind=='structural-hygiene' and path in structure:
                observation = structure[path]
                clause['reproducibleObservation'] = observation
                status['policy'+observation['result'].capitalize()] += 1
            if independent:
                assessment = independent['clauses'][kind]
                if assessment['coverage']!='UNSCOPED':
                    clause['independentScope'] = assessment
                    status['declaredApplicability'] += 1
                    if assessment['coverage']!='UNREVIEWED':
                        status['independentlyReviewedScopes'] += 1
                        status['declaredScope'+assessment['coverage'].title().replace('_','')] += 1
                        observed=assessment.get('observed',0)
                        numerator=assessment.get('numerator',0)
                        passed=observed-numerator if assessment.get('metric')=='burden' else numerator
                        status.update(passUnits=passed,failUnits=observed-passed,unresolvedUnits=assessment.get('unknown',0))
            clauses[kind] = clause
        rows.append(dict(id=identity,path=path,revision=cell['oid'],mode=cell['mode'],born=cell['born'],
            parents=cell.get('parents',[]),previous=prior_revision,revisionChanged=changed,category=node['category'],
            subsystem=node['subsystem'],criticality=criticality,coverage=node['coverage'],
            functionalMemberships=len(memberships[identity]),candidateImpactReasons=impacted.get(identity,[]),
            relationshipObservations=candidate['observations'],relationshipReviewFlags=candidate['reviewFlags'],
            historicalEvidence='STALE_SNAPSHOT_BOUND' if prior else 'NOT_SUPPLIED',clauses=clauses,qualification='HELD'))

    aggregate = defaultdict(Counter)
    for system in systems.values():
        for clause, counts in system['clauses'].items():
            aggregate[clause].update(counts)
    return rows, dict(schema=SCHEMA,commit=ledger['commit'],tree=ledger['tree'],activeCells=len(rows),
        draftIdentities=len(ledger['records']),clauseObligations=len(rows)*len(CLAUSES),clauses=aggregate,
        subsystems=dict(systems),historicalSnapshotEvidence='STALE_ALL' if prior else 'NOT_SUPPLIED',
        completeWholeClauses=0,completeCells=0,genesis='HELD',lifecycle='HELD',
        graph=dict(candidateEdges=len(graph['edges']),contexts=len(contexts['contexts']),
                   multiContextCells=sum(len(values)>1 for values in memberships.values()),
                   candidateImpacts=len(impacted),semanticCompleteness='UNPROVEN'))
def admitted_cohorts(repo, commit, ledger, parser, bindings, trust):
    from admission_registry import verify_registration
    from cohort_admission import admit, read_json
    recorded, receipts = {}, []
    for binding in bindings:
        *inputs, receipt, digest = binding
        exported=read_json(receipt.absolute(),digest)
        result=admit(repo,commit,ledger,*inputs,flow_parser=parser)
        verify_registration(result,exported,trust)
        for cell in result['cells']:
            require(cell['id'] not in recorded, 'Cell occurs in more than one admitted cohort')
            recorded[cell['id']] = (cell,digest)
        receipts.append(digest)
    return recorded,receipts
def apply_admissions(rows, summary, admitted, receipts):
    summary['admissionReceipts'] = receipts
    for row in rows:
        if row['id'] not in admitted:
            continue
        cell,digest = admitted[row['id']]
        require((cell['path'],cell['revision'],cell['mode'])==(row['path'],row['revision'],row['mode'])
                 and cell['wholeClauses'].keys()==CLAUSES, 'Admission covers a different revision or clause inventory')
        row.update(qualification=cell['status'], admissionSha256=digest)
        summary['completeCells'] += 1
        subsystem = summary['subsystems'][row['subsystem']]
        subsystem['independentlyAdmittedCells'] = subsystem.get('independentlyAdmittedCells',0)+1
        for kind,coverage in cell['wholeClauses'].items():
            row['clauses'][kind]['wholeClause'] = coverage
            summary['completeWholeClauses'] += 1
            for counts in (summary['clauses'][kind],subsystem['clauses'][kind]):
                counts['wholeClauseUnknown'] -= 1
                counts['independentlyAdmittedWholeClauses'] += 1
def run(repo, ref, ledger_path, out, *, prior_path=None, proposal_path=None, parser=None, review_binding=None, additional_review_bindings=(),
        fixture_binding=None, cohort_bindings=(), admission_bindings=(), advisory=False, runtime_paths=(), qualification=None,
        qualification_runs=(), admission_trust=None, markdown_reference_pwsh=None, responsibility_binding=None,
        prior_replay=(), prior_merge=None, prior_scorecard_binding=None):
    out = out.resolve()
    require(not out.is_relative_to(repo.resolve()), 'Scorecard output must be outside the checkout')
    require(not admission_bindings or admission_trust is not None,
            'Scorecard admission requires an externally pinned signed registry')
    if cohort_bindings:
        from cohort_packet import CohortSource, verified_packet
        cohort_source = CohortSource(repo,ref,ledger_path)
        ledger, entries, ledger_hash = cohort_source.ledger,cohort_source.entries,cohort_source.digest
    else:
        ledger, entries, ledger_hash = exact_ledger(repo,ref,ledger_path)
    prior = None
    require(not (prior_replay or prior_merge) or prior_path is not None,'Scorecard lifecycle replay requires a prior ledger')
    require(not (prior_replay and prior_merge),'Choose only one scorecard lifecycle comparison')
    require(not prior_scorecard_binding or (prior_path is not None and advisory),
            'Historical cohort hints require advisory mode and an exact prior ledger')
    if prior_path is not None:
        prior, _, prior_hash = exact_ledger(repo,None,prior_path)
        require(prior['commit']!=ledger['commit'], 'Prior ledger has the same snapshot')
        git(repo,'merge-base','--is-ancestor',prior['commit'],ledger['commit'])
    require(advisory or not (runtime_paths or qualification or qualification_runs),
            'Qualification receipts for the scorecard require advisory populations')
    if advisory:
        from advisory import METHODS, receipt_ids
        from advisory_source import SourceInventory
        from cohort_populations import PopulationEvaluatorUnavailable, bind_evaluator
        from snapshot import bind_evaluator_blobs
        from runtime_statement_evidence import read_receipts
        receipts=read_receipts(runtime_paths)
        bind_evaluator_blobs(repo,entries,('tools/dex/'+name for name in METHODS),
                             bind=bind_evaluator,required_error=PopulationEvaluatorUnavailable)
        with SourceInventory(parser,receipt_ids(receipts)) as source:
            graph,assets=build_enriched(repo,ledger,observe=source.observe)
    else:
        graph,assets=build_enriched(repo,ledger)
    context = build_contexts(graph)
    impacts=predecessor=None
    if prior:
        if prior_scorecard_binding:
            from advisory import predecessor_view
            predecessor=predecessor_view(repo,prior,prior_hash,*prior_scorecard_binding)
        graphs=(predecessor.graph if predecessor else build_enriched(repo,prior)[0],graph)
        if prior_merge:
            from ledger_branch_replay import scorecard_merge_impact
            impacts=scorecard_merge_impact(repo,prior_merge,prior_path,prior_hash,ledger_hash,graphs)
        elif prior_replay:
            from invalidation import plan_linear_history
            impacts=plan_linear_history(repo,prior_path,prior_hash,ledger_path,ledger_hash,prior_replay,_graphs=graphs)
        else:
            impacts=plan(*graphs)
    proposed = proposed_scopes(repo,entries,ledger,ledger_hash,proposal_path,parser)
    reviewed, authority = independent_scopes(repo,entries,ledger,ledger_hash,review_binding,parser,
                                             additional=additional_review_bindings)
    candidates, queues, _ = assess_candidates(graph,context,assets,analyzer=graph['analyzerIdentity'])
    queues.update(independent_adverse_work_queue(reviewed))
    incomplete=sorted(cid for cid,row in reviewed.items()
                      if any(c.get('coverage')=='INCOMPLETE' for c in row['clauses'].values()))
    if incomplete:
        queues['independently-reviewed-incomplete-scopes']=incomplete
    roles, role_stats = command_roles(repo,entries,graph)
    if predecessor is not None:
        from advisory_source import include_written_delegation_impact
        from invalidation import cohort_lifecycle_events
        events=cohort_lifecycle_events(impacts,prior_hash,ledger_hash)
        impacts=include_written_delegation_impact(impacts,predecessor,graph,roles,lifecycle=events)
    retained = {role['targetId'] for role in roles}
    missing = set(queues.get('no-detected-functional-connection',[]))
    reference = None
    if markdown_reference_pwsh is not None:
        from markdown_renderer import bind_reference
        reference = bind_reference(repo,entries,markdown_reference_pwsh)
    scans = {}
    documents, document_counts = documentation_observations(repo,entries,reference=reference,scans=scans)
    fixture_links, fixture_report = fixture_observations(repo,ledger,fixture_binding)
    rows, summary = render(ledger,graph,context,structural_observations(repo,entries),documents,
                           fixture_links,proposed,reviewed,candidates,roles,prior,impacts)
    for row in rows:
        if state := scans.get(row['path']):
            row['clauses']['documentation-vitality']['literalDestinationScan'] = dict(
                state=state,eligible=len(documents.get(row['path'],{}).get('links',())) if state in ('MEASURED','EMPTY') else None)
    if admission_bindings:
        admitted,receipts = admitted_cohorts(repo,ledger['commit'],ledger_path,parser,admission_bindings,admission_trust)
        apply_admissions(rows,summary,admitted,receipts)
    missing_signed=summary['activeCells']-summary['completeCells']
    missing_clauses=summary['clauseObligations']-summary['completeWholeClauses']
    unclassified=sum(row['category']=='unclassified' for row in rows)
    summary['signedAdmissionCoverage']=dict(complete=bool(rows) and not (missing_signed or missing_clauses or unclassified),
        activeCells=summary['activeCells'],signedCells=summary['completeCells'],missingSignedCells=missing_signed,
        missingWholeClauses=missing_clauses,unclassifiedCells=unclassified)
    if cohort_bindings:
        from advisory import cohort_reassessment_inputs
        recorded, reassessment = {}, {}
        cohort_summaries = {}
        for directory,digest in cohort_bindings:
            packet,scope,execution,held = verified_packet(*cohort_source.arguments,directory,digest,
                flow_parser=parser,source=cohort_source,include_execution=True,include_held_inputs=True)
            reassessment.update(cohort_reassessment_inputs(packet,scope,execution,held))
            require(packet['cohort'] not in cohort_summaries,'Duplicate producer cohort')
            cohort_summaries[packet['cohort']] = digest
            for item in packet['cells']:
                require(item['id'] not in recorded,'Cell occurs in more than one producer cohort')
                recorded[item['id']] = item
        measures = defaultdict(Counter)
        for row in rows:
            if row['id'] not in recorded:
                continue
            item = recorded[row['id']]
            for kind,clause in item['clauses'].items():
                state = clause['disposition']
                row['clauses'][kind]['producerCohort'] = dict(assessmentId=clause['assessmentId'],
                    applicability=clause['applicability'],eligible=len(clause['units']),disposition=state,
                    reassessmentInputs=reassessment.get((row['id'],kind)))
                if 'populationMethod' in clause:
                    row['clauses'][kind]['producerCohort'].update(method=clause['populationMethod'],
                        populationEstablished='populationHold' not in clause and clause['applicability']!='undetermined',
                        observedUnits=sum(obs['result']!='UNKNOWN' for obs in clause['observations'].values()),
                        runtimeObservedUnits=sum(bool(obs.get('runtimeWitnesses')) for obs in clause['observations'].values()))
                measures[kind][state] += 1
                counters = summary['subsystems'][row['subsystem']]['clauses'][kind]
                counters['producerCohort'+state] += 1
        summary['producerCohorts'] = dict(packets=cohort_summaries,cells=len(recorded),clauses=measures,
            runtimeObservedUnits=sum(bool(obs.get('runtimeWitnesses')) for item in recorded.values()
                for clause in item['clauses'].values() for obs in clause['observations'].values()),
            cellsWithCompleteProducerAssessments=sum(all(clause['disposition']!='UNRESOLVED' for clause in item['clauses'].values())
                                    for item in recorded.values()),
            cellsReadyForReview=sum(all(clause['disposition']=='READY_FOR_REVIEW' for clause in item['clauses'].values())
                                    for item in recorded.values()))
    extra_artifacts={}
    if advisory:
        from advisory import attach, inherit_historical_cohorts
        summary['historicalCohortContinuity']=inherit_historical_cohorts(
            predecessor,prior_hash if prior is not None else None,rows,impacts,ledger_hash)
        reviews=summary['historicalCohortContinuity'].get('independentReviewContinuity',{})
        if reviews.get('reassessmentCandidates'):
            queues['historical-independent-reassessment']=reviews['reassessmentCandidates']
        qualifications=(*([qualification] if qualification else []),*qualification_runs)
        summary['advisory'],candidate_data=attach(repo,entries,ledger,ledger_hash,rows,graph,context,roles,source,receipts,qualifications)
        extra_artifacts['advisory-candidates.json']=canonical(candidate_data)
    from interconnectivity import attach_fixture_participation, registered_fixture_participation
    attach_fixture_participation(context,rows,registered_fixture_participation(repo,entries))
    if responsibility_binding:
        from interconnectivity import attach_source_responsibilities
        summary['sourceResponsibilities'] = attach_source_responsibilities(repo,context,rows,responsibility_binding,graph['edges'],roles)
    raw = b''.join(canonical(row) for row in rows)
    artifacts = {'graph.json':canonical(graph),'contexts.json':canonical(context),'asset-evidence.json':canonical(assets),
                 'registered-roles.json':canonical(roles),'relationship-review-queues.json':canonical(queues),
                 'documentation-file-links.json':canonical(documents),'cell-scorecard.jsonl':raw,**extra_artifacts}
    if impacts is not None:
        artifacts['impact.json'] = canonical(dict(impacts, predecessorAnalyzerEvidence='PINNED_PREDECESSOR_GRAPH' if predecessor else 'HISTORICAL_ANALYZER_UNVERIFIED'))
    summary.update(ledgerSha256=ledger_hash, independentAuthority=authority,
                   graphSha256=sha(artifacts['graph.json']),cellRowsSha256=sha(raw),
                   artifactHashes={name:sha(data) for name,data in artifacts.items()},
                   commandRoleStats=role_stats,registeredTargetCells=len(retained),documentationFileLinks=document_counts,producerFixtureEvidence=fixture_report,
                   cellsWithMissingGraphConnectionsAndRegisteredCommands=len(missing & retained),
                   relationshipReviewCounts={name:len(ids) for name,ids in queues.items()})
    out.mkdir(parents=True,exist_ok=False)
    for name,data in artifacts.items():
        (out/name).write_bytes(data)
    (out/'summary.json').write_bytes(canonical(summary))
    print(f"DEX_SCORECARD cells={len(rows)} obligations={summary['clauseObligations']} completeCells={summary['completeCells']}")
    return summary
