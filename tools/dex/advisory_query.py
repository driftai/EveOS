"""Query the exact native scorecard and its advisory observations."""
from collections import Counter, defaultdict
import json

from advisory_health import MEASURES, bounds, scope_bounds
from advisory_search import manifest_vm_use_continuity, rank, terms, written_dashboard_test_consumers
from cell_review import canonical, read_bounded, require, sha, unique_fields
from interconnectivity import compare_source_responsibilities, context_index, context_review, scoped_memberships
from invalidation import index, plan
from named_case_evidence import native_contract_changes
from snapshot import git, snapshot, review_spans, span_digest

MAX_SCORECARD_BYTES=96 * 1024 * 1024

class View:
    def verify_ledger(self,ledger,pin,label):
        active={(row['id'],row['path'],row['oid'],row['mode']) for row in ledger['records'] if row['state']=='active'}
        graph=self.graph['nodes']
        require(self.summary['ledgerSha256']==pin and len(graph)==len(active)==len(self.rows)
                and active=={tuple(row[key] for key in ('id','path','oid','mode')) for row in graph},
                label+' graph and exact draft ledger differ')
        require(active=={(row.get('id'),row.get('path'),row.get('revision'),row.get('mode'))
                         for row in self.rows.values()}, label+' scorecard rows and exact draft ledger differ')
        return active
    def __init__(self, repo, ref, directory, pin=None):
        self.repo=repo
        self.root=directory.absolute()
        raw=read_bounded(self.root/'summary.json')
        require(pin is None or sha(raw)==pin,'Advisory scorecard summary digest differs')
        self.summary=json.loads(raw,object_pairs_hook=unique_fields)
        require(self.summary.get('advisory',{}).get('schema')=='eveos.dex.advisory.v1','Scorecard has no advisory evidence')
        self.commit=git(repo,'rev-parse','--verify',ref+'^{commit}').decode().strip()
        self.tree=git(repo,'rev-parse',self.commit+'^{tree}').decode().strip()
        require((self.commit,self.tree)==(self.summary['commit'],self.summary['tree']),'Advisory scorecard is stale for this ref')
        self.scorecard_sha256=sha(raw)
        self.rows={}
        for line in self.artifact('cell-scorecard.jsonl').splitlines():
            row=json.loads(line,object_pairs_hook=unique_fields)
            require(row['id'] not in self.rows,'Duplicate advisory scorecard identity')
            self.rows[row['id']]=row
        self.paths={row['path']:cid for cid,row in self.rows.items()}
        require(len(self.rows)==len(self.paths)==self.summary['activeCells'],'Invalid advisory scorecard census')
        self.graph=json.loads(self.artifact('graph.json'),object_pairs_hook=unique_fields)
        require((self.graph['commit'],self.graph['tree'])==(self.commit,self.tree),'Advisory graph snapshot differs')
        self.nodes=index(self.graph)
        self.context_view=json.loads(self.artifact('contexts.json'),object_pairs_hook=unique_fields)
        require((self.context_view.get('commit'),self.context_view.get('tree'))==(self.commit,self.tree),
                'Advisory context snapshot differs')
        require(all(m['cell'] in self.rows and (m.get('via') is None or m['via'] in self.rows)
                    for m in self.context_view['memberships']), 'Advisory context membership references a foreign cell')
        self.contexts,self.memberships,effective,_=context_index(self.context_view)
        self.context_cells=scoped_memberships(self.context_view,self.contexts,effective)
        self.candidates=json.loads(self.artifact('advisory-candidates.json'),object_pairs_hook=unique_fields)
        self.incoming=defaultdict(list)
        self.outgoing=defaultdict(list)
        self.group_membership=defaultdict(list)
        self.storage_group_membership=defaultdict(set)
        for edge in self.graph['edges']:
            self.incoming[edge['target']].append(edge)
            self.outgoing[edge['source']].append(edge)
        for group in self.candidates['groups']:
            for cid in group['members']:
                self.group_membership[cid].append(group)
        for group in self.candidates.get('storageWriteGroups',[]):
            for site in group['sites']:
                self.storage_group_membership[site['cell']].add(group['id'])

    def artifact(self,name):
        path=self.root/name
        require(path.is_file() and path.resolve()==path,'Invalid native scorecard artifact path')
        with path.open('rb') as stream:
            raw=stream.read(MAX_SCORECARD_BYTES+1)
        require(len(raw)<=MAX_SCORECARD_BYTES and sha(raw)==self.summary['artifactHashes'][name],
                'Native advisory artifact digest or size differs: '+name)
        return raw

    def result(self, **fields):
        return dict(commit=self.commit,tree=self.tree,scorecardSha256=self.scorecard_sha256,
                    evidence='EXACT_SNAPSHOT_ADVISORY',**fields)

    def identify(self,key):
        cid=self.paths.get(key.replace('\\','/'),key)
        require(cid in self.rows,'Unknown advisory cell path or identity')
        return cid

    def locate(self,cid):
        row=self.rows[cid]
        return {field:row[field] for field in ('id','path','revision','subsystem','category')}

    def context_id(self,key):
        if key in self.contexts:
            return key
        found=[cid for cid,entry in self.contexts.items() if entry['label'].casefold()==key.casefold()]
        require(len(found)==1,'Use an exact context ID or unambiguous label')
        return found[0]

    def members(self,cid):
        return self.context_cells[cid]

    def search(self, query, *, prefix=None, context=None, limit=12):
        subset=self.members(self.context_id(context)) if context else self.rows
        return rank(self,query,subset,prefix,limit)

    def relationship_rows(self,cid,direction,limit):
        if direction=='consumer':
            edges,neighbor=self.incoming[cid],'source'
        else:
            edges,neighbor=self.outgoing[cid],'target'
        priorities=('js-module-candidate','python-import-candidate','global-function-call-candidate')
        order=lambda edge:(edge['kind'] not in priorities,self.rows[edge[neighbor]]['path'],edge['kind'])
        return [dict(**self.locate(edge[neighbor]),relationship=edge['kind']) for edge in sorted(edges,key=order)[:limit]]

    def applicability(self,cid):
        cell=self.rows[cid]
        anchored=self.context_view.get('sourceResponsibilityEvidence',{}).get('claims',[])
        return dict(registeredFixtureMounts=cell.get('registeredFixtureContexts',[]),
                    sourceResponsibilityProposals=[item for item in anchored
                        if item['cell']==cid and item['path']==cell['path'] and item['revision']==cell['revision']],
                    scope='REVIEW_INPUTS_ONLY_NOT_WHOLE_CLAUSE_APPLICABILITY')

    def file_use(self,cid,limit):
        from role_obligations import review_cell_file_use
        uses=review_cell_file_use(self,cid,limit)
        written=written_dashboard_test_consumers(self,cid,limit)
        if written: uses['writtenTestConsumers']=written
        return uses

    def operator_use(self,row,limit):
        from role_obligations import documented_operator_uses
        artifact='documentation-file-links.json'
        target=self._file_use_entries.get(row['path'])
        if (not target or target.mode not in ('100644','100755') or not target.path.endswith('.ps1')
                or artifact not in self.summary['artifactHashes']):
            return []
        require(target.oid==row['revision'],'Operator target differs from the scorecard revision')
        documents=json.loads(self.artifact(artifact),object_pairs_hook=unique_fields)
        reports=documented_operator_uses(self.repo,self._file_use_entries.values(),documents,selected=target.path)
        return reports.get(target.path,[])[:limit]

    def _review_entry(self,record):
        from awareness import review_entry
        if not hasattr(self,'_file_use_entries'):
            self._file_use_entries={e.path:e for e in snapshot(self.repo,self.commit)[2]}
        return review_entry(record,self._file_use_entries,self.nodes)

    def _source_span(self,site,cache):
        identity=site['cell']
        record=self.locate(identity)
        if identity not in cache:
            entry=self._review_entry(record)
            cache[identity]=git(self.repo,'cat-file','blob',entry.oid).splitlines(keepends=True)
        lines=cache[identity]
        start=site['line']
        end=site.get('endLine',start)
        return dict(record,line=start,endLine=end,spanSha256=span_digest(lines,start,end))

    def declaration_peer_review(self,cid,limit):
        """Group existing target evidence by declaration without transferring credit to owners."""
        from asset_discovery import declaration_members, declaration_gaps
        route=self.rows[cid]['advisory'].get('writtenLoaderRoute',{})
        if route.get('role')!='declaration':
            return None
        if not hasattr(self,'_declaration_members'):
            self._declaration_members=declaration_members(self.repo,self.rows,self.paths,getattr(self,'_file_use_entries',{}))
        if not self._declaration_members:
            return dict(state='ROUTE_BINDINGS_UNAVAILABLE',wholeClauseCarried=False)
        routes,members=self._declaration_members
        targets=members[cid]
        kinds=('exact-blob','exact-definition','binding-name-independent-definition')
        counts,groups,seen=Counter(),[],set()
        affected=set()
        def locate(key,group,contrast=None):
            target=routes[key]
            spans=[s for s in group.get('definitions',()) if s['cell']==key]
            preferred=next((s for s in spans if s.get('symbol') and s['symbol']!=contrast),None)
            return dict(self.locate(key),owner=target['owner'],ownerRevision=target['ownerRevision'],
                        manifestOrdinal=target['manifestOrdinal'],earlierDirectOrdinal=target.get('earlierDirectOrdinal'),
                        reportedSite=preferred or (spans[0] if spans else None),reportedSiteCount=len(spans))
        for key in targets:
            for group in self.group_membership.get(key,()):
                kind=group['kind']
                if kind not in kinds or group['id'] in seen:
                    continue
                seen.add(group['id'])
                if len(set(group['members']))!=len(group['members']) or not set(group['members'])<=self.rows.keys():
                    return dict(state='PEER_MEMBERSHIP_UNAVAILABLE',wholeClauseCarried=False)
                if kind!='exact-blob' and {s['cell'] for s in group.get('definitions',())}!=set(group['members']):
                    return dict(state='PEER_MEMBERSHIP_UNAVAILABLE',wholeClauseCarried=False)
                peers=[i for i in group['members'] if i in routes and routes[i].get('role')=='local-target'
                       and routes[i]['owner']!=routes[key]['owner']]
                if not peers:
                    continue
                counts[kind]+=1
                affected.update(i for i in group['members'] if i in routes and routes[i].get('owner')==routes[key]['owner'])
                if len(groups)<limit:
                    left=locate(key,group)
                    symbol=(left['reportedSite'] or {}).get('symbol')
                    alternatives={s['cell'] for s in group.get('definitions',()) if s.get('symbol') and s['symbol']!=symbol}
                    peer=min(peers,key=lambda i:(i not in alternatives,i))
                    groups.append(dict(groupId=group['id'],method=kind,otherOwnerTargets=len(peers),
                                       example=[left,locate(peer,group,symbol)]))
        review_spans(self.repo,self._review_entry,(item for group in groups for item in group['example']))
        for group in groups:
            left,right=group['example']
            if 'spanSha256' in left and 'spanSha256' in right:
                group['sameSourceLines']=left['spanSha256']==right['spanSha256']
        measured=[self.rows[i]['advisory']['definitionOverlap'] for i in targets
                  if 'definitionOverlap' in self.rows[i]['advisory']]
        omitted=self.summary['advisory'].get('omittedOversizedGroups',{})
        return dict(state='REPORTED_CROSS_DECLARATION_CANDIDATES',assemblySha256=route['assemblySha256'],
                    localTargets=len(targets),externalLiterals=route['localhostCounts'].get('external',0),
                    targetsWithDefinitionEvidence=len(measured),targetsWithoutDefinitionEvidence=len(targets)-len(measured),
                    missingDefinitionStates=declaration_gaps(targets,self.rows,self.nodes),
                    targetsWithCrossOwnerPeers=len(affected),groupCounts=dict(counts),
                    examples=groups,examplesOmitted=sum(counts.values())-len(groups),
                    globalOversizedOmissions={k:omitted[k] for k in kinds if k in omitted},
                    semanticEquivalence='UNKNOWN',wholeClauseCarried=False)

    def definition_peer_review(self,cid,limit):
        """Return exact, bounded source spans for the existing structural shortlist."""
        if limit<=0:
            return []
        cache,pairs={},[]
        def anchored(site):
            return dict(self._source_span(site,cache),symbol=site['symbol'])

        for group in self.group_membership[cid]:
            if group['kind'] not in ('exact-definition','binding-name-independent-definition'):
                continue
            definitions=group.get('definitions')
            if definitions is None:
                pairs.append(dict(groupId=group['id'],method=group['kind'],state='DEFINITION_SITE_PROVENANCE_UNAVAILABLE'))
                if len(pairs)>=limit:
                    return pairs
                continue
            require({site['cell'] for site in definitions}==set(group['members']),
                    'Definition peer sites do not bind the candidate membership')
            own=[site for site in definitions if site['cell']==cid]
            for peer in definitions:
                if peer['cell']==cid:
                    continue
                for left in own:
                    pairs.append(dict(groupId=group['id'],method=group['kind'],left=anchored(left),right=anchored(peer),
                                      state='STRUCTURAL_PEER_BEHAVIOR_UNREVIEWED'))
                    if len(pairs)>=limit:
                        return pairs
        return pairs

    def signal_contract_review(self,cid,limit):
        """Keep write and comparison sites distinct; a shared name proves neither timing nor linkage."""
        if limit<=0:
            return []
        result,cache=[],{}
        groups=(group for group in self.group_membership[cid] if group['kind']=='boolean-signal-contract')
        for group in groups:
            sites=group['signalSites']
            require({site['cell'] for site in sites}==set(group['members'])
                    and {site['role'] for site in sites}=={'write','compare'}
                    and all(type(site['value']) is bool and type(site['column']) is int and site['column']>=0 for site in sites),
                    'Signal sites do not bind the exact candidate membership')
            if len(sites)>limit:
                # Do not present a truncated producer or consumer population as complete.
                result.append(dict(groupId=group['id'],state='SIGNAL_SITE_BUDGET_EXCEEDED',siteCount=len(sites)))
            else:
                bindings=[dict(self._source_span(site,cache),**{key:site[key] for key in ('role','column','operator','value')})
                          for site in sites]
                result.append(dict(groupId=group['id'],state='SIGNAL_BINDING_AND_TIMING_UNREVIEWED',sites=bindings))
            if len(result)>=limit:
                break
        return result

    def profile(self,key,limit,*,qualification_run=None):
        cid=self.identify(key)
        retained=None
        if qualification_run is not None:
            from named_unittest_evidence import verify_retained_named_run
            retained=verify_retained_named_run(self,qualification_run)
        profile=self.rows[cid]
        supplemental=self.candidates['deprecations']
        populations={key:bounds(outcomes,thresholds=MEASURES[key]['healthThresholds'])
                     for key,outcomes in profile['advisory']['populations'].items()}
        from interconnectivity import membership_kinds
        context_ids=sorted(self.memberships[cid])[:limit]
        evidence=membership_kinds(self.context_view,((value,cid) for value in context_ids))
        uses=self.file_use(cid,limit)
        tests={item['id']:item for item in uses.get('writtenTestConsumers',[])}
        for item in self.references(cid,'test-candidate',limit): tests.setdefault(item['id'],item)
        from named_case_evidence import advisory_test_vitality
        test_gaps=advisory_test_vitality(self,profile,getattr(self,'_file_use_entries',{}),limit,retained=retained)
        return self.result(cell=profile,applicabilityEvidence=self.applicability(cid),
            **({'testVitalityProofGaps':test_gaps} if test_gaps is not None else {}),
            fileUseReview=uses,definitionPeerReview=self.definition_peer_review(cid,limit),
            signalContractReview=self.signal_contract_review(cid,limit),
            **({'declarationPeerReview':peers} if (peers:=self.declaration_peer_review(cid,limit)) else {}),
            dependencies=self.relationship_rows(cid,'dependency',limit),
            consumers=self.relationship_rows(cid,'consumer',limit),
            candidateTests=list(tests.values())[:limit],
            candidateDocumentation=self.references(cid,'documentation',limit),
            functionalContexts=[dict(self.contexts[value],membershipKinds=evidence[value,cid]) for value in context_ids],
            totals=dict(dependencies=len(self.outgoing[cid]),consumers=len(self.incoming[cid]),
                        relatedCandidateGroups=len(self.group_membership[cid])),
            related=[dict(kind=group['kind'],groupId=group['id'],members=len(group['members']),
                          peers=[self.locate(other) for other in group['members'] if other!=cid][:limit])
                     for group in self.group_membership[cid][:limit]],
            supersession=[item for item in supplemental if item['cell']==cid],
            boundedPopulations=populations,
            uncertainties=['Dependency closure','Owner and behavioral equivalence','Unbound dynamic or generated references'])

    def references(self,cid,category,limit):
        ids={edge['source'] for edge in self.incoming[cid] if self.rows[edge['source']]['category']==category}
        return [self.locate(other) for other in sorted(ids,key=lambda other:self.rows[other]['path'])[:limit]]

    def retirement(self,key,limit):
        cid=self.identify(key)
        reduced=dict(self.graph,nodes=[node for node in self.graph['nodes'] if node['id']!=cid],
            edges=[edge for edge in self.graph['edges'] if cid not in (edge['source'],edge['target'])],
            groups=[dict(group,ids=[other for other in group['ids'] if other!=cid])
                    for group in self.graph['groups'] if any(other!=cid for other in group['ids'])])
        report=plan(self.graph,reduced)
        related={other for group in self.group_membership[cid] for other in group['members'] if other!=cid}
        affected=sorted((row for row in report['candidates'] if row['id']!=cid),key=lambda row:row['path'])
        return self.result(cell=self.locate(cid),hypothesis='RETIREMENT_REVIEW_ONLY',candidateImpacts=len(affected),
                           affected=affected[:limit],relatedPeerCells=len(related),
                           applicabilityEvidence=self.applicability(cid),fileUseReview=self.file_use(cid,limit),
                           closure='UNPROVEN')

    def context(self,key,limit):
        cid=self.context_id(key)
        cells=sorted(self.members(cid),key=lambda cell:self.rows[cell]['path'])
        scope=self.contexts[cid]
        from interconnectivity import membership_kinds
        evidence=membership_kinds(self.context_view,((cid,cell) for cell in cells[:limit]))
        return self.result(context=scope,members=len(cells),
                           cells=[dict(self.locate(cell),membershipKinds=evidence[cid,cell]) for cell in cells[:limit]],
                           membershipBasis='physical-containment' if scope['kind']=='physical-scope' else 'effective-functional-participation',
                           boundedPopulations=scope_bounds(self.rows[cell] for cell in cells),
                           related=[link for link in self.context_view['links'] if cid in (link['parent'],link['child'])][:limit],
                           closure='UNPROVEN')


def registered_fixture_context_changes(earlier, current):
    """Reuse exact route continuity; fixture registration does not carry qualification."""
    from invalidation import storage_route_delta
    reports = [view.context_view.get('fixtureParticipation',{}) for view in (earlier,current)]
    if any(report.get('state')!='EXACT_DECLARED_BROWSER_MOUNTS' for report in reports):
        return dict(state='REGISTRATION_COMPARISON_UNAVAILABLE',outcomeEvidenceCarried=False)
    def bindings(report):
        return {f"{context['lane']}-route-{index}":
                dict(lane=context['lane'],route=mount['route'],path=mount['path'],object=mount['object'])
                for context in report['contexts'] for index,mount in enumerate(context['mounts'],1)}
    before,after = reports
    delta = storage_route_delta(bindings(before),bindings(after))
    def labels(report):
        return {item['lane']:(item['id'], sorted(item['declaredLaneCapabilities'])) for item in report['contexts']}
    old,new = labels(before),labels(after)
    delta['changedLaneDeclarations'] = sorted(lane for lane in old.keys()|new.keys()
                                               if old.get(lane)!=new.get(lane))
    return delta

def compare(repo, earlier, current, *, prior_fixture=None):
    from unittest_observations import named_fixture_case_continuity
    require(earlier.commit!=current.commit,'Comparison requires a different commit')
    git(repo,'merge-base','--is-ancestor',earlier.commit,current.commit)
    from advisory_health import (adverse_continuity_view, independent_review_continuity, independent_review_impact_reasons,
                                 merge_review_reassessments, retain_pending_independent_reviews)
    from asset_discovery import boot_registration_reassessments, written_boot_registration_continuity
    from browser_execution_evidence import historical_browser_fixtures
    from clause_evidence import measurement_coverage_comparison
    responsibilities=compare_source_responsibilities(repo,earlier,current)
    predecessor_pin=getattr(earlier,'scorecard_sha256',None)
    summary=getattr(current,'summary',{})
    continuity=summary.get('historicalCohortContinuity',{})
    same_predecessor=(continuity.get('priorCommit'),continuity.get('priorScorecardSha256'))==(earlier.commit,predecessor_pin)
    restored,presence,verified=set(),set(),{}
    if predecessor_pin and same_predecessor and 'impact.json' in summary.get('artifactHashes',{}):
        from invalidation import cohort_lifecycle_events, cohort_presence_inputs
        impacts=json.loads(current.artifact('impact.json'),object_pairs_hook=unique_fields)
        old_pin,new_pin=earlier.summary['ledgerSha256'],summary['ledgerSha256']
        verified=cohort_lifecycle_events(impacts,old_pin,new_pin)
        restored={cid for cid,kinds in verified.items() if 'restore' in kinds}
        presence=cohort_presence_inputs(earlier,impacts,old_pin,new_pin)
    reviews=independent_review_continuity(earlier.rows,current.rows,verified_presence_inputs=presence)
    if predecessor_pin:
        reviews=retain_pending_independent_reviews(reviews,earlier.summary,current.rows,commit=earlier.commit,
            scorecard=predecessor_pin,verified_restorations=restored,verified_presence_inputs=presence)
    impact=plan(earlier.graph,current.graph,responsibility_rechecks=responsibilities['reassessmentCandidates'])
    from advisory import cohort_change_events, include_historical_cohort_dependencies
    changes=cohort_change_events(earlier.rows.values(),current.rows.values())
    cohort=include_historical_cohort_dependencies(earlier,dict(events=changes,affectedCandidates=impact['candidates']),
                                                   verified_presence_inputs=presence)
    rechecks=((row['cell'],current.rows[row['cell']]['path'],reasons) for row in reviews['observations']
              if (reasons:=tuple(independent_review_impact_reasons(row))))
    from advisory_source import compare_written_delegations
    boot_delta=written_boot_registration_continuity(repo,earlier.commit,current.commit)
    boot_rechecks=boot_registration_reassessments(boot_delta,earlier,current,verified)
    queue=merge_review_reassessments(cohort['affectedCandidates'],
        (*rechecks,*compare_written_delegations(earlier,current,lifecycle=verified),*boot_rechecks),exact_reasons=True)
    from cell_review_policy import project_reassessments
    project_reassessments(reviews,queue,current.rows)
    def memberships(view):
        return {group['id']:group for group in view.candidates['groups']}
    old,new=memberships(earlier),memberships(current)
    gained=set(new)-set(old)
    lost=set(old)-set(new)
    member_fields=('path','revision','mode','category','subsystem')
    revised={cid for cid in earlier.rows.keys() & current.rows.keys()
             if any(earlier.rows[cid].get(field)!=current.rows[cid].get(field) for field in member_fields)}
    # Group identity does not bind the member objects or supporting observations.
    shared=old.keys() & new.keys()
    member_changes={key for key in shared if revised.intersection(new[key]['members'])}
    observation_changes={key for key in shared if old[key]!=new[key]}
    refreshed=member_changes | observation_changes
    candidate_cells=defaultdict(set)
    for group in [*(old[key] for key in sorted(lost)),*(new[key] for key in sorted(gained | refreshed))]:
        for cid in group['members']:
            candidate_cells[cid].add(group['kind'])
            if group['id'] in member_changes:
                candidate_cells[cid].add('group-member-object-changed')
            if group['id'] in observation_changes:
                candidate_cells[cid].add('group-observation-changed')
    return current.result(priorCommit=earlier.commit,candidateImpactCount=len(queue),candidateImpacts=queue,
                          measurementCoverageContinuity=measurement_coverage_comparison(earlier,current),
                          historicalCohortRechecks=cohort.get('historicalCohortRechecks',[]),
                          historicalCohortProvenanceUnavailable=cohort.get('historicalCohortProvenanceUnavailable',[]),
                          priorHistoricalCohortContinuity=earlier.summary.get('historicalCohortContinuity',
                              dict(state='LEGACY_SCORECARD_PROVENANCE_UNAVAILABLE')),
                          changedAdvisoryGroups=len(lost)+len(gained)+len(refreshed),
                          refreshedAdvisoryGroups=len(refreshed),
                          advisoryPeers=[dict(id=cid,path=(current.rows.get(cid) or earlier.rows[cid])['path'],
                                             reasons=sorted(reasons)) for cid,reasons in sorted(candidate_cells.items())],
                          nativeContractContinuity=native_contract_changes(earlier,current,repo=repo),
                          nativeManifestVmContinuity=manifest_vm_use_continuity(earlier,current),
                          namedFixtureCaseContinuity=named_fixture_case_continuity(earlier,current), writtenBootRegistrationContinuity=boot_delta,
                          historicalBrowserFixtures=historical_browser_fixtures(repo,earlier,current,prior_fixture,presence),
                          contextContinuity=context_review(earlier.context_view,current.context_view,()),
                          registeredFixtureContextContinuity=registered_fixture_context_changes(earlier,current),
                          sourceResponsibilityContinuity=responsibilities,
                          independentReviewContinuity=reviews,independentAdverseContinuity=adverse_continuity_view(reviews),
                          semanticReuseApproved=0)
