"""Apply native observations and reviewed artifact rules to producer scopes."""
from collections import Counter, defaultdict
import json
from pathlib import PurePosixPath

from advisory_health import CANDIDATE_GROUP_CLAUSES, MEASURES
from catalog_observations import CONSUMER_REVISIONS, catalog_rule, policy_available
from cell_review import CLAUSES, require, unique_fields
from cell_review_policy import ROUTE_DATA_EXCLUSION, ROUTE_DATA_PATH, ROUTE_DATA_PINS, excludes_executable_scope, registered_route_premises
from cohort_populations import ASSET_CLAUSES, ASSET_DECLARATION, EXECUTED_FILE, INVENTORY, ROUTE_POLICY, SEMANTIC, STATEMENTS, UNESTABLISHED
from documentation_observations import command_references
from invalidation import markdown_applicability
from manifest_observations import POLICY as MANIFEST_POLICY, manifest_file_subjects
from qualification_evidence import ADAPTER as QUALIFICATION_POLICY
from scorecard import SIZE_POLICY
from snapshot import batch_blobs, blob_prefixes, git
POLICY = 'tools/dex/producer_methods.py'
DOCUMENTATION_POLICY = ('tools/dex/documentation_observations.py','tools/dex/markdown_fragments.py','tools/dex/relationships.py')
CATALOGS = {
    'tools/fixtures/catalog.json': (
        'tools/fixtures/run.py',1,('families','fixtures','profiles'),'native fixture registration and execution profiles'),
    'tools/dex/qualification_observations.json': (
        'tools/dex/qualification_evidence.py','eveos.dex.qualification-observations.v1',('fixtures',),
        'registered source bindings for the DEX qualification evidence adapter'),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        'tools/qualification/eveos_qualification_manifest.py','eveos.qualification-manifest.v3',
        ('legacyScript','defaultWorkers','deduplications','gates'),'qualification gate scheduling and release coverage'),
}
NEXT = {
    'dead-file':'Verify runtime, indirect, external and dormant consumers before deciding useful file coverage.',
    'dead-code':'Collect exact runtime hits or direct unreachable proof for the executable population.',
    'documentation-vitality':'Review documented behavior and renderer destinations against the exact implementation.',
    'structural-hygiene':'Establish actual responsibility boundaries, coupling and any repository size-policy exception.',
    'test-vitality':'Map positive and negative outcomes to the cell contracts and their environments.',
    'dup-code':'Review candidate peers for behavior, ownership and extraction impact.',
    'outdated-code':'Verify the successor, compatibility behavior and remaining consumers before deciding supersession.',
    'categorization':'Verify artifact kind, responsible owner and functional contexts beyond path classification.',
    'fragmentation':'Verify allocation and coordination of the same responsibilities across the owning cells.',
    'contract-divergence':'Compare inputs, results, failure behavior and authority against exact interface consumers.',
}
def observation(result, reason):
    return dict(result=result,reason=reason)

def proposed(path, kind, *extra, subjects=None):
    evidence = sorted({path,POLICY,*extra})
    if subjects is None:
        return dict(method=UNESTABLISHED,applicability='undetermined',evidence=evidence,
                    denominator='The discovery population does not establish the complete clause.',
                    counterevidence=NEXT[kind])
    return dict(method=SEMANTIC,applicability='eligible',evidence=evidence,
                denominator='One unit per distinct subject in the documented artifact scope.',
                counterevidence=NEXT[kind],
                subjects={key:dict(path=owner,contract=contract) for key,(owner,contract,_) in subjects.items()},
                observations={key:item for key,(_,_,item) in subjects.items() if not key.startswith('governed-effect-')})

def load_documents(view):
    return json.loads(view.artifact('documentation-file-links.json'),object_pairs_hook=unique_fields)

def written_placement_subjects(path, groups, source, view):
    """Expose verified positional prerequisites for bounded duplicate candidates, not substitutability."""
    from cohort_packet import ROLE_EVIDENCE_LIMIT
    from manifest_observations import ENTRY_PAGE, ASSET_OWNER

    if not groups or not hasattr(source,'asset_inventory'):
        return {},()
    boot = source.asset_inventory[1]
    reader = boot.get('readers',{}).get('script-chunk')
    if not reader or boot['opaque']:
        return {},()
    early,later = boot['earlyScripts'],boot['laterScripts']
    if path not in early and path not in later:
        return {},()
    peers = {view.rows[cid]['path'] for group in groups for cid in group['members']}
    pairs = [(path,peer) if path in early else (peer,path) for peer in sorted(peers)
             if peer in (later if path in early else early)]
    dependencies={MANIFEST_POLICY,ENTRY_PAGE,ASSET_OWNER,reader,path,POLICY,*boot['dependencies']}
    subjects={}
    for number,(first,second) in enumerate(pairs[:8],1):
        inputs=dependencies|{first,second}
        if len(inputs)>ROLE_EVIDENCE_LIMIT:
            break
        dependencies=inputs
        subjects[f'written-placement-{number}']=(ENTRY_PAGE,
            f'Placement pair {number}: compare the direct script tag with the pinned later manifest-loader route.',
            observation('PASS',f'{first} appears as direct script entry {early[first]}; '
                f'{second} is declared in {later[second]} for the later {reader} route. '
                'The later route cannot supply the earlier position; actual execution, caller needs and other routes are separate.'))
    return subjects,tuple(sorted(dependencies)) if subjects else ()
class ProducerMethods:
    def __init__(self, source, view):
        self.source,self.view=source,view
        self.blob_sizes={e.path:e.size for e in source.entries if e.kind=='blob'
                         and e.mode in ('100644','100755') and e.size is not None}
        paths={path for candidate,rule in CATALOGS.items() for path in (candidate,rule[0])}
        entries=[entry for entry in source.entries if entry.path in paths
                 and entry.mode in ('100644','100755')]
        read=blob_prefixes(source.arguments[0],entries,limit=256*1024,prefix_lines=None)
        documents={entry.path:read.get(entry.oid,(None,))[0] for entry in entries}
        self.catalogs={path:rule for path,definition in CATALOGS.items()
                       if (rule:=catalog_rule(path,definition,documents,source.exact)) is not None} if policy_available(source) else {}
        self.declarations=source.asset_manifest
        self.documents=load_documents(view)
        self.incoming_documents=defaultdict(set)
        for guide,document in self.documents.items():
            for link in document.get('links',()):
                if link['result']=='PASS' and link['destination']!=guide:
                    self.incoming_documents[link['destination']].add(guide)
    def structural(self, row):
        path=row['path']
        size=row['clauses']['structural-hygiene'].get('reproducibleObservation')
        owners=[]
        subjects={}
        if size and size['result'] in ('PASS','FAIL'):
            require(size['revision']==row['revision'] and size['policyRevision']==self.source.exact[SIZE_POLICY]['oid'],
                    'Structural measurement differs from the exact mapped object')
            owners.append(SIZE_POLICY)
            subjects['physical-line-limit']=(SIZE_POLICY,'Measure the complete tracked artifact against the applicable line limit.',
                observation(size['result'],f"{size['lines']} physical lines, with a limit of {size['limit']}."))
        known=self.catalogs.get(path)
        if known:
            owner,role,keys,inputs=known
            owners.extend(inputs)
            subjects['declared-responsibilities']=(path,'Check that every top-level group has a role within one declared catalog.',
                observation('PASS',f"The schema and all top-level groups ({', '.join(keys)}) implement {role}."))
            subjects['consumer-boundary']=(owner,'Check division of labor between the data artifact and its loader.',
                observation('PASS','The JSON supplies declarative data and its exact consumer owns loading and validation.'))
        else:
            subjects['responsibility-and-coupling']=(path,'Evaluate the responsibilities and effective coupling of the complete artifact.',
                observation('UNKNOWN',NEXT['structural-hygiene']))
        return proposed(path,'structural-hygiene',*owners,subjects=subjects)
    def declared_fixture_roles(self, row):
        """Expose declared mounts without upgrading them to functional ownership."""
        context=getattr(self.view,'context_view',{}).get('fixtureParticipation',{})
        anchors={'tools/fixtures/catalog.json',INVENTORY,ROUTE_POLICY}
        pinned=context.get('anchors',{})
        if (context.get('state')!='EXACT_DECLARED_BROWSER_MOUNTS' or pinned.keys()!=anchors
                or any(self.source.exact.get(path)!=obj for path,obj in pinned.items())):
            return {},()
        exact=dict(mode=row['mode'],oid=row['revision'])
        found=defaultdict(set)
        for fixture in context['contexts']:
            for mount in fixture['mounts']:
                if mount['path']!=row['path']:
                    continue
                require(mount['object']==exact and mount['role'] in ('probe','mounted-dependency'),
                        'Fixture categorization must bind the exact mounted source and declared role')
                found[mount['role']].add((fixture['id'],mount['route']))
        subjects={}
        for role,mounts in sorted(found.items()):
            contexts=', '.join(sorted({name for name,_ in mounts}))
            subjects['fixture-'+role]=('tools/fixtures/catalog.json',
                f'Check that the exact source is registered as a browser fixture {role}.',
                observation('PASS',f'{len(mounts)} declared {role} mounts in {contexts}. '
                            'Registration is not execution or production ownership.'))
        return subjects,tuple(sorted(anchors|{'tools/dex/interconnectivity.py'})) if subjects else ()
    def categorical_call_observations(self, row):
        from relationships import bounded_written_calls, explicit_python_calls
        parts=PurePosixPath(row['path'])
        if parts.suffix!='.py' or not hasattr(self.view,'relationship_rows'):
            return {},()
        pools,subjects={},{}
        for candidate in self.view.relationship_rows(row['id'],'consumer',12):
            path=candidate['path']
            consumer=PurePosixPath(path)
            if (candidate['relationship']!='python-import-candidate' or path in pools
                    or consumer.suffix!='.py' or consumer.parent!=parts.parent):
                continue
            if not (oid:=self.source.exact.get(path,{}).get('oid')) or oid!=candidate['revision'] or self.blob_sizes.get(path,262145)>262144:
                continue
            options=dict(loop_globals=True,expression_sites=True,class_methods=row.get('category')==candidate.get('category')=='test-candidate')
            calls=explicit_python_calls(git(self.source.arguments[0],'cat-file','blob',oid),parts.stem,**options)
            if calls: pools[path]=[(path,*call) for call in calls[:8]]
            if len(pools)==8: break
        for count,(path,caller,name,line) in enumerate(bounded_written_calls(pools.values(),8),1):
            key=f'local-use-{count}'
            label=f'Check the bounded import and direct written call at line {line} ({key}).'
            subjects[key]=(path,label,observation('PASS',f'{caller} contains a direct call to imported {name} (line {line}). '
                                                   'Static evidence only; execution, effective binding and ownership are unverified.'))
        return subjects,('tools/dex/relationships.py',) if subjects else ()
    def categorization(self, row):
        path=row['path']
        known=self.catalogs.get(path)
        if known:
            owner,role,_,inputs=known
            return proposed(path,'categorization',*inputs,subjects={
                'declared-json-format':(path,'Classify the entire strict JSON document according to its declared schema.',
                    observation('PASS','The document is configuration data for one native catalog schema.')),
                'declared-catalog-consumer':(owner,'Verify the registered catalog consumer and the functional scope of its groups.',
                    observation('PASS',f"The tracked consumer loads this catalog for {role}.")),
            })
        subjects = {
            'inventory-classification':(path,'Assess the proposed artifact kind against the exact file contents.',
                observation('UNKNOWN',f"Native classification proposes {row['category']}; semantic artifact kind remains open.")),
            'functional-ownership':(path,'Verify the owner and distinguish declared and candidate memberships.',
                observation('UNKNOWN',f"The graph lists {row['functionalMemberships']} candidate memberships. {NEXT['categorization']}")),
        }
        fixture_roles,owners=self.declared_fixture_roles(row)
        subjects.update(fixture_roles)
        call_roles,call_policy=self.categorical_call_observations(row)
        subjects.update(call_roles)
        owners=(*owners,*call_policy)
        if path.endswith('.py') and hasattr(self,'source') and (obj:=self.source.exact.get(path,{})).get('mode') in ('100644','100755'):
            if self.blob_sizes.get(path,262145)<=262144:
                repo=self.source.arguments[0]
                from relationships import explicit_unittest_methods
                tests=explicit_unittest_methods(git(repo,'cat-file','blob',obj['oid']))
                if tests:
                    examples=', '.join(f'{group}.{name}:{line}' for group,name,line in tests[:3])
                    subjects['written-unittest-checks']=(path,'Verify written assertion sites in explicit unittest cases.',
                        observation('PASS',f'{len(tests)} written unittest method(s), examples: {examples}. '
                                    'Test discovery, execution, outcomes and responsibility remain separate.'))
                    owners=(*owners,'tools/dex/relationships.py')
        if docs:=PurePosixPath(path).suffix.lower()=='.md':
            subjects.update(self.documentation_discovery(path))
        return proposed(path,'categorization',*owners,*(DOCUMENTATION_POLICY if docs else ()),subjects=subjects)
    def documentation_discovery(self, path):
        parents=sorted(self.incoming_documents.get(path,()))[:12]
        return {f'documentation-entry-{number}':(guide,
                'Verify an incoming tracked documentation reference to this artifact.',
                observation('PASS','The exact tracked guide links to this path.'))
                for number,guide in enumerate(parents,1)}
    def documentation(self,row,*,commands=()):
        path=row['path']
        document=self.documents.get(path,{})
        links=document.get('links',())
        policies=[*DOCUMENTATION_POLICY,*sorted({c['helper'] for c in commands if 'helper' in c})]
        subjects={
            'documentation-accuracy':(path,'Check the guide claims against the implementation and intended audiences.',
                observation('UNKNOWN',NEXT['documentation-vitality'])),
        }
        rendered=document.get('referenceLinks',())
        for key,population,field,label in (
                ('result',links,'result','tracked file destinations'),
                ('fragmentstatus',links,'fragmentStatus','native fragment destinations'),
                ('referencefragmentstatus',links,'referenceFragmentStatus','reference-rendered native fragment destinations'),
                ('rendered-file-links',rendered,'result','rendered file destinations'),
                ('rendered-fragments',rendered,'fragmentStatus','rendered fragment destinations')):
            scoped=Counter(link[field] for link in population if field in link)
            if not scoped:
                continue
            disposition='FAIL' if scoped['FAIL'] else 'UNKNOWN' if scoped['UNASSESSED'] else 'PASS'
            subjects[key]=(path,f"Review all {label} captured by the exact Markdown observation artifact.",
                observation(disposition,f"Observed {scoped['PASS']} resolved, {scoped['FAIL']} failed and "
                            f"{scoped['UNASSESSED']} unresolved {label}."))
        if 'referencefragmentstatus' in subjects or rendered:
            policies.extend(('tools/dex/markdown_renderer.py','tools/dex/markdown_renderer.ps1',
                             'tools/dex/markdown_reference_evidence.py'))
        for number,command in enumerate(commands,1):
            statements=', '.join(command['observed']) or 'none'
            uncertain=', '.join(command['unconfirmed']) or 'none'
            absent=', '.join(command['absent']) or 'none'
            status='FAIL' if command['absent'] else 'UNKNOWN' if command['unconfirmed'] else 'PASS'
            subjects[command.get('subject',f'cli-documentation-{number}')]=(command['path'],
                command.get('contract',f"Check argparse options for command {number} at Markdown line {command['line']}."),
                observation(status,f'Bounded literal declarations: {statements}. '
                    f'Absent exact declarations: {absent}. Unconfirmed options: {uncertain}.'))
        subjects.update(self.documentation_discovery(path))
        return proposed(path,'documentation-vitality',*policies,subjects=subjects)
    def document_commands(self,path,*,batch=None):
        repo=self.source.arguments[0]
        def read(anchor):
            revision=self.source.exact[anchor]['oid']
            if self.blob_sizes.get(anchor,128*1024+1)>128*1024:
                return ''
            if batch is not None and revision in batch:
                return batch[revision]
            return git(repo,'cat-file','blob',revision).decode('utf-8-sig',errors='replace')
        return command_references(read(path).splitlines(),self.source.exact,read,document=path)
    def clause(self, row, kind, *, executed=False, command_blobs=None, guide_searches=None):
        path=row['path']
        if kind=='dead-code' and executed:
            return dict(method=STATEMENTS,applicability='eligible',evidence=[path] if path==POLICY else [path,POLICY],
                denominator='One unit per source-derived direct-suite statement site.',
                counterevidence=NEXT[kind])
        if kind=='dead-code' and path==ROUTE_DATA_PATH and excludes_executable_scope(
                path,self.source.exact[path]['mode'],ROUTE_DATA_EXCLUSION,self.source.exact):
            return dict(applicability='not-applicable',reason=ROUTE_DATA_EXCLUSION,
                        evidence=sorted({POLICY,*registered_route_premises(self.source.exact)}),
                        denominator='The exact registered JSON routing declaration has no executable statement units.',
                        counterevidence='Reader changes, dynamic evaluation and external consumers need separate review.')
        if kind=='dead-code' and PurePosixPath(path).suffix.lower()=='.md':
            commit=self.source.ledger['commit']
            exact=self.source.exact
            role=markdown_applicability(self.source.arguments[0],commit,commit,path,exact,exact,_searches=guide_searches)
            if role['state']=='UNCHANGED_EXCLUSION_PREMISES' and not role['trackedLiteralConsumersAfter']:
                return dict(applicability='not-applicable',reason='documentation-excluded-from-executable-scope',
                    evidence=[path,POLICY,'tools/dex/invalidation.py','tools/dex/documentation_observations.py'],
                    denominator='No executable source units after checking the tracked Markdown role and direct literal consumers.',
                    counterevidence=role['limits'])
        if kind=='dead-file' and executed:
            return dict(method=EXECUTED_FILE,applicability='eligible',evidence=[path] if path==POLICY else [path,POLICY],
                denominator='One active-use result per exact file witnessed by a registered fixture.',
                counterevidence='Confirm the observed use fulfills an intended role. External and dormant reachability remain separate.')
        if kind in ASSET_CLAUSES and row['path'] in self.declarations:
            result=dict(method=ASSET_DECLARATION,applicability='eligible',evidence=[row['path'],POLICY,MANIFEST_POLICY],
                denominator='One checked unit per full literal declaration, owning boot registration and applicable size policy.',
                counterevidence=NEXT[kind])
            if kind=='test-vitality':
                from named_case_evidence import event_bus_binding
                if binding:=event_bus_binding(row,self.source,self.view):
                    result['eventBusReceipt']=binding
            return result
        if kind=='structural-hygiene':
            return self.structural(row)
        if kind=='categorization':
            return self.categorization(row)
        if kind=='documentation-vitality' and PurePosixPath(path).suffix.lower()=='.md':
            return self.documentation(row,commands=self.document_commands(path,batch=command_blobs))
        return self.partial(row,kind)
    def partial(self, row, kind):
        path=row['path']
        advisory=row['advisory']
        if kind=='test-vitality':
            from named_case_evidence import test_vitality_inputs
            subjects,evidence_inputs,_=test_vitality_inputs(row,getattr(self,'source',None),self.view,
                                                           getattr(self,'blob_sizes',{}),observation)
            from governed_subjects import producer_effect
            effects,inputs=producer_effect(row,getattr(self,'source',None),observation)
            subjects.update(effects); evidence_inputs=(*evidence_inputs,*inputs)
        else:
            subjects,evidence_inputs=manifest_file_subjects(path,kind,getattr(self,'source',None),observation)
        documentation_role = kind=='dead-file' and PurePosixPath(path).suffix.lower()=='.md'
        if documentation_role:
            subjects.update(self.documentation_discovery(path))
            subjects['documented-role']=(path,'Review the intended audience, responsibilities and actual use.',
                observation('UNKNOWN','A tracked link can establish discovery, not usefulness or complete consumer coverage.'))
        measured_subjects=False
        for name,counts in sorted(advisory.get('populations',{}).items()):
            definition=MEASURES[name]
            if definition['clause']!=kind:
                continue
            measured_subjects=True
            description=', '.join(f'{key}={value}' for key,value in sorted(counts.items()))
            outcome='FAIL' if counts.get('adverse') else 'UNKNOWN' if counts.get('unknown') else 'PASS'
            subjects[name]=(path,definition['contract'],observation(outcome,f'Bounded observations only. {description}.'))
        fixture_claims={}
        groups=[group for group in self.view.group_membership[row['id']] if CANDIDATE_GROUP_CLAUSES.get(group['kind'])==kind]
        if groups or measured_subjects:
            evidence_inputs=(*evidence_inputs,'tools/dex/advisory_health.py')
        if groups:
            total=len(set().union(*(group['members'] for group in groups)))
            subjects['candidate-relations']=(path,'Check the source-backed candidate groups against actual responsibilities.',
                observation('UNKNOWN',f'{len(groups)} candidate groups across {total} tracked cells require semantic review.'))
        if kind=='contract-divergence':
            signals=[group for group in groups if group['kind']=='boolean-signal-contract']
            for number,group in enumerate(signals[:8],1):
                for side in ('write','compare'):
                    owners=sorted({self.view.rows[site['cell']]['path'] for site in group['signalSites'] if site['role']==side})
                    for index,owner in enumerate(owners[:8],1):
                        if self.source.exact.get(owner,{}).get('mode') not in ('100644','100755'):
                            continue
                        subjects[f'signal-{number}-{side}-{index}']=(owner,
                            f"Resolve signal {group['id'][:12]}: " +
                            ('establish assignment timing and treatment of partial failure.' if side=='write'
                             else 'verify consumer meaning and independent availability checks.'),
                            observation('UNKNOWN','A parsed name and Boolean operation do not prove runtime ownership or contract agreement.'))
        if kind in ('fragmentation','contract-divergence') and (writes:=advisory.get('storageWrites')):
            dynamic=sum(witness['dynamic'] for witness in writes)
            subjects['storage-mutation-authority']=(path,'Trace the observed storage mutation sites to their owners and commitment paths.',
                observation('UNKNOWN',f'{len(writes)} parsed mutation candidates, including {dynamic} with computed '
                            f'keys or operations. {advisory.get("storageWritesOmitted",0)} sites exceeded the scan budget.'))
        route_pair = kind=='dup-code' and path in (ROUTE_DATA_PATH,ROUTE_POLICY) and excludes_executable_scope(
            ROUTE_DATA_PATH,self.source.exact.get(ROUTE_DATA_PATH,{}).get('mode'),ROUTE_DATA_EXCLUSION,self.source.exact) and set(registered_route_premises(self.source.exact))==ROUTE_DATA_PINS.keys()
        if route_pair:
            peer = ROUTE_POLICY if path==ROUTE_DATA_PATH else ROUTE_DATA_PATH
            subjects['declaration-enforcement-boundary']=(peer,
                'Compare the registered route declaration with its validating and resolving consumer.',
                observation('PASS','The declaration owns route data; the resolver owns validation and lane assembly. '
                            'Shared literals enforce the contract; these roles are not interchangeable.'))
        placement,placement_inputs=written_placement_subjects(path,groups,self.source,self.view) if kind=='dup-code' else ({},())
        subjects.update(placement)
        if kind=='dup-code' and (shape:=advisory.get('definitionOverlap')) and shape['withExactPeer']>0:
            subjects['candidate-definitions']=(path,'Review the proposed definition overlaps and any distinct runtime contracts.',
                observation('UNKNOWN',f"{shape['withExactPeer']} of {shape['eligible']} parsed definitions share an exact "
                            'shape with a peer. Behavior, ownership, and extraction impact need review.'))
        if kind in ('test-vitality','outdated-code'):
            for number,contract in enumerate(advisory.get('nativeContracts',())[:12],1):
                require(contract['revision']==row['revision']
                        and contract['evidenceKind']=='VALIDATED_FIXTURE_CONTRACT',
                        'Native fixture evidence does not bind the exact cell revision')
                unit=f'current-fixture-{number}'; fixture_claims[unit]=contract['fixture']
                subjects[unit]=(contract['entry'],
                    f"Verify the registered {contract['fixture']} contract is exercised.",
                    observation('PASS',f"Fresh gate {contract['gate']} emitted the registered result for this exact "
                                f"source. Contract scope: {contract['scope']}."))
        if kind=='outdated-code':
            routes=[g['ownerRoute'] for g in self.view.group_membership[row['id']]
                    if g['kind']=='guarded-owner-route' and g['ownerRoute']['predecessor']==row['id']]
            for number,route in enumerate(routes[:8],1):
                successor=self.view.rows[route['successor']]['path']
                subjects[f'guarded-owner-route-{number}']=(successor,
                    f"Route {number} at line {route['line']}: verify compatibility and remaining obligations of the old owner.",
                    observation('UNKNOWN',f"Written delegation at line {route['line']} targets a unique named source "
                                f"definition at line {route['successorDefinitionLine']}; explicit fallback: {route['hasExplicitFallback']}."))
            if lines:=advisory.get('deprecationLines'):
                points=', '.join(map(str,lines))
                subjects['deprecation-declaration']=(path,'Bind the declared successor to this exact responsibility.',
                    observation('UNKNOWN',f"Annotations at lines {points} identify candidates, not supersession."))
                subjects['replacement-contract']=(path,'Compare forwarding and substitute behavior on supported runtime paths.',
                    observation('UNKNOWN','A working forwarding path does not establish equivalent failure or fallback behavior.'))
                subjects['fallback-necessity']=(path,'Establish whether supported loading or consumers require the retained fallback.',
                    observation('UNKNOWN','A distinct fallback does not prove a maintained caller needs it.'))
            for number,consumer in enumerate(self.view.relationship_rows(row['id'],'consumer',8),1):
                source=consumer['path']
                if self.source.exact.get(source,{}).get('mode') not in ('100644','100755'):
                    continue
                subjects[f'current-consumer-{number}']=(consumer['path'],
                    f"Compare {consumer['relationship']} requirements against the current implementation and proposed successor.",
                    observation('UNKNOWN',f"Found {consumer['relationship']} evidence. Inspect compatibility and runtime use."))
        from named_case_evidence import owned_producer_effects
        owned=owned_producer_effects(row,kind,getattr(self,'source',None),subjects,observation,NEXT[kind])
        if not subjects:
            return proposed(path,kind)
        subjects['whole-clause-closure']=(path,'Complete the remaining clause scope and resolve evidence gaps.',
                                       observation('UNKNOWN',NEXT[kind]))
        support = DOCUMENTATION_POLICY if documentation_role else (QUALIFICATION_POLICY,) if 'current-fixture-1' in subjects else ()
        if route_pair:
            support = (*support,*ROUTE_DATA_PINS,'tools/dex/cell_review_policy.py')
        plan=dict(proposed(path,kind,*support,*placement_inputs,*evidence_inputs,subjects=subjects),applicability='undetermined')
        if owned:
            plan['applicability']='eligible'
            plan['subjects'].update(owned)
            for key in owned:
                del plan['observations'][key]  # Native measurement owns these observations.
        if fixture_claims: plan['fixtureClaims']=fixture_claims
        return plan
    def plan(self, cohort, producer, cells, *, executed=frozenset()):
        rules=self.view.rows
        cells=tuple(cells)
        selected={rules[c]['path'] for c in cells if PurePosixPath(rules[c]['path']).suffix.lower()=='.md'}
        docs=(e for e in self.source.entries if e.path in selected and e.path in self.blob_sizes)
        command_blobs=batch_blobs(self.source.arguments[0],docs,128*1024,
            lambda _,raw:raw.decode('utf-8-sig',errors='replace')) if len(selected)>1 else None
        guide_searches={} if len(selected)>1 else None
        return dict(schema='eveos.dex.cohort-plan.v2',cohort=cohort,producer=producer,cells=[
            dict(path=rules[cell]['path'],role=f"Assessment of {rules[cell]['category']} in {rules[cell]['subsystem']}",
                 criticality=rules[cell]['criticality'],
                 clauses={kind:self.clause(rules[cell],kind,executed=cell in executed,command_blobs=command_blobs,
                     guide_searches=guide_searches) for kind in sorted(CLAUSES)})
            for cell in cells])
