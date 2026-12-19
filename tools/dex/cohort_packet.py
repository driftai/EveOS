"""Prepare and verify exact DEX cohort evidence without issuing authority."""
import json
from collections import Counter
from functools import cached_property, lru_cache
from pathlib import PurePosixPath
from review_pack import publish_packet
from cell_review import ARTIFACT_NAME, CLAUSES, CRITICALITY, HEX, MAX_REVIEW_BYTES, canonical, read_bounded, require, sha, unique_fields
from cell_review_policy import HARD_FINDINGS, ROUTE_DATA_EXCLUSION, excludes_executable_scope, documentation_corpus_status, read_json, file_use_applicability
from qualification_evidence import ADAPTER, SENSITIVITY_ARTIFACT, SENSITIVITY_PIN, condition_producer_fixtures, condition_producer_sensitivity, verify_cohort_sensitivity
from scorecard import exact_ledger
from snapshot import git, snapshot
SCHEMA = 'eveos.dex.cohort-packet.v1'
PLAN = 'eveos.dex.cohort-plan.v1'
ROLE_PLAN = 'eveos.dex.cohort-plan.v2'
ROLE_PACKET = 'eveos.dex.cohort-packet.v2'
RELEASE_MANIFEST = 'tools/qualification/eveos_qualification_manifest.v3.json'
ROLE_EVIDENCE_LIMIT = 64
POLICY = ('tools/dex/cohort_packet.py','tools/dex/cohort_admission.py',
          'tools/dex/cell_review.py','tools/dex/cell_review_policy.py')
PURPOSES = {
    'dead-file': ('role','consumers'),
    'dead-code': ('execution','unreachable-paths'),
    'documentation-vitality': ('discovery','accuracy'),
    'structural-hygiene': ('size-policy','responsibility'),
    'test-vitality': ('positive-controls','negative-controls'),
    'dup-code': ('same-role-peers','extraction-impact'),
    'outdated-code': ('current-contract','superseded-paths'),
    'categorization': ('artifact-kind','owner-and-contexts'),
    'fragmentation': ('responsibility-boundary','indirection-cost'),
    'contract-divergence': ('public-boundary','dependent-behavior'),
}
assert PURPOSES.keys() == CLAUSES
def load(path):
    return json.loads(read_bounded(path.absolute()),object_pairs_hook=unique_fields)
def text(value):
    return isinstance(value,str) and 8<=len(value.strip())<=2400
def qualified_release(raw, commit, tree, manifest):
    receipt=json.loads(raw,object_pairs_hook=unique_fields)
    source,gates=receipt.get('inputSourceMaterial',{}),receipt.get('gates',[])
    required={row['id']:row.get('dependsOn',[]) for row in manifest['gates']}
    position,n={row['gate']:i for i,row in enumerate(gates)},len(required)
    counts=tuple(receipt.get(key) for key in ('expectedGates','observedGates','executedChecks','reusedChecks'))
    require(manifest.get('schema')=='eveos.qualification-manifest.v3' and position.keys()==required.keys()
            and n>0 and len(gates)==n==len(manifest['gates']) and all(type(c) is int for c in counts) and counts==(n,n,n,0)
            and receipt.get('coverageManifestIdentity')==sha(canonical(manifest).rstrip(b'\n'))
            and receipt.get('schema')=='eveos.timed-qualification.v3' and receipt.get('profile') in ('verify','release')
            and receipt.get('qualificationScope')=='full-release' and receipt.get('releaseEligible') is True
            and receipt.get('status')=='PASS' and receipt.get('dependencyClosureComplete') is True and receipt.get('skippedChecks')==[]
            and receipt.get('inputSourceStable') is True and tuple(source.get(k) for k in ('head','tree','status','workingChanges'))==(commit,tree,[],{})
            and all(row['status']=='PASS' and row.get('execution')=='executed' and type(row.get('exitCode')) is int and row['exitCode']==0
                    and isinstance(row.get('dependencies'),list) and row['dependencies']==required[row['gate']]
                    and all(position.get(dep,n)<position[row['gate']] for dep in row['dependencies']) for row in gates),
            'Release evidence is not fresh, complete and bound to the cohort source')
    return list(position)
class CohortSource:
    """Share one verified immutable snapshot between packets in a batch run."""
    def __init__(self, repo, ref, ledger_path):
        self.arguments = (repo.resolve(),ref,ledger_path.resolve())
        self.ledger,self.entries,self.digest = exact_ledger(repo,ref,ledger_path)
        self.by_path = {row['path']:row for row in self.ledger['records'] if row['state']=='active'}
        self.exact = {e.path:dict(mode=e.mode,oid=e.oid) for e in self.entries}
        self._policies = set()
        self._release = None

    def verify_policy(self, name):
        from cohort_populations import require_evaluator
        if name not in self._policies:
            require_evaluator(self.arguments[0],self.exact,name)
            self._policies.add(name)

    def release_gates(self, raw):
        if self._release is None or raw!=self._release[0]:
            commit,tree = self.ledger['commit'],self.ledger['tree']
            manifest = json.loads(git(self.arguments[0],'show',f'{commit}:{RELEASE_MANIFEST}'),
                                  object_pairs_hook=unique_fields)
            self._release = (raw,qualified_release(raw,commit,tree,manifest))
        return self._release[1]

    @cached_property
    def asset_inventory(self):
        from manifest_observations import POLICY, inventory
        self.verify_policy(POLICY)
        return inventory(self.arguments[0],self.entries,self.exact,include_boot=True)

    @property
    def asset_manifest(self):
        return self.asset_inventory[0]
def packet_for(repo, ref, ledger_path, plan, release_raw=None, *, flow_parser=None, execution=(), source=None, sensitivity=None, held_inputs=None):
    require(isinstance(plan,dict), 'Cohort plan must be a JSON object')
    source = source or CohortSource(repo,ref,ledger_path)
    require(source.arguments==(repo.resolve(),ref,ledger_path.resolve()),'Cohort snapshot inputs differ')
    ledger, entries, ledger_digest = source.ledger,source.entries,source.digest
    commit, tree = ledger['commit'], ledger['tree']
    by_path, exact = source.by_path,source.exact
    version = plan.get('schema')
    require(version in (PLAN,ROLE_PLAN) and ARTIFACT_NAME.fullmatch(plan.get('producer',''))
            and ARTIFACT_NAME.fullmatch(plan.get('cohort','')), 'Invalid cohort plan identity')
    require(all(path in exact for path in POLICY), 'Cohort policy missing from the exact tree')
    for name in POLICY[:2]:
        source.verify_policy(name)
    source_plan = plan['cells']
    require(isinstance(source_plan,list) and 0<len(source_plan)<=48, 'Cohort must contain 1 to 48 cells')
    require(all(isinstance(r,dict) and isinstance(r.get('path'),str) and isinstance(r.get('clauses'),dict)
                and all(isinstance(c,dict) for c in r['clauses'].values()) for r in source_plan), 'Cohort cells and clauses must be JSON objects with tracked paths')
    require(len({row['path'] for row in source_plan})==len(source_plan), 'Duplicate cohort path')
    require(all(row['path'] in by_path and set(row['clauses'])==CLAUSES for row in source_plan),
            'Every cell needs an active path and all ten clauses')
    populations, policy_paths, runtime = None, POLICY, {}
    if version == ROLE_PLAN:
        from cohort_populations import EXECUTED_FILE, POLICY as POPULATION_POLICY, Populations, require_evaluator
        docs=[json.loads(raw,object_pairs_hook=unique_fields) for _,raw in execution]
        require(all(isinstance(d,dict) and isinstance(d.get('cells'),list) and 0<len(d['cells'])<=48 for d in docs),
                'Invalid runtime cell population')
        paths={r['path'] for d in docs for r in d['cells'] if isinstance(r,dict) and isinstance(r.get('path'),str)}
        populations = Populations(repo,entries,ledger,exact,by_path,source_plan,flow_parser,source=source,file_uses=paths)
        policy_paths += (POPULATION_POLICY,)
        if execution:
            from runtime_statement_evidence import COLLECTOR, verify_receipts
            require_evaluator(repo,exact,COLLECTOR)
            qualified=[doc for doc in docs if doc['fixture'].startswith('qualification:')]
            if qualified:
                from qualification_evidence import catalog, parse_report, verify_origin
                require_evaluator(repo,exact,ADAPTER)
                require(release_raw is not None,'Qualification execution requires the cohort release report')
                gate_data=parse_report(repo,ledger,release_raw,release_only=True)
                evidence_policies=catalog(repo,commit)
                for doc in qualified:
                    require(doc['qualificationReportSha256']==sha(release_raw),'Cohort statement capture belongs to another run')
                    verify_origin(doc,gate_data,evidence_policies)
                policy_paths += (ADAPTER,)
            runtime = verify_receipts(repo,entries,ledger,ledger_digest,populations.measured,execution)
            policy_paths += (COLLECTOR,)
    else:
        require(not execution,'Runtime observations need a role-specific cohort plan')
    gate_names = source.release_gates(release_raw) if release_raw is not None else []
    scope_rows, cells = [], []
    for item in sorted(source_plan,key=lambda row:row['path']):
        path, criticality, declared = item['path'], item['criticality'], item['clauses']
        require(path in by_path and exact[path]['mode'] in ('100644','100755')
                and criticality in CRITICALITY and text(item.get('role')),
                'Cohort cell lacks a supported tracked object, role or criticality')
        cell = by_path[path]
        clauses = {}
        for kind, proposed in sorted(declared.items()):
            population = populations.build(path,cell['id'],kind,proposed,PURPOSES[kind]) if populations else None
            file_use = bool(population and population['unit']==EXECUTED_FILE)
            if file_use:
                require(not proposed.get('observations'),'Registered file use requires a verified native witness')
            executed = runtime.get(cell['id']) if population and (population.get('basis') or file_use) else None
            if executed and file_use:
                population['observations']['registered-file-use'] = dict(result='PASS',
                    reason='Exact statement entry in a verified registered fixture establishes active use.',
                    runtimeWitnesses=[witness for witnesses in executed.values() for witness in witnesses][:8])
            elif executed:
                for key,witnesses in executed.items():
                    population['observations'][key] = dict(result='PASS',
                        reason='Exact fixture execution reached the statement site.',
                        runtimeWitnesses=witnesses)
            units, observed = proposed.get('units'), proposed.get('observations')
            applicable = proposed.get('applicability')
            if population is not None:
                proposed = bind_population(proposed,population)
                units = proposed['units']
                require(applicable in ('eligible','not-applicable','undetermined'), 'Invalid producer applicability')
            proposed,bounded = condition_producer_sensitivity(path,kind,proposed,plan.get(SENSITIVITY_PIN))
            proposed,fixture_inputs = condition_producer_fixtures(source,path,kind,proposed,release_raw)
            observed = proposed.get('observations')
            require(isinstance(units,list) and len(units)<=(4096 if populations else 256)
                    and all(isinstance(unit,str) and ARTIFACT_NAME.fullmatch(unit) for unit in units)
                    and len(set(units))==len(units) and text(proposed.get('denominator'))
                    and text(proposed.get('counterevidence')) and isinstance(observed,dict)
                    and observed.keys()==set(units), 'Incomplete producer denominator or rationale')
            if applicable=='eligible':
                if populations is None:
                    require(set(PURPOSES[kind])<=set(units),'Required clause criteria omitted')
            elif applicable=='not-applicable' or populations is None:
                reason = proposed.get('reason')
                require(applicable=='not-applicable' and kind=='dead-code' and not units
                        and (reason!=ROUTE_DATA_EXCLUSION or population is not None)
                        and excludes_executable_scope(path,cell['mode'],reason,exact),
                        'Unsupported cohort exclusion')
            sources = proposed.get('evidence')
            require(isinstance(sources,list) and 0<len(sources)<=(ROLE_EVIDENCE_LIMIT if populations else 32) and len(set(sources))==len(sources)
                    and all(anchor in exact and exact[anchor]['mode'] in ('100644','100755') for anchor in sources),
                    'Cohort evidence must reference exact tracked regular files')
            gates = proposed.get('releaseGates',[])
            require(isinstance(gates,list) and len(set(gates))==len(gates),'Invalid test evidence references')
            for unit, observation in observed.items():
                require(observation.get('result') in ('PASS','FAIL','UNKNOWN') and text(observation.get('reason')),
                        'Missing unit finding or rationale')
            hard = proposed.get('disqualifying',{})
            require(isinstance(hard,dict) and set(hard.values())<=HARD_FINDINGS
                    and all(observed.get(unit,{}).get('result')=='FAIL' for unit in hard),
                    'Invalid producer disqualifying finding')
            method = population['unit'] if population else 'cohort-criteria'
            extra = (population['dependencies'] if population else ())
            scope = dict(id=cell['id'],kind=kind,applicability=applicable,units=units,
                         unit=method,analyzer=POLICY[0],
                         dependencies={anchor:exact[anchor] for anchor in sorted({*policy_paths,path,*sources,*extra,*fixture_inputs})})
            if 'documentationCorpus' in proposed:
                scope['documentationCorpus']=proposed['documentationCorpus']
                require(kind=='documentation-vitality' and documentation_corpus_status(scope['documentationCorpus'],exact)['state']=='MATCH',
                        'Documentation corpus requires exact current binding')
            if bounded:
                source.verify_policy(ADAPTER)
                scope['dependencies'][ADAPTER]=exact[ADAPTER]
                scope[SENSITIVITY_PIN]=plan[SENSITIVITY_PIN]
            if applicable=='not-applicable':
                scope['reason'] = proposed['reason']
            held = bool(population and ('populationHold' in population or applicable=='undetermined'))
            if population:
                scope['populationMethod'] = method
                for field in ('basis','absentPaths','semantics'):
                    if field in population:
                        scope[field] = population[field]
                if 'measurement' in population:
                    scope['populationEvidenceSha256'] = sha(canonical(population['measurement']))
                if executed:
                    scope['runtimeEvidenceSha256'] = sha(canonical(executed))
            if not held:
                scope_rows.append(scope)
            elif held_inputs is not None and any(obs['result']!='UNKNOWN' for obs in observed.values()):
                held_inputs[cell['id'],kind] = sorted(scope['dependencies'].keys()|set(scope.get('absentPaths',())))
            missing = sorted(set(gates)-set(gate_names))
            result = ('UNRESOLVED' if held or any(v['result']=='UNKNOWN' for v in observed.values()) or missing else
                      'FINDING' if hard or any(v['result']=='FAIL' for v in observed.values()) else 'READY_FOR_REVIEW')
            identity = sha(canonical(dict(scope=scope,assessment=proposed,commit=commit,ledgerSha256=ledger_digest)))
            clauses[kind] = dict(**proposed,assessmentId=identity,scopeFingerprint=sha(canonical(scope)),
                                 disposition=result,missingReleaseGates=missing)
            if population:
                assessment = clauses[kind]
                assessment.update(populationMethod=method, reviewCriteria=list(PURPOSES[kind]))
                for field in ('populationHold','semantics','measurement'):
                    if field in population:
                        assessment[field] = population[field]
        cells.append(dict(id=cell['id'],path=path,revision=cell['oid'],mode=cell['mode'],criticality=criticality,
                          role=item['role'],parents=cell.get('parents',[]),clauses=clauses))
    scope = dict(schema='eveos.dex.review-scope.v1',commit=commit,tree=tree,ledgerSha256=ledger_digest,scopes=scope_rows)
    totals = {kind:dict(Counter(cell['clauses'][kind]['disposition'] for cell in cells)) for kind in sorted(CLAUSES)}
    packet = dict(schema=ROLE_PACKET if populations else SCHEMA,cohort=plan['cohort'],producer=plan['producer'],commit=commit,tree=tree,
                  ledgerSha256=ledger_digest,scopeSha256=sha(canonical(scope)),planSha256=sha(canonical(plan)),
                  releaseSha256=sha(release_raw) if release_raw is not None else None,policy={p:exact[p] for p in policy_paths},
                  cells=cells,clauseCounts=totals,applicabilityCells=len(cells),
                  readyForReviewCells=sum(all(c['disposition']=='READY_FOR_REVIEW' for c in row['clauses'].values()) for row in cells),
                  admission='AWAITING_INDEPENDENT_REVIEW_AND_AUTHORITY',
                  cellsWithCompleteProducerAssessments=sum(all(c['disposition']!='UNRESOLVED' for c in row['clauses'].values()) for row in cells))
    if execution: packet['executionReceipts'] = [digest for digest,_ in execution]
    verify_cohort_sensitivity(repo,packet,scope,plan,sensitivity)
    return packet,scope


def bind_population(proposed, population):
    units = population['units']
    require('units' not in proposed or proposed['units']==units, 'Proposed units differ from the constructed population')
    observations = proposed.get('observations',{})
    require(isinstance(observations,dict) and observations.keys()<=set(units)
            and all(isinstance(row,dict) and 'runtimeWitnesses' not in row for row in observations.values()),
            'Observation is outside the constructed population or claims unverified runtime evidence')
    require(not (observations.keys() & set(population.get('nativeOnly',()))),
            'Closed semantic observations must come from the exact native evaluator')
    defaults = population['observations']
    findings = {key:row for key,row in defaults.items() if row['result']!='UNKNOWN'}
    require(all(key not in observations or observations[key].get('result')==row['result']
                for key,row in findings.items()), 'Producer contradicts native deterministic evidence')
    baseline = dict(result='UNKNOWN',reason='Contract subject requires an evidence-backed observation.')
    results = {key:observations.get(key,defaults.get(key,baseline)) for key in units}
    for key,row in defaults.items():
        if 'runtimeWitnesses' in row:
            results[key] = dict(results[key],runtimeWitnesses=row['runtimeWitnesses'])
    return dict(proposed,units=units,observations=results)

def external(out, repo):
    out = out.resolve()
    require(not out.is_relative_to(repo.resolve()),'Cohort output must be outside the checkout')
    return out

def prepare(repo, ref, ledger, plan, out, release, *, flow_parser=None, runtime_receipts=(), source=None, sensitivity_report=None):
    from runtime_statement_evidence import read_receipts
    plan_data = load(plan)
    raw = read_bounded(release.absolute()) if release is not None else None
    execution = read_receipts(runtime_receipts)
    proof=read_bounded(sensitivity_report.absolute()) if sensitivity_report is not None else None
    packet,scope = packet_for(repo,ref,ledger,plan_data,raw,flow_parser=flow_parser,execution=execution,source=source,sensitivity=proof)
    artifacts = {name:canonical(data) for name,data in [('packet.json',packet),('scope.json',scope),('plan.json',plan_data)]}
    require(all(len(value)<=MAX_REVIEW_BYTES for value in artifacts.values()), 'Split cohort to fit the verified evidence budget')
    if raw is not None:
        artifacts['release-report.json'] = raw
    if proof is not None: artifacts[SENSITIVITY_ARTIFACT]=proof
    artifacts.update({'execution/'+digest+'.json':data for digest,data in execution})
    publish_packet(external(out,repo),artifacts)
    return packet

def packet_receipts(directory, packet):
    from runtime_statement_evidence import read_receipts
    pins = packet.get('executionReceipts',[])
    require(isinstance(pins,list) and len(pins)<=64 and all(isinstance(p,str) and HEX.fullmatch(p) for p in pins),
            'Invalid execution receipt digest or inventory')
    return read_receipts([directory/'execution'/(pin+'.json') for pin in pins],pins)

def verified_packet(repo, ref, ledger, directory, digest, *, flow_parser=None, source=None, include_execution=False, include_plan=False, include_held_inputs=False):
    directory = directory.absolute()
    require(directory.resolve()==directory,'Cohort evidence directory must not redirect')
    packet = read_json(directory/'packet.json',digest)
    plan = read_json(directory/'plan.json',packet['planSha256'])
    raw = read_bounded(directory/'release-report.json') if packet['releaseSha256'] is not None else None
    require(raw is None or sha(raw)==packet['releaseSha256'],'Cohort release evidence digest mismatch')
    scope = read_json(directory/'scope.json',packet['scopeSha256'])
    execution = packet_receipts(directory,packet)
    proof=read_bounded(directory/SENSITIVITY_ARTIFACT) if SENSITIVITY_PIN in packet else None
    held_inputs = {} if include_held_inputs else None
    require(packet_for(repo,ref,ledger,plan,raw,flow_parser=flow_parser,execution=execution,source=source,sensitivity=proof,held_inputs=held_inputs)==(packet,scope),
            'Cohort source, evidence or assessment differs')
    return (packet,scope,*((execution,) if include_execution else ()),*((plan,) if include_plan else ()),*((held_inputs,) if include_held_inputs else ()))

def change_report(repo, target, packet, scope, *, execution=(), lifecycle_history=None):
    from invalidation import registered_route_continuity, runtime_receipt_dependencies, runtime_statement_continuity, markdown_applicability
    from catalog_observations import dependency_field_continuity
    from cell_review_policy import verified_presence_events
    commit,tree,entries = snapshot(repo,target)
    require(lifecycle_history is None or (lifecycle_history['baseLedgerSha256'],lifecycle_history['targetCommit'])
            == (packet['ledgerSha256'],commit),'Lifecycle replay does not bind this cohort comparison')
    require(commit!=packet['commit'],'Compare evidence against a different revision')
    git(repo,'merge-base','--is-ancestor',packet['commit'],commit)
    exact = {e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    runtime_inputs = runtime_receipt_dependencies(execution,exact,repo=repo,commit=commit)
    cells = {cell['id']:cell for cell in packet.get('cells',[])}
    @lru_cache(maxsize=1)
    def old_entries():
        return snapshot(repo,packet['commit'])[2]
    @lru_cache(maxsize=1)
    def old_objects():
        return {e.path:dict(mode=e.mode,oid=e.oid) for e in old_entries()}
    @lru_cache(maxsize=None)
    def guide_links(guide, historical=False):
        from documentation_observations import observations
        report,_ = observations(repo,old_entries() if historical else entries,selected={guide})
        return report.get(guide,{}).get('links',())
    boot_compare = None
    rows = []
    for row in scope['scopes']:
        changed = sorted({path for path,obj in row['dependencies'].items() if exact.get(path)!=obj}
                         | {path for path in row.get('absentPaths',[]) if path in exact})
        result = dict(id=row['id'],kind=row['kind'],changedDependencies=changed,
                      gitEvidence='CHANGED' if changed else 'EXACT_OBJECTS_REUSABLE',
                      semanticAssessment='STALE_CLOSURE_UNPROVEN')
        if 'documentationCorpus' in row: result['documentationDiscoveryContinuity']=documentation_corpus_status(row['documentationCorpus'],exact)
        cell = cells.get(row['id'],{})
        path = cell.get('path')
        if (path and row['kind']=='dead-code' and row['applicability']=='not-applicable'
                and row.get('reason')=='documentation-excluded-from-executable-scope'):
            continuity = markdown_applicability(repo,packet['commit'],commit,path,old_objects(),exact)
            unchanged = continuity['state']=='UNCHANGED_EXCLUSION_PREMISES'
            consumers = continuity.get('trackedLiteralConsumersAfter',{})
            collision = set(changed) & ({path}|consumers.keys())
            require(not unchanged or not collision,'Changed object inside the retained applicability premises')
            result['applicabilityContinuity'] = dict(continuity,
                originalScopeFingerprint=sha(canonical(row)),
                currentApplicability='NON_EXECUTABLE_WITHIN_TRACKED_LITERAL_SCOPE' if unchanged else 'REVIEW_REQUIRED',
                recheckedPremises=sorted({path}|consumers.keys()) if unchanged else [],
                changedOutsideRecheckedPremises=changed if unchanged else [],
                wholeAssessmentCarried=False)
        if (path and row['kind']=='dead-code' and row['applicability']=='not-applicable'
                and row.get('reason')==ROUTE_DATA_EXCLUSION):
            continuity = registered_route_continuity(path,row['dependencies'],exact)
            result['applicabilityContinuity'] = dict(continuity,originalScopeFingerprint=sha(canonical(row)),
                changedOutsideRecheckedPremises=sorted(set(changed)-set(continuity['recheckedPremises'])))
        clause = cell.get('clauses',{}).get(row['kind'],{})
        if row['kind']=='contract-divergence' and path=='tools/dex/qualification_observations.json' and changed:
            if field:=dependency_field_continuity(repo,path,clause,row['dependencies'],old_objects(),exact,lifecycle_history,row['id']):
                result['writtenCatalogFieldContinuity']=dict(field,originalScopeFingerprint=sha(canonical(row)))
        measurement = clause.get('measurement')
        if path and row['kind']=='documentation-vitality' and isinstance(measurement,dict) and isinstance(
                (boot:=measurement.get('currentWrittenBootGuide',measurement.get('writtenBootGuide'))),dict):
            from markdown_reference_evidence import boot_comparison_owner
            boot_compare=boot_compare or boot_comparison_owner(repo,entries,exact)
            result['writtenBootGuideContinuity']=boot_compare(path,boot,row,lifecycle_history)
        file_use=file_use_applicability(row,changed,lifecycle_history)
        if file_use is not None:
            result['registeredFileUseApplicability']=file_use
            presence=file_use['verifiedPresenceEvents']
        else:
            presence=verified_presence_events(row['dependencies'],lifecycle_history)
        introduced=(lifecycle_history or {}).get('introducedPaths',{})
        presence=presence+[dict(event,dependency=absent,premise='ABSENT_AT_BASELINE')
                           for absent in sorted(row.get('absentPaths',())) for event in introduced.get(absent,())]
        if presence:
            result['boundDependencyPresenceContinuity']=dict(state='CURRENT_APPLICABILITY_REVIEW_REQUIRED',
                events=presence,originalScopeFingerprint=sha(canonical(row)),
                targetLedgerSha256=lifecycle_history['targetLedgerSha256'],wholeAssessmentCarried=False)
        if row.get('runtimeEvidenceSha256') or any('runtimeWitnesses' in finding for finding in clause.get('observations',{}).values()):
            result['runtimeWitnessContinuity'] = runtime_statement_continuity(clause,runtime_inputs,old_objects(),exact,lifecycle_history)
        link_checks, unverified = [], None
        if path in exact and row['kind'] in ('categorization','documentation-vitality','dead-file') and exact[path] == row['dependencies'].get(path):
            for unit,subject in sorted(clause.get('subjects',{}).items()):
                guide = subject['path']
                if (not unit.startswith('documentation-entry-') or guide == path or guide not in changed
                        or guide not in row['dependencies'] or PurePosixPath(guide).suffix.lower() != '.md'
                        or clause.get('observations',{}).get(unit,{}).get('result') != 'PASS'):
                    continue
                if unverified is None:
                    from invalidation import unverified_markdown_link_evaluators
                    unverified = unverified_markdown_link_evaluators(repo,row['dependencies'],exact)
                if unverified:
                    link_checks.append(dict(unit=unit,guide=guide,destination=path,currentGuide=exact.get(guide),
                        currentLines=[],state='RECHECK_REQUIRED',changedOrUnverifiedEvaluators=unverified,
                        originalScopeFingerprint=sha(canonical(row)),wholeAssessmentCarried=False))
                    continue
                hits = lambda links: [hit['line'] for hit in links if hit['destination']==path
                                      and hit['result']=='PASS' and not hit.get('fragment')]
                if not hits(guide_links(guide,True)):
                    continue
                lines = hits(guide_links(guide))
                link_checks.append(dict(unit=unit,guide=guide,destination=path,currentGuide=exact.get(guide),
                    currentLines=lines,state='LINK_RECONFIRMED' if lines else 'RECHECK_REQUIRED',
                    originalScopeFingerprint=sha(canonical(row)),wholeAssessmentCarried=False))
        if link_checks:
            result['trackedMarkdownLinkContinuity'] = link_checks
        if row['kind']=='dup-code':
            from invalidation import closed_boolean_recheck
            proof_checks = []
            for unit,subject in sorted(clause.get('subjects',{}).items()):
                anchor, names = subject['path'],subject.get('closedBooleanPair')
                if not names or anchor not in changed or anchor not in row['dependencies']:
                    continue
                obj = exact.get(anchor,{})
                remapped = dict(unit=unit,path=anchor,currentObject=obj or None,wholeAssessmentCarried=False)
                remapped.update(closed_boolean_recheck(repo,obj,names,row['dependencies'],exact))
                proof_checks.append(remapped)
            if proof_checks:
                result['closedBooleanContinuity'] = proof_checks
        if clause.get('populationMethod') == 'registered-storage-browser-cases' and changed:
            from invalidation import browser_case_continuity
            result['registeredBrowserCaseContinuity'] = browser_case_continuity(
                repo,commit,path,clause['measurement'],row['dependencies'],exact)
        if clause.get('populationMethod') == 'storage-fixture-route-bindings' and changed:
            from invalidation import storage_route_continuity
            result['storageRouteBindingContinuity'] = storage_route_continuity(repo,clause['measurement'],row['dependencies'],exact)
        rows.append(result)
    return dict(base=packet['commit'],commit=commit,tree=tree,rows=rows,
                gitEvidenceReused=sum(not row['changedDependencies'] for row in rows),assessmentsReused=0)
