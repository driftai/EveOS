import json
import unittest

class WrittenPathPresence(unittest.TestCase):
    def test_qualification_config_rejects_nested_duplicate_fields(self):
        from pathlib import Path
        from unittest.mock import patch
        from tools.qualification.eveos_qualification_manifest import ManifestError, load_manifest, parse_qualification_json
        raw = '{"outer":{"field":1,"field":1}}'
        message = 'Duplicate qualification JSON field'
        self.assertRaisesRegex(ManifestError, message, parse_qualification_json, raw.encode())
        with patch.object(Path, 'read_text', return_value=raw):
            self.assertRaisesRegex(ManifestError, message, load_manifest, 'bounded-fixture.json')

    def test_verified_guardrail_only_report_binds_index_not_dex(self):
        from unittest.mock import patch
        from advisory_search import recorded_affected_index_gate
        from cell_review import canonical, sha
        src={}; argv=['npm.cmd','run','--silent','test:guardrails:shared']
        guard=dict(gate='guardrails',status='PASS',execution='executed',exitCode=0,dependencies=[],qualificationNpmScript=argv[-1],commandEvidence=dict(logicalArgv=argv))
        report=dict(profile='affected',status='PASS',qualificationScope='partial',dependencyClosureComplete=True,releaseEligible=False,skippedChecks=[dict(gate='verify')],expectedGates=1,observedGates=1,executedChecks=1,reusedChecks=0,gates=[guard],metadata=dict(comparisonBaseCommit='a'*40),inputSourceMaterial=src,inputSourceFingerprint=sha(canonical(src).rstrip()))
        with patch('advisory_search.git',return_value=b'a'*40), patch('role_obligations.affected_dex_selection',return_value='VERIFIED_AFFECTED_SELECTION') as plan, patch('unittest_observations.guardrail_named_cases',return_value=dict(repositoryIndexAudit={'tracked':1},fixtureCatalogCases={'unscoped':True})):
            out=recorded_affected_index_gate(None,'b'*40,report,None); self.assertEqual((out['gate'],out['repositoryIndexAudit'],'fixtureCatalogCases' in out),('guardrails',{'tracked':1},False))
            self.assertIsNone(recorded_affected_index_gate(None,'b'*40,dict(report,skippedChecks=[dict(gate='guardrails')]),None))
            plan.return_value='CONTRADICTED_AFFECTED_SELECTION'; self.assertIsNone(recorded_affected_index_gate(None,'b'*40,report,None))

    def test_document_readers_enrich_dead_file_only_at_the_exact_revision(self):
        from types import SimpleNamespace
        from producer_methods import ProducerMethods
        from producer_batches import bind_document_reader_subjects, DOCUMENT_READER_EVALUATORS, EVALUATOR

        methods=ProducerMethods.__new__(ProducerMethods)
        methods.incoming_documents={}
        methods.view=SimpleNamespace(group_membership={'one':[]})
        path,reader,inventory='docs/rules.md','tools/audit/guard.mjs','tools/fixtures/context_inventory.py'
        document=dict(path=path,id='one',advisory={})
        exact={p:dict(mode='100644',oid=n*40) for p,n in ((path,'a'),(reader,'b'),(inventory,'c'))}
        checks={(path,'a'*40):[
            dict(scope='WRITTEN_MARKDOWN_CONTENT_FILTER',reader=reader,readerRevision='b'*40),
            dict(scope='WRITTEN_ENGINEERING_PATH_CLASSIFICATION',reader=inventory,readerRevision='c'*40),
            dict(scope='WRITTEN_PATH_PRESENCE_REQUIREMENT',reader=reader,readerRevision='b'*40,
                 check='git-index-membership')]}
        def plan():
            entry=dict(path=path,clauses={'dead-file':methods.partial(document,'dead-file')})
            bind_document_reader_subjects(entry,exact,checks)
            return entry['clauses']['dead-file']
        got=plan()
        self.assertEqual({k:v['result'] for k,v in got['observations'].items()},{
            'documented-role':'UNKNOWN','whole-clause-closure':'UNKNOWN',
            'written-conditional-content-filter':'PASS','written-path-classification':'PASS',
            'written-required-path-git-index-membership':'PASS'})
        self.assertEqual(got['applicability'],'undetermined')
        self.assertTrue({*DOCUMENT_READER_EVALUATORS,reader,inventory,EVALUATOR}<=set(got['evidence']))
        exact[reader]['oid']='d'*40
        self.assertNotIn('written-conditional-content-filter',plan()['subjects'])
        self.assertNotIn('written-required-path-git-index-membership',plan()['subjects'])
        self.assertIn('written-path-classification',plan()['subjects'])
        exact[path]['oid']='e'*40
        self.assertNotIn('written-path-classification',plan()['subjects'])

    def test_document_roles_are_independent_and_do_not_execute_snapshot_code(self):
        from pathlib import Path
        from unittest.mock import patch
        from snapshot import Entry
        from advisory_search import written_document_checks, _CONTEXT_INVENTORY, _HYGIENE

        def file(path, oid='a'*40, mode='100644'):
            return Entry(path, mode, 'blob', oid, None)

        guard, inventory=file(*_HYGIENE),file(*_CONTEXT_INVENTORY)
        doc, other=file('docs/topic.md'),file('archive/topic.MD')
        targets=[doc,other,file('link.md',mode='120000'),file('docs/topic.md.txt')]
        key=doc.path,doc.oid
        local=(Path(__file__).resolve().parents[2]/inventory.path).read_bytes()
        with patch('role_obligations.git',return_value=local) as read:
            result=written_document_checks(None,[guard,inventory,*targets])
            self.assertEqual(set(result),{key,(other.path,other.oid)})
            check,category=result[key]
            self.assertEqual(check['inputs'],['working-copy-if-present','index-if-staged-ACMR'])
            self.assertEqual(result[other.path,other.oid],[check])
            self.assertEqual(category['category'],'docs')
            self.assertFalse(category['contentReadEstablished'])
            self.assertFalse(any(x['executionEstablished'] for x in result[key]))
            self.assertEqual(written_document_checks(None,[file(guard.path),inventory,doc]),{key:[category]})
            read.return_value=b'raise AssertionError("candidate was executed")'
            self.assertEqual(written_document_checks(None,[guard,inventory,doc]),{key:[check]})
            read.reset_mock()
            self.assertEqual(written_document_checks(None,[file(inventory.path),doc]),{})
            read.assert_not_called()

    def test_presence_readers_bind_separately_without_content_or_execution_credit(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from advisory_search import written_path_presence_uses

        def entry(path, oid, mode='100644'):
            return SimpleNamespace(path=path, oid=oid, mode=mode)

        guard = entry('tools/audit/eveos_repo_hygiene_guard.mjs', 'c7cbc53946bc549c7f88d33bdd6af26afffdbdef')
        doctor = entry('tools/setup/eveos_doctor.mjs', '5fb6bc1a79bca9576ac5e865a062598dfadcef23')
        layout = entry('docs/REPOSITORY-LAYOUT.md', '1'*40)
        install = entry('docs/FRESH-INSTALL.md', '2'*40)
        guide = entry('tools/qualification/README.md', '3'*40, '120000')
        unrelated = entry('other/README.md', '4'*40)
        inputs = [guard, doctor, layout, install, guide, unrelated]
        guard_source = b"const durable = ['docs/REPOSITORY-LAYOUT.md','docs/FRESH-INSTALL.md','extra.md', ...qualificationRoots];\nfor (const file of durable) if (!trackedSet.has(file)){}"
        doctor_source = b"const notes=['other/README.md'];\nfor (const file of ['docs/REPOSITORY-LAYOUT.md','tools/qualification/README.md']) need(exists(file), file);"
        raw = {guard.oid: guard_source, doctor.oid: doctor_source}

        def observe():
            with patch('advisory_search.git',side_effect=lambda repo, action, form, oid:raw[oid]):
                return written_path_presence_uses(None, inputs)

        result = observe()
        key = layout.path, layout.oid
        self.assertEqual([r['check'] for r in result[key]], ['git-index-membership','filesystem-existence'])
        self.assertEqual([r['readerRevision'] for r in result[key]], [guard.oid, doctor.oid])
        self.assertTrue(all(r['scope']=='WRITTEN_PATH_PRESENCE_REQUIREMENT' and not
                            (r['contentReadEstablished'] or r['executionEstablished']) for r in result[key]))
        self.assertEqual(set(result), {key, (install.path, install.oid)})
        guard.oid = '0'*40
        result = observe()
        self.assertEqual(set(result), {key})
        self.assertEqual([r['check'] for r in result[key]], ['filesystem-existence'])
        layout.oid = '5'*40
        self.assertNotIn(key, observe())
        self.assertIn((layout.path,layout.oid), observe())
    def test_direct_list_abstains_on_ambiguous_or_nonliteral_source(self):
        from advisory_search import direct_markdown_list
        self.assertEqual(direct_markdown_list("OPEN 'one.md', 'two.js', ...qualificationRoots END","OPEN","END"),
                         ('one.md',))
        for source in ("OPEN 'one.md' END OPEN", "OPEN prefix + 'one.md' END",
                       "OPEN 'one.md' /* 'comment.md' */ END", "END OPEN 'one.md'", "OPEN 'one.md'"):
            self.assertEqual(direct_markdown_list(source,"OPEN","END"), (), source)
class NativeManifestVmEvidence(unittest.TestCase):
    def test_phase_use_continuity_does_not_copy_evidence_or_match_path_only(self):
        from types import SimpleNamespace
        from advisory_search import manifest_vm_use_continuity
        def row(path, rev, report=None, ordinal=1):
            advisory = {}
            if report:
                advisory['nativeManifestVmUse'] = [dict(reportSha256=report, evaluationOrdinal=ordinal,
                                                        scope='NATIVE_ASSET_AUDIT_VM_SOURCE_ONLY')]
            return dict(path=path, revision=rev, advisory=advisory)
        older = SimpleNamespace(rows=dict(same=row('a.js','1','old'), changed=row('b.js','1','old'),
            moved=row('c.js','1','old'), lost=row('d.js','1','old'), retired=row('e.js','1','old')))
        newer = SimpleNamespace(rows=dict(same=row('a.js','1','new',3), changed=row('b.js','2','new'),
            moved=row('c-new.js','1'), lost=row('d.js','1'), replacement=row('e.js','1','new')))
        result = manifest_vm_use_continuity(older,newer)
        by_id = {x['id']:x for x in result['observations']}
        self.assertEqual({k:x['state'] for k,x in by_id.items()}, dict(
            same='FRESH_OBSERVATION_SAME_SUBJECT', changed='FRESH_OBSERVATION_CHANGED_SUBJECT',
            moved='HISTORICAL_ONLY_CHANGED_SUBJECT', lost='HISTORICAL_ONLY',
            retired='CELL_RETIRED', replacement='FIRST_OBSERVATION'))
        self.assertEqual(by_id['same']['currentObservations'][0]['evaluationOrdinal'],3)
        self.assertFalse(by_id['lost']['currentObservations'])
        self.assertFalse(by_id['replacement']['priorObservations'])
        self.assertFalse(any(x['currentQualificationCarried'] for x in by_id.values()))
    def test_index_joins_phase_use_by_exact_revision_without_fake_qualification(self):
        from manifest_observations import manifest_vm_file_uses
        scope = "NATIVE_ASSET_AUDIT_VM_SOURCE_ONLY"
        rows = [dict(path="z.js", revision="8"*40),dict(path="a.js", revision="9"*40)]
        phase = dict(scope=scope, orderedSources=rows)
        uses = manifest_vm_file_uses({"b"*64:dict(assetVersionAudit=dict(manifestVmEvaluation=phase)),
                                     "a"*64:dict(assetVersionAudit=dict(checked=1121))})
        self.assertEqual(uses, {("z.js","8"*40):[dict(reportSha256="b"*64,evaluationOrdinal=1,scope=scope)],
                                ("a.js","9"*40):[dict(reportSha256="b"*64,evaluationOrdinal=2,scope=scope)]})
        self.assertNotIn(("a.js","0"*40),uses)
    def test_written_boot_membership_preserves_predecessor_when_successor_omits_both(self):
        from asset_discovery import written_boot_registration_delta
        from manifest_observations import VM_TAIL
        a='js/config/manifest/scripts.parts/a.js'
        b='js/config/manifest/scripts.parts/b.js'
        def page(paths):
            return [f'<script src="{p}"></script>' for p in paths]
        ordered=[a,b,*VM_TAIL]
        expected=set(ordered)
        for after,present,state in (
                (page([b,*VM_TAIL]),expected-{a},'REMOVED_WRITTEN_REGISTRATION'),
                (page(ordered)+page([a]),expected,'AMBIGUOUS_WRITTEN_REGISTRATION'),
                (page(ordered[1:])+page([a]),expected,'AFTER_ASSEMBLY_BOUNDARY'),
                ([f'<script defer src="{a}"></script>',*page(ordered[1:])],expected,'UNSUPPORTED_WRITTEN_REGISTRATION'),
                (page(ordered),expected-{a},'TARGET_NOT_TRACKED_REGULAR_FILE')):
            with self.subTest(state=state):
                result=written_boot_registration_delta(page(ordered),after,expected,present)
                self.assertEqual(result['findings'],[dict(path=a,state=state,trackedRegularFile=a in present)])
                self.assertFalse(result['wholeAssessmentCarried'] or result['runtimeExecutionEstablished'])
        reorder=written_boot_registration_delta(page(ordered),page([b,a,*VM_TAIL]),expected,expected)
        self.assertTrue(reorder['relativeOrderChanged'])
        self.assertEqual(reorder['findings'],[])
        self.assertEqual(written_boot_registration_delta(page(ordered[1:]),page(ordered),expected,expected)
                         ['state'],'PREDECESSOR_WRITTEN_POPULATION_UNESTABLISHED')
    def test_boot_recheck_targets_surviving_owner_and_never_approves_retirement(self):
        from types import SimpleNamespace
        from asset_discovery import boot_registration_reassessments
        from manifest_observations import ENTRY_PAGE
        item=dict(path='part.js',state='REMOVED_WRITTEN_REGISTRATION',predecessorRelationshipSha256='a'*64)
        prior=SimpleNamespace(paths={'part.js':'old'})
        current=SimpleNamespace(paths={ENTRY_PAGE:'page'},rows={'page':dict(path=ENTRY_PAGE)})
        queued=boot_registration_reassessments(dict(findings=[item]),prior,current,{'old':{'retire'}})
        self.assertEqual(queued,(('page',ENTRY_PAGE,('written-boot-registration-recheck',
                                                    'written-boot-registration:REMOVED_WRITTEN_REGISTRATION')),))
        self.assertEqual(item['cellLifecycleContext'],'VERIFIED_DRAFT_CELL_RETIREMENT')
        self.assertFalse(item['relationshipRetirementAuthorityEstablished'])
        self.assertEqual(boot_registration_reassessments(dict(findings=[item]),prior,
                         SimpleNamespace(paths={},rows={}),{}),())
    def test_exact_ordered_vm_identity_does_not_claim_browser_or_statement_trace(self):
        from manifest_observations import ENTRY_PAGE, VM_MARKER, VM_TAIL, checked_vm_evaluation
        prefix='js/config/manifest/scripts.parts/'
        a,b=prefix+'root.js',prefix+'feature.js'
        names=[a,b,*VM_TAIL]
        objects={p:format(i,'040x') for i,p in enumerate([*names,ENTRY_PAGE],1)}
        rows=[[p,objects[p]] for p in names]
        page=[f'<script src="{p}?v=123"></script>' for p in (b,a)]
        raw=lambda data: b'other log bytes\n'+VM_MARKER+json.dumps(data).encode()+b'\n'
        witness=checked_vm_evaluation(raw(rows),objects,page)
        self.assertEqual([row['path'] for row in witness['orderedSources']],names)
        self.assertEqual(witness['writtenBrowser']['status'],'DIFFERENT_WRITTEN_ORDER')
        self.assertFalse(witness['statementTrace'] or witness['operandTrace'] or witness['browserExecution'])
        self.assertEqual(checked_vm_evaluation(raw(rows),objects,page[::-1])['writtenBrowser']['status'],'MATCH')
        self.assertEqual(checked_vm_evaluation(raw(rows),objects,page[:1])['writtenBrowser']['status'],'DIFFERENT_WRITTEN_POPULATION')
        self.assertIsNone(checked_vm_evaluation(b'RUNTIME_ASSET_VERSIONS_OK (1 assets checked)\n',objects,page))
        for changed in (rows[:-1], [rows[0],*rows], [rows[1],*rows[2:]],
                        [rows[1],[a,'1'*40],*rows[2:]], [*rows[:-2],rows[-1],rows[-2]]):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError,'identity or population differs'):
                checked_vm_evaluation(raw(changed),objects,page)
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            checked_vm_evaluation(raw(rows)*2,objects,page)
class DeclarativeExecutionScope(unittest.TestCase):
    def test_declarative_execution_scope_distinguishes_real_consumer_contracts(self):
        from types import SimpleNamespace
        from cohort_populations import SEMANTIC
        from manifest_observations import POLICY as MANIFEST_POLICY
        from catalog_observations import POLICY as CATALOG_POLICY, _CATALOG_EXECUTION
        from producer_methods import POLICY, ProducerMethods
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(group_membership={'catalog':[],'other':[]})
        for path,(revision,role,_,consumers) in _CATALOG_EXECUTION.items():
            exact={anchor:dict(mode='100644',oid=oid) for anchor,oid in ((path,revision),*consumers)}
            row=dict(id='catalog',path=path,advisory={})
            exact[CATALOG_POLICY]=dict(mode='100644',oid='a'*40)
            methods.source=SimpleNamespace(exact=exact,verify_policy=lambda *_:None)
            clause=methods.partial(row,'dead-code')
            self.assertEqual(clause['applicability'],'undetermined')
            self.assertEqual(clause['method'],SEMANTIC)
            self.assertIn(role,clause['observations']['declared-execution-boundary']['reason'])
            field_roles={
                'finite-adapter-dispatch':{'execution-selection','selection-filters','expected-outcome'},
                'npm-script-selection':{'command-selection','gate-order-and-resources','required-field-presence'},
                'fixture-entry-and-capture-policy':{'invocation-agreement','python-capture-configuration',
                                                    'browser-capture-configuration','timed-capture-expectation'}}
            self.assertEqual({k:v['result'] for k,v in clause['observations'].items()},
                             {**dict.fromkeys(field_roles[role],'PASS'),'declared-execution-boundary':'PASS',
                              'remaining-executable-applicability':'UNKNOWN','whole-clause-closure':'UNKNOWN'})
            if role=='npm-script-selection':
                self.assertIn('interpretation of its values remains unestablished',
                              clause['observations']['required-field-presence']['reason'])
            self.assertEqual(set(clause['evidence']),{*exact,MANIFEST_POLICY,POLICY})
            for anchor in set(exact)-{CATALOG_POLICY}:
                methods.source.exact=dict(exact,**{anchor:dict(mode='100644',oid='f'*40)})
                self.assertNotIn('observations',methods.partial(row,'dead-code'))
        self.assertNotIn('observations',methods.partial(dict(id='other',path='other.json',advisory={}), 'dead-code'))
    def test_catalog_fields_distinguish_presence_enforcement_and_evidence_binding(self):
        import json
        from unittest.mock import patch
        from types import SimpleNamespace
        from catalog_observations import POLICY, _CATALOG_EXECUTION, _FIELD_RULES, _A4_ROLE_OVERRIDES, _EVIDENCE, field_subjects, catalog_subjects
        from producer_methods import observation
        manifest='tools/qualification/eveos_qualification_manifest.v3.json'
        revisions=((manifest,'771423c35a7ee1ef6c4f329f63afb447f0e0f3dd'),('tools/dex/qualification_observations.json','4fcbe0fdaa2c7e64e3c0edd647a73aece7e77098'),(_EVIDENCE,'dcca2376f7c99b29993f7da7342fccccb925e648'))
        cases=[*_FIELD_RULES.items(),*((path,(*_FIELD_RULES[path][:3],oid,*_FIELD_RULES[path][4:])) for path,oid in revisions)]
        current=_FIELD_RULES[manifest]
        reviewed_packages=('0457936906d2d26ae6a8b9ef984a6d7ee66a2c23','53256b7987210240c882b8a1503638eab166aa66')
        cases.extend((manifest,(*current[:3],'771423c35a7ee1ef6c4f329f63afb447f0e0f3dd',*current[4:6],(('package.json',p),))) for p in reviewed_packages)
        for path,(table,field,owner,oid,category,meaning,extra) in cases:
            with self.subTest(path=path,oid=oid):
                pins={path:_CATALOG_EXECUTION[path][0],owner:oid,**dict(extra)}
                if path==_EVIDENCE and oid==_A4_ROLE_OVERRIDES[owner]: pins.update(_A4_ROLE_OVERRIDES)
                exact={name:dict(mode='100644',oid=blob) for name,blob in pins.items()}
                exact[POLICY]=dict(mode='100644',oid='a'*40)
                verified=[]
                source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=verified.append)
                payload=json.dumps({table:[{field:None},{}]}).encode()
                with patch('catalog_observations.git',return_value=payload) as read:
                    subjects,inputs=field_subjects(path,source,observation)
                    self.assertEqual(set(inputs),{POLICY,*pins})
                    self.assertEqual(verified,[POLICY])
                    self.assertEqual(subjects[f'catalog-field-{category}'][2],
                                     observation('PASS','1/2 records declare the field. '+meaning))
                    self.assertEqual(subjects['catalog-unmeasured-contract'][2]['result'],'UNKNOWN')
                    for name,key,bad in ((n,k,v) for n in pins for k,v in (('oid','f'*40),('mode','100755'))):
                        original=exact[name][key]; exact[name][key]=bad
                        self.assertEqual(field_subjects(path,source,observation),({},()))
                        exact[name][key]=original
                    if path==_EVIDENCE and oid==_A4_ROLE_OVERRIDES[owner]:
                        for name,old in (('tools/qualification/eveos_timed_qualification_execution.py','edb4ac005a428f8506ffbc6835d5590139fdd0c8'),('tools/dex/qualification_log_evidence.py','2efc2e9ab7f6c14b956ecb282f51a69d924b0ec3'),(owner,'4fcbe0fdaa2c7e64e3c0edd647a73aece7e77098')):
                            with patch.dict(exact[name],oid=old): self.assertEqual(field_subjects(path,source,observation),({},()))
                    if path==manifest and dict(extra).get('package.json') in reviewed_packages:
                        with patch.dict(exact[owner],oid=_FIELD_RULES[manifest][3]): self.assertEqual(field_subjects(path,source,observation),({},()))
                        self.assertEqual(field_subjects(path,source,observation)[0]['catalog-unmeasured-contract'][2]['result'],'UNKNOWN')
                    del exact[POLICY]
                    self.assertEqual(field_subjects(path,source,observation),({},()))
                    self.assertEqual(read.call_count,2 if path==manifest and dict(extra).get('package.json') in reviewed_packages else 1)
        old_execution={manifest:dict(mode='100644',oid=_CATALOG_EXECUTION[manifest][0]),POLICY:dict(mode='100644',oid='a'*40),**{p:dict(mode='100644',oid=oid) for p,oid in _CATALOG_EXECUTION[manifest][3]}}
        execution=SimpleNamespace(exact=old_execution,verify_policy=lambda _:None)
        original=catalog_subjects(manifest,'dead-code',execution,observation)
        self.assertTrue(original[0]); old_package=old_execution['package.json']
        for package in reviewed_packages:
            old_execution['package.json']=dict(mode='100644',oid=package)
            self.assertEqual(catalog_subjects(manifest,'dead-code',execution,observation),({},()))
        old_execution['package.json']=old_package
        self.assertEqual(catalog_subjects(manifest,'dead-code',execution,observation),original)
    def test_fixture_identity_keeps_other_adapter_proofs_when_one_reader_changes(self):
        import json
        from unittest.mock import patch
        from types import SimpleNamespace
        from catalog_observations import _CATALOG_EXECUTION, _FIXTURE_IDENTITY, _FIXTURE_PATH, fixture_identity_subjects
        from producer_methods import observation
        revision,_,_,consumers=_CATALOG_EXECUTION[_FIXTURE_PATH]
        pins={_FIXTURE_PATH:revision,**dict(consumers)}
        for _,bindings,_ in _FIXTURE_IDENTITY.values():
            pins.update(bindings)
        exact={name:dict(mode='100644',oid=oid) for name,oid in pins.items()}
        exact['tools/dex/catalog_observations.py']=dict(mode='100644',oid='a'*40)
        source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=lambda *_: None)
        payload=json.dumps({'fixtures':[dict(adapter=adapter,expected=1) for adapter in _FIXTURE_IDENTITY]}).encode()
        with patch('catalog_observations.git',return_value=payload):
            before,_=fixture_identity_subjects(_FIXTURE_PATH,source,observation)
            with patch.dict(exact['tools/fixtures/fixture_catalog_reader.py'],oid='f'*40):
                self.assertEqual(fixture_identity_subjects(_FIXTURE_PATH,source,observation),({},()))
            exact['tools/fixtures/storage/profile_evidence.py']['oid']='f'*40
            after,inputs=fixture_identity_subjects(_FIXTURE_PATH,source,observation)
        self.assertEqual(set(before)-set(after),{'fixture-population-profile'})
        self.assertNotIn('tools/fixtures/storage/profile_evidence.py',inputs)
        self.assertEqual(after['fixture-sensitivity-unmeasured'][2]['result'],'UNKNOWN')
    def test_legacy_fixture_must_stay_outside_the_strict_profile(self):
        import json
        from unittest.mock import patch
        from types import SimpleNamespace
        from catalog_observations import POLICY, _CATALOG_EXECUTION, _FIXTURE_PATH, fixture_retention_subjects
        from producer_methods import observation
        revision,_,_,consumers=_CATALOG_EXECUTION[_FIXTURE_PATH]
        pins={_FIXTURE_PATH:revision,**dict(consumers),POLICY:'1'*40,
              'tools/fixtures/README.md':'74f09e83f389fa14c352c21dc97bd7b9286be810'}
        source=SimpleNamespace(exact={p:dict(mode='100644',oid=oid) for p,oid in pins.items()},
                               arguments=('repo',),verify_policy=lambda *_:None)
        a='storage.selection.characterize'; b='storage.selection.conditional'
        body=dict(fixtures=[dict(id=a,qualification='characterization',policy='observed-gap'),
                            dict(id=b,qualification='strict',policy='conditional')],profiles={'all':[b]})
        def check():
            with patch('catalog_observations.git',return_value=json.dumps(body).encode()):
                return fixture_retention_subjects(_FIXTURE_PATH,source,observation)
        units,inputs=check()
        self.assertEqual(set(inputs),set(pins))
        self.assertEqual(units['legacy-fixture-retention-boundary'][2]['result'],'PASS')
        self.assertEqual(units['legacy-fixture-current-use'][2]['result'],'UNKNOWN')
        body['profiles']['all'].append(a)
        self.assertEqual(check(),({},()))
class CatalogCoordination(unittest.TestCase):
    def test_distinct_execution_and_observation_ids_do_not_prove_settlement(self):
        from catalog_observations import cross_catalog_counts
        data=dict(schema=1,fixtures=[dict(id='runner',adapter='browser')])
        gate=dict(id='a',script='current',legacyScript='prior')
        plan=dict(schema='eveos.qualification-manifest.v3',gates=[gate])
        rule=dict(gate='a',marker='PASS')
        obs=dict(schema='eveos.dex.qualification-observations.v1',fixtures={'capture':rule})
        package=dict(scripts={'current':'node a','prior':'node b'})
        self.assertEqual(cross_catalog_counts(data,plan,obs,package),(1,1,2,1,1))
        for altered in (dict(fixtures={'runner':rule}),dict(fixtures={'capture':dict(rule,gate='missing')}),
                        dict(fixtures={'capture':dict(rule,marker='')}),dict(schema='future')):
            self.assertIsNone(cross_catalog_counts(data,plan,{**obs,**altered},package))
        self.assertIsNone(cross_catalog_counts(data,plan,obs,dict(scripts={'current':'node a'})))
        with self.assertRaises(ValueError):
            cross_catalog_counts(data,dict(plan,gates=[gate,gate]),obs,package)
    def test_fragmentation_proposals_bind_every_reader_and_reject_duplicate_fields(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import catalog_observations as c
        from producer_methods import observation
        files={c._DISPATCH:b'{"schema":1,"fixtures":[{"id":"x","adapter":"browser"}]}',
               c._PLAN:b'{"schema":"eveos.qualification-manifest.v3","gates":[{"id":"g","script":"s","legacyScript":"s"}]}',
               c._EVIDENCE:b'{"schema":"eveos.dex.qualification-observations.v1","fixtures":{"f":{"marker":"M","gate":"g"}}}',
               'package.json':b'{"scripts":{"s":"node test"}}'}
        source=SimpleNamespace(exact={},arguments=('.',),verify_policy=lambda _:None)
        check=lambda path: c.catalog_subjects(path,'fragmentation',source,observation)
        with patch.object(c,'git',side_effect=lambda *args:files[args[-1]]):
            for pins,other in ((c._ROLE_READERS,c._A4_ROLE_READERS),(c._A4_ROLE_READERS,c._ROLE_READERS)):
                exact={k:dict(mode='100644',oid=v) for k,v in {**pins,**{p:p for p in files},c.POLICY:'policy'}.items()}
                source.exact=exact
                for path in (c._DISPATCH,c._PLAN,c._EVIDENCE):
                    subjects,inputs=check(path)
                    self.assertEqual(set(inputs),set(exact))
                    self.assertEqual(subjects['complete-cross-owner-settlement'][2]['result'],'UNKNOWN')
                    self.assertEqual(sum(v[2]['result']=='PASS' for v in subjects.values()),3)
                for reader in pins:
                    for key,bad in (('oid','changed'),('mode','100755')):
                        with patch.dict(exact[reader],{key:bad}): self.assertEqual(check(c._PLAN),({},()))
                    if pins[reader]!=other[reader]:
                        with patch.dict(exact[reader],oid=other[reader]): self.assertEqual(check(c._PLAN),({},()))
                    with patch.dict(exact):
                        del exact[reader]; self.assertEqual(check(c._PLAN),({},()))
            files['package.json']=b'{"scripts":{},"scripts":{"s":"node test"}}'
            self.assertEqual(check(c._DISPATCH),({},()))
class LoaderRouting(unittest.TestCase):
    def test_boot_order_uses_page_not_sort_order_and_keeps_static_limits(self):
        from advisory_search import loader_routes, _LOADER_PAGE, _BOOTSTRAP, _BOOTSTRAP_REVISION
        from manifest_observations import ASSET_OWNER, ENTRY_PAGE, READERS
        first='js/config/manifest/scripts.parts/00-core.js'
        second='js/config/manifest/scripts.parts/01.js'
        last='js/config/manifest/scripts.parts/02.js'
        styles='styles.js'
        paths=[first,last,second,styles]
        normal,late='a.js','x/scraper/b.js'
        known={first:dict(kind='script-chunk',assets=[normal]),
               second:dict(kind='script-chunk',assets=[late]),
               styles:dict(kind='stylesheet-catalog',assets=['a.css'])}
        boot=dict(opaque=[],assetOwners={},orderedDeclarations=paths,earlyScripts={normal:3},
                  dependencies=paths,readers={k:p for k,(p,_) in READERS.items()},
                  mixedScriptDeclarations={last:['https://example.invalid/a.js','other.js']})
        objects={p:'a'*40 for p in [*paths,ASSET_OWNER,normal,late,'other.js','a.css']}
        objects.update({p:rev for p,rev in READERS.values()})
        objects.update({_BOOTSTRAP:_BOOTSTRAP_REVISION,ENTRY_PAGE:_LOADER_PAGE})
        exact={p:dict(mode='100644',oid=oid) for p,oid in objects.items()}
        rows=loader_routes(exact,known,boot)
        def route(path):return rows[path,objects[path]]
        self.assertEqual(route(normal)['earlierDirectOrdinal'],3)
        self.assertEqual(route(last)['localhostCounts'],dict(external=1,critical=1))
        self.assertEqual(route('other.js')['manifestOrdinal'],3)
        self.assertEqual(route('other.js')['localBucketOrdinal'],2)
        self.assertEqual(route(late)['manifestOrdinal'],4)
        self.assertEqual(route(late)['localhostBucket'],'deferred')
        self.assertEqual(route('a.css')['manifestOrdinal'],1)
        self.assertTrue(all(r['scope']=='WRITTEN_LOADER_ROUTE_ONLY' for r in rows.values()))
        for change in (dict(opaque=['unknown']),dict(assetOwners={normal:paths}),
                       dict(orderedDeclarations=paths[1:]),dict(readers={})):
            self.assertEqual(loader_routes(exact,known,dict(boot,**change)),{})
        for p in (ENTRY_PAGE,_BOOTSTRAP,boot['readers']['script-chunk']):
            self.assertEqual(loader_routes({**exact,p:dict(mode='100644',oid='changed')},known,boot),{})
        updated=loader_routes({**exact,second:dict(mode='100644',oid='changed')},known,boot)
        self.assertNotEqual(updated[normal,objects[normal]]['assemblySha256'],route(normal)['assemblySha256'])
