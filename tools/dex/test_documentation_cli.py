"""Source-bound CLI documentation controls; commands and fixtures are never launched."""
import unittest


class DocumentationCLI(unittest.TestCase):
    def test_literal_npm_aliases_bind_separate_exact_manifests_without_recipes(self):
        from documentation_observations import command_references

        doc='docs/example.md'
        manifests={'package.json':'{"scripts":{"test":"exit 1","verify":"unknown runtime"}}',
                   'tools/demo/package.json':'{"scripts":{"test":"echo sample"}}'}
        exact={p:dict(mode='100644') for p in manifests}
        exact['tools/link/package.json']=dict(mode='120000')
        calls=[]
        lines=[
            'npm run invisible-prose', '\x60\x60\x60json', 'npm run invisible-json', '\x60\x60\x60',
            'From the repository root:', '', '\x60\x60\x60powershell', '# read-only declarations',
            'node tools/smoke/check.js', 'npm.cmd run --silent verify', 'npm --prefix tools/demo run --silent test',
            'npm.cmd test', 'npm run verify', 'npm run miss', 'npm --prefix tools/link run test',
            'npm run test && npm run twice', 'npm run test -- --extra', 'npm --prefix tools/../demo run test',
            '\x60\x60\x60', '\x60\x60\x60bash', 'npm run invisible-unclosed',
        ]
        rows=command_references(iter(lines),exact,lambda p:calls.append(p) or manifests[p],document=doc)
        self.assertEqual(calls,['package.json','tools/demo/package.json'])
        self.assertEqual([(row['line'],row['path'],row['observed'],row['unconfirmed']) for row in rows],[
            (10,'package.json',['verify in package.json'],[]),
            (11,'tools/demo/package.json',['test in tools/demo/package.json'],[]),
            (12,'package.json',['test in package.json'],[]),
            (14,'package.json',[],['miss in package.json']),
            (15,doc,[],['test in tools/link/package.json']),
        ])
        self.assertTrue(all(not row['absent'] and row['contract'].endswith('no execution.') for row in rows))
    def test_documented_root_cannot_survive_ambiguous_shell_context(self):
        from markdown_npm_evidence import npm_examples

        doc='docs/example.md'
        exact={p:dict(mode='100644') for p in ('package.json','tools/demo/package.json')}
        found=[]
        def both_contain_alias(path):
            found.append(path)
            return '{"scripts":{"test":"node example.js"}}'
        for middle in (
            ['Push-Location tools/demo','npm.cmd run --silent test','Pop-Location'],
            ['Set-Location tools/demo','npm.cmd --prefix tools/demo run test'],
            ['npm run something && cd tools/demo','npm.cmd run --silent test'],
            ["function npm { Write-Output fake }",'npm.cmd run --silent test'],
        ):
            with self.subTest(middle=middle):
                lines=['Run from the EveOS root in Windows PowerShell:', '', '\x60\x60\x60powershell', *middle,'\x60\x60\x60']
                row,=npm_examples(lines,exact,both_contain_alias,doc)
                self.assertEqual((row['path'],row['observed'],row['unconfirmed']),
                                 (doc,[],['test: repository-root context unconfirmed']))
        self.assertEqual(found,[])
        fenced=['\x60\x60\x60sh','npm test','\x60\x60\x60']
        for prefix in ([],['<!--','Run from repository root:','-->',''],
                       ['\x60\x60\x60text','Run from repository root:','\x60\x60\x60','']):
            row,=npm_examples([*prefix,*fenced],exact,both_contain_alias,doc)
            self.assertEqual(row['path'],doc)
            self.assertFalse(row['observed'])
        fence,package='\x60\x60\x60','From the \x60tools/demo\x60 package directory:'
        for before,directories in ((['From the repository root:',fence+'sh'],['test in package.json']),
                                   ([fence+'sh','# From the repository root'],['test in package.json']),
                                   ([package,fence+'cmd'],['test in tools/demo/package.json']),
                                   ([package,fence+'sh','# From the repository root'],[]),
                                   ([package,fence+'sh','Set-Location other'],[]),
                                   ([fence+'cmd','# From the repository root'],[])):
            row,=npm_examples([*before,'npm test',fence],exact,both_contain_alias,doc)
            self.assertEqual(row['observed'],directories)
    def test_npm_malformed_empty_and_capped_populations_abstain(self):
        from markdown_npm_evidence import LIMIT, npm_examples

        doc='docs/example.md'
        path='package.json'
        exact={path:dict(mode='100644')}
        lines=['From the repository root:','\x60\x60\x60sh','npm run example','\x60\x60\x60']
        for payload in ('{"scripts":{"example":"true","example":"false"}}',
                        '{"scripts":{"example":" "}}', '{"scripts":{"example":1}}',
                        '{"scripts":[]}', '{"scripts":{"example":"true"},"invalid":NaN}', '{'):
            with self.subTest(payload=payload):
                row,=npm_examples(lines,exact,lambda _:payload,doc)
                self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),([],[],['example in package.json']))
        many=['From the repository root:','\x60\x60\x60sh',*(f'npm run item{i}' for i in range(LIMIT+1)),'\x60\x60\x60']
        results=npm_examples(many,exact,lambda _:'{"scripts":{}}',doc)
        self.assertEqual(len(results),LIMIT+1)
        self.assertEqual(results[-1]['subject'],'npm-script-declaration-population')
        self.assertTrue(results[-1]['unconfirmed'])
    def test_explicit_boot_responsibility_is_not_a_fenced_sample_or_inferred_omission(self):
        from markdown_reference_evidence import BOOT_GUIDE_CLAIM, boot_guide_claims

        visible=['',*BOOT_GUIDE_CLAIM,'','Next instruction.']
        self.assertEqual(boot_guide_claims(visible),(2,3))
        for altered in (
            ['```md',*visible,'```'], ['<!--',*visible,'-->'], visible+visible,
            visible[:2], [*visible[:2],visible[2].replace('now loads','assembles')],
        ):
            self.assertEqual(boot_guide_claims(altered),())
    def test_boot_roles_share_identity_and_fail_closed_when_a_boundary_moves(self):
        from types import SimpleNamespace
        from markdown_reference_evidence import (BOOT_GUIDE,BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN,
            BOOT_GUIDE_PINS,BOOT_GUIDE_REVISION,boot_guide_witness)

        exact={path:dict(mode='100644',oid=oid) for path,oid in BOOT_GUIDE_PINS.items()}
        exact.update({path:dict(mode='100644',oid=oid) for path,oid in (
            (BOOT_GUIDE,BOOT_GUIDE_REVISION),(BOOT_GUIDE_EVALUATOR,'1'*40),(BOOT_GUIDE_MARKDOWN,'2'*40))})
        source=SimpleNamespace(exact=exact,_boot_guide_claims=(105,106))
        script=boot_guide_witness(source,'js/script-loader.js')
        style=boot_guide_witness(source,'js/style-loader.js')
        self.assertEqual(script['claimSha256'],style['claimSha256'])
        self.assertFalse(style['wholeClauseCarried'])
        self.assertNotEqual(script['membershipSha256'],style['membershipSha256'])
        for peer in ('js/style-loader.js','js/config/manifest/styles.js'):
            saved=exact[peer]
            exact[peer]=dict(mode='100644',oid='4'*40)
            self.assertIsNone(boot_guide_witness(source,'js/style-loader.js'))
            self.assertEqual(boot_guide_witness(source,'js/script-loader.js'),script)
            exact[peer]=saved
        exact['js/config/manifest.js']=dict(mode='100644',oid='3'*40)
        self.assertIsNone(boot_guide_witness(source,'js/script-loader.js'))
    def test_current_boot_guide_binds_a_shared_claim_to_each_exact_member(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from markdown_reference_evidence import (BOOT_GUIDE,BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN,
            BOOT_GUIDE_PINS,CURRENT_BOOT_GUIDE_CLAIM,CURRENT_BOOT_GUIDE_REVISION,attach_boot_guide,BOOT_GUIDE_ROUTE_EVALUATOR)
        a,b='js/chunk-a.js','js/styles.js'
        reader='js/script-loader.js'
        exact={p:dict(mode='100644',oid=oid) for p,oid in {**BOOT_GUIDE_PINS,BOOT_GUIDE:CURRENT_BOOT_GUIDE_REVISION,
            BOOT_GUIDE_EVALUATOR:'1'*40,BOOT_GUIDE_MARKDOWN:'2'*40,BOOT_GUIDE_ROUTE_EVALUATOR:'6'*40,a:'3'*40,b:'4'*40}.items()}
        calls=[]
        source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=calls.append)
        doc='\n'.join(CURRENT_BOOT_GUIDE_CLAIM).encode()
        def derive(path,consumer,kind):
            result=dict(measurement={},dependencies=[],observations={'documented-contract':{'result':'UNKNOWN'}})
            attach_boot_guide(source,consumer,result,path=path,known=dict(kind=kind))
            self.assertEqual(result['observations']['documented-contract']['result'],'UNKNOWN')
            return result['measurement'].get('currentWrittenBootGuide')
        with patch('snapshot.git',side_effect=[str(len(doc)).encode(),doc]) as git:
            script=derive(a,reader,'script-chunk')
            style=derive(b,'js/style-loader.js','stylesheet-catalog')
        self.assertEqual(git.call_count,2)
        self.assertCountEqual(calls,[BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN,BOOT_GUIDE_ROUTE_EVALUATOR])
        self.assertEqual(script['claimSha256'],style['claimSha256'])
        self.assertNotEqual(script['membershipSha256'],style['membershipSha256'])
        from cell_review import canonical
        import json
        self.assertEqual(json.loads(canonical(script)),script)
        self.assertEqual(json.loads(canonical(style)),style)
        self.assertIn(a,script['inputs'])
        self.assertNotIn(a,style['inputs'])
        self.assertFalse(script['runtimeExecutionEstablished'] or script['wholeClauseCarried'])
        self.assertIsNone(derive(b,reader,'stylesheet-catalog'))
        exact['js/config/manifest.js']=dict(mode='100644',oid='5'*40)
        self.assertIsNone(derive(a,reader,'script-chunk'))
    def test_boot_continuity_separates_peer_change_from_same_byte_interruption(self):
        from markdown_reference_evidence import classify_boot_guide_continuity
        own='scripts.js'; guide='guide.md'; reader='reader.js'; peer='styles.js'
        pins={own:'file',guide:'guide',reader:'script'}
        prior=dict(membershipSha256='membership',inputs={guide:'guide',reader:'script'})
        scope=dict(dependencies=pins)
        def result(exact, current=prior, history=None):
            return classify_boot_guide_continuity(own,prior,current,scope,exact,history)
        unchanged=result(dict(pins,**{peer:'replaced'}))
        self.assertEqual(unchanged['state'],'BOOT_ENDPOINT_ONLY')
        self.assertFalse(unchanged['wholeAssessmentCarried'] or unchanged['outcomeEvidenceCarried'])
        history=dict(bindings={own:'own',reader:'script',peer:'style'},events={'style':[dict(kind='retire')]})
        self.assertEqual(result(pins,history=history)['state'],'BOOT_PREMISES_RECONFIRMED')
        history['events']['script']=[dict(kind='retire',path=reader),dict(kind='restore',path=reader,priorPath=reader)]
        restored=result(pins,history=history)
        self.assertEqual(restored['state'],'BOOT_PRESENCE_RECHECK_REQUIRED')
        self.assertEqual([item['kind'] for item in restored['verifiedPresenceEvents']],['retire','restore'])
        self.assertEqual(result(pins,current=None)['state'],'BOOT_WRITTEN_PREMISES_RECHECK_REQUIRED')
        moved=result(dict(pins,**{own:'another'}))
        self.assertEqual(moved['changedClaimDependencies'],[own])
    def test_pinned_guide_exceptions_stay_with_their_exact_script_routes(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from markdown_reference_evidence import guide_contexts, BOOT_GUIDE_ROUTE_EVALUATOR
        owner='part.js'
        deferred='js/modules/features/scraper/core.js'
        early='js/modules/features/audioflix/old.js'
        other='js/modules/features/audioflix/new.js'
        unrelated='js/modules/features/scraper/foreign.js'
        exact={p:dict(oid=p) for p in (owner,deferred,early,other,unrelated)}
        routes={(p,p):value for p,value in {
            owner:dict(assemblySha256='exact-assembly'),
            deferred:dict(owner=owner,localhostBucket='deferred',earlierDirectOrdinal=None),
            early:dict(owner=owner,localhostBucket='critical',earlierDirectOrdinal=3),
            other:dict(owner=owner,localhostBucket='critical',earlierDirectOrdinal=None),
            unrelated:dict(owner='elsewhere.js',localhostBucket='deferred'),
        }.items()}
        lines={'local-scraper-deferral':(108,), 'earlier-audioflix-registration':(109,)}
        calls=[]
        source=SimpleNamespace(exact=exact,asset_inventory=({},{}),verify_policy=calls.append)
        known=dict(kind='script-chunk',assets=(deferred,early,other,unrelated))
        with patch('advisory_loader_routes.loader_routes',return_value=routes) as reader:
            self.assertEqual(guide_contexts(source,owner,known,lines),{
                'local-scraper-deferral':dict(lines=[108],targets=[deferred],assemblySha256='exact-assembly'),
                'earlier-audioflix-registration':dict(lines=[109],targets=[early],assemblySha256='exact-assembly'),
            })
            self.assertEqual(guide_contexts(source,owner,known,{}),{})
            self.assertEqual(guide_contexts(source,owner,dict(kind='stylesheet-catalog'),lines),{})
        self.assertEqual(reader.call_count,1)
        self.assertEqual(calls,[BOOT_GUIDE_ROUTE_EVALUATOR])

    def test_documentation_discovery_corpus_rejects_additions_and_changes_not_runtime_drift(self):
        from cell_review_policy import documentation_corpus_pin,documentation_corpus_status
        exact={'docs/a.md':dict(mode='100644',oid='1'*40),'x.js':dict(mode='100644',oid='2'*40)}
        basis=dict(receiptSha256='3'*64,objectsSha256=documentation_corpus_pin(exact))
        self.assertEqual(documentation_corpus_status(basis,exact)['state'],'MATCH')
        self.assertEqual(documentation_corpus_status(basis,{**exact,'x.js':dict(mode='100644',oid='3'*40)})['state'],'MATCH')
        for revised in ({**exact,'docs/b.md':dict(mode='100644',oid='1'*40)}, {'x.js':exact['x.js']},
                        {**exact,'docs/a.md':dict(mode='100644',oid='4'*40)}):
            r=documentation_corpus_status(basis,revised)
            self.assertEqual(r['state'],'RECHECK_REQUIRED')
            self.assertFalse(r['wholeAssessmentCarried'])
        with self.assertRaisesRegex(ValueError,'Invalid documentation'):
            documentation_corpus_status(dict(basis,receiptSha256='invalid'),exact)

    def test_current_boot_continuity_rechecks_only_bounded_technical_premises(self):
        from markdown_reference_evidence import classify_boot_guide_continuity
        from manifest_observations import POLICY
        path,guide,reader,unrelated='part.js','guide.md','loader.js','another-target.js'
        inputs={path:'part',guide:'doc',reader:'reader'}
        old=dict(membershipSha256='member',scope='CURRENT_WRITTEN_BOOT_ROLE_ONLY',inputs=inputs)
        dependencies={**inputs,POLICY:'native-policy',unrelated:'another'}
        scope=dict(dependencies=dependencies)
        history=dict(bindings={name:name for name in dependencies},events={unrelated:[dict(kind='retire')]})
        changed_other={**dependencies,unrelated:'different'}
        fit=classify_boot_guide_continuity(path,old,old,scope,changed_other,history)
        self.assertEqual(fit['state'],'BOOT_PREMISES_RECONFIRMED')
        self.assertFalse(fit['wholeAssessmentCarried'] or fit['outcomeEvidenceCarried'])
        history['events'][reader]=[dict(kind='retire',path=reader),dict(kind='restore',path=reader,priorPath=reader)]
        restored=classify_boot_guide_continuity(path,old,old,scope,dependencies,history)
        self.assertEqual(restored['state'],'BOOT_PRESENCE_RECHECK_REQUIRED')
        self.assertEqual([r['kind'] for r in restored['verifiedPresenceEvents']],['retire','restore'])
        stale=classify_boot_guide_continuity(path,old,None,scope,{**dependencies,POLICY:'different'},history)
        self.assertEqual(stale['state'],'BOOT_WRITTEN_PREMISES_RECHECK_REQUIRED')
        self.assertEqual(stale['changedClaimDependencies'],[POLICY])
        unbound=classify_boot_guide_continuity(path,old,old,dict(dependencies=inputs),dependencies,history)
        self.assertEqual(unbound['state'],'BOOT_WRITTEN_PREMISES_RECHECK_REQUIRED')
    def test_qualification_history_preserves_boundary_and_holds_ambiguous_markers(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from markdown_reference_evidence import (
            _QUALIFICATION_BASELINE,_QUALIFICATION_PINS,_QUALIFICATION_HANDOFF,
            _QUALIFICATION_NEXUS,qualification_history_subjects,
        )
        from producer_methods import observation
        path=_QUALIFICATION_BASELINE
        exact={name:dict(mode='100644',oid=oid) for name,oid in _QUALIFICATION_PINS.items()}
        source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=lambda *_:None)
        raw=lambda lines: '\n'.join(lines).encode()
        paired=raw(_QUALIFICATION_HANDOFF),raw(_QUALIFICATION_NEXUS)
        with patch('snapshot.git',side_effect=paired):
            subjects,inputs=qualification_history_subjects(path,source,observation)
        self.assertTrue(set(_QUALIFICATION_PINS)<=set(inputs))
        self.assertEqual(subjects['explicit-release-authority-handoff'][2]['result'],'PASS')
        self.assertEqual(subjects['complete-supersession-unmeasured'][2]['result'],'UNKNOWN')
        with patch('snapshot.git',return_value=raw(['<!--',*_QUALIFICATION_HANDOFF,'-->'])):
            self.assertEqual(qualification_history_subjects(path,source,observation),({},()))
    def test_qualification_history_refuses_either_stale_owner_before_readback(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from markdown_reference_evidence import (
            _QUALIFICATION_BASELINE, _QUALIFICATION_MANIFEST, _QUALIFICATION_PINS,
            qualification_history_subjects,
        )
        from producer_methods import observation
        owners = {
            'tools/qualification/eveos_timed_qualification.py': '033fcbcf66902d861fe9b3c6683bfa64d3ac85be',
            'tools/qualification/eveos_qualification_manifest.py': '9e2651922ec97b4bcd6254cbb7bd71da9aac935a',
        }
        for owner, stale in owners.items():
            self.assertNotEqual(_QUALIFICATION_PINS[owner], stale)
            exact = {name: dict(mode='100644', oid=oid) for name, oid in _QUALIFICATION_PINS.items()}
            exact[owner]['oid'] = stale
            source = SimpleNamespace(exact=exact, arguments=('repo',), verify_policy=lambda *_: None)
            with self.subTest(owner=owner), patch('snapshot.git') as read:
                for path in (_QUALIFICATION_BASELINE, _QUALIFICATION_MANIFEST):
                    self.assertEqual(qualification_history_subjects(path, source, observation), ({}, ()))
                read.assert_not_called()
    def test_all_producer_catalog_families_require_shared_reader_policy(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch
        from catalog_observations import POLICY, catalog_consumer_pins
        from cohort_populations import PopulationEvaluatorUnavailable
        from producer_methods import CATALOGS, ProducerMethods
        # This synthetic policy fixture intentionally uses the historical reader pair.
        fixture_readers = (('tools/fixtures/run.py','5f3aa64e057cbade0895548006e5dad10d599295'),
                           ('tools/fixtures/fixture_catalog_reader.py','6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8'))
        exact = {POLICY: dict(mode='100644', oid='policy')}
        exact.update({p: dict(mode='100644', oid=oid) for p, oid in fixture_readers})
        inputs = {}
        for path, (owner, schema, keys, _) in CATALOGS.items():
            pins = catalog_consumer_pins(path, owner, exact)
            self.assertTrue(pins, path)
            if path == 'tools/fixtures/catalog.json':
                self.assertEqual(pins, fixture_readers)
            exact.update({p: dict(mode='100644', oid=oid) for p, oid in pins})
            exact[path] = dict(mode='100644', oid=path)
            inputs[exact[owner]['oid']] = ([path.rsplit('/', 1)[-1]], 1)
            field = 'entry' if path.endswith('qualification_observations.json') else 'id'
            inputs[path] = ([json.dumps(dict(schema=schema, **dict.fromkeys(keys, [{field: 'sample'}])))], 1)
        entries = [SimpleNamespace(path=p, size=1, kind='blob', **v) for p, v in exact.items()]
        source = SimpleNamespace(exact=exact, entries=entries, arguments=('repo',), asset_manifest={})
        view = SimpleNamespace(artifact=lambda _: b'{}')
        with patch('producer_methods.blob_prefixes', return_value=inputs), patch.object(
                source, 'verify_policy', create=True) as verify:
            healthy = ProducerMethods(source, view)
            self.assertEqual(set(healthy.catalogs), set(CATALOGS))
            for path in CATALOGS:
                row = dict(path=path, clauses={'structural-hygiene': {}})
                for clause in (healthy.categorization(row), healthy.structural(row)):
                    self.assertIn(POLICY, clause['evidence'])
            verify.side_effect = PopulationEvaluatorUnavailable('stale catalog evaluator')
            self.assertEqual(ProducerMethods(source, view).catalogs, {})
    def test_legacy_oracle_does_not_depend_on_an_unrelated_v2_guide(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from markdown_reference_evidence import (
            _QUALIFICATION_BASELINE,_QUALIFICATION_MANIFEST,_QUALIFICATION_PINS,
            _QUALIFICATION_LEGACY,qualification_history_subjects,
        )
        from producer_methods import observation
        from markdown_npm_evidence import GUIDE, MANIFEST_OWNER, PINS, PROFILE_POLICY, STRICT_PROFILE_MANIFEST_OWNER
        raw='\n'.join(_QUALIFICATION_LEGACY).encode()
        for strict in (False,True):
            pins={k:v for k,v in _QUALIFICATION_PINS.items() if k!=_QUALIFICATION_BASELINE}
            if strict: pins.update({GUIDE:PINS[GUIDE], MANIFEST_OWNER:STRICT_PROFILE_MANIFEST_OWNER})
            exact={k:dict(mode='100644',oid=v) for k,v in pins.items()}
            source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=lambda *_:None)
            with self.subTest(strict=strict), patch('snapshot.git',return_value=raw) as read:
                subjects,inputs=qualification_history_subjects(_QUALIFICATION_MANIFEST,source,observation)
                read.assert_called_once_with('repo','cat-file','blob',pins[GUIDE])
                self.assertEqual((_QUALIFICATION_BASELINE in inputs,PROFILE_POLICY in inputs),(False,strict))
                self.assertEqual([row[2]['result'] for row in subjects.values()],['PASS','UNKNOWN'])
                exact[GUIDE]['oid']=_QUALIFICATION_PINS[GUIDE] if strict else PINS[GUIDE]
                self.assertEqual(qualification_history_subjects(_QUALIFICATION_MANIFEST,source,observation),({},()))
    def test_written_cli_options_survive_documentation_only_values_without_new_negative_claims(self):
        from documentation_observations import command_references
        path='tools/runner.py'
        parser="import argparse\np=argparse.ArgumentParser()\np.add_argument('--out')\np.add_argument('--profile')\np.parse_args()"
        documented=[
            r'python -B tools/runner.py --profile quick --out "$HOME\Downloads\Example Path" --missing',
            'python -B tools/runner.py --out <new diagnostic directory> --profile quick',
            'python -B tools/runner.py --out <value --not-an-option>',
            r'python -B tools/runner.py --out "$OTHER\Unknown" --profile quick',
            'python -B tools/runner.py --out <input> > other.txt',
        ]
        rows=command_references(documented,{path:{'mode':'100644'}},lambda _:parser)
        self.assertEqual([(r['observed'],r['absent'],r['unconfirmed']) for r in rows],[
            (['--out','--profile'],[],['--missing']),
            (['--out','--profile'],[],[]),
            (['--out'],[],[]),
            ([],[],['--out','--profile']),
            ([],[],['--out']),
        ])

    def test_documented_subcommand_fallback_reports_only_direct_written_options(self):
        from documentation_observations import command_references
        source="""import argparse
def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='name')
    audit=sub.add_parser('audit')
    for key in ('repo','out'):
        audit.add_argument('--'+key)
    audit.add_argument('--verbose',action='store_true')
    other=sub.add_parser('other')
    other.add_argument('--unrelated')
    group=audit.add_mutually_exclusive_group()
    group.add_argument('--group-only')
    opts=p.parse_args()
if __name__=='__main__':
    main()
"""
        path='tools/fixture.py'
        command=f'python {path} audit --repo . --out <report path> --verbose --unrelated --group-only'
        expected=(['--group-only','--out','--repo','--verbose'],[],['--unrelated'])
        for variant,observed in ((source,expected[0]),
                (source.replace("    other=sub", "    del audit\n    other=sub"),[]),
                (source.replace("    other=sub", "    audit.add_argument=custom\n    other=sub"),[])):
            row,=command_references([command],{path:{'mode':'100644'}},lambda _:variant)
            self.assertEqual(row['observed'],observed)
            self.assertEqual(row['absent'],[])
            self.assertEqual(row['unconfirmed'],expected[2] if observed else row['options'])

    def test_selected_loop_group_and_guarded_module_have_no_negative_authority(self):
        from documentation_observations import literal_cli_options
        source="""import argparse
def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers()
    for key in ('list','check'):
        cmd=sub.add_parser(key)
        if key=='check':
            group=cmd.add_mutually_exclusive_group(required=True)
            group.add_argument('--strict')
        else:
            cmd.add_argument('--long')
    opts=p.parse_args()
if __name__=='__main__':
    main()
"""
        for key,flags in [('list',{'--long'}),('check',{'--strict'}),('missing',set())]:
            self.assertEqual(literal_cli_options(source,(key,)),(flags,False,True))
        for altered in (source.replace("key=='check'","enabled"),
                        source.replace("('list','check')","commands"),
                        source.replace('group.add_argument','group=other; group.add_argument'),
                        source.replace('cmd=sub','key="list"; cmd=sub')):
            self.assertFalse(literal_cli_options(altered,('check',))[0])
        module="""import argparse
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('repo','out'): p.add_argument('--'+k)
    p.add_argument('--ref')
    opts=p.parse_args()
    p.add_argument('--late')
"""
        self.assertEqual(literal_cli_options(module),({'--ref','--repo','--out'},False,True))
        for altered in (module.replace('p.parse_args','other.parse_args'),
                        module.replace('for k','p=other;\n    for k'),
                        module.replace("('repo','out')","dynamic"),
                        module.replace("if __name__", "argparse=other\nif __name__")):
            self.assertIsNone(literal_cli_options(altered))

    def test_reviewed_import_requires_both_exact_sources_and_carries_dependency(self):
        from documentation_observations import command_references
        from pathlib import Path
        root=Path(__file__).resolve().parents[2]
        owner='tools/dex/dex.py'
        helper='tools/dex/producer_batches.py'
        exact={p:{'mode':'100644'} for p in (owner,helper)}
        lines=[f'python {owner} produce-cell-assessments --jobs 2 --out path --registry-sha256 pin --other']
        for changed in (None,helper,owner):
            row,=command_references(lines,exact,lambda p:(root/p).read_text(encoding='utf-8')+
                                    ('# changed' if p==changed else ''))
            self.assertEqual(row.get('helper'),None if changed else helper)
            self.assertEqual(row['observed'],[] if changed else ['--jobs','--out','--registry-sha256'])
            self.assertEqual(row['absent'],[])
