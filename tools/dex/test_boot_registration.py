"""Written boot relationships and bounded successor reassessment."""
from pathlib import Path
import unittest

import test_dex
from snapshot import snapshot


class BootContinuity(unittest.TestCase):
    def test_watchfusion_client_bundle_has_bounded_exact_order(self):
        from hashlib import sha256
        from unittest.mock import patch
        import asset_discovery as assets

        owner = assets._WATCHFUSION_BUNDLE_OWNER
        config = assets._WATCHFUSION_CONFIG
        public = assets._WATCHFUSION_PUBLIC
        first, second = public+'client/core.js', public+'client/bootstrap.js'
        rows = {p:{'mode':'100644','oid':str(i)*40}
                for i,p in enumerate((owner,config,first,second),1)}
        rows[config]['oid'] = assets._WATCHFUSION_ROOT_BINDING
        pre = b'async function readAppBundle(){\n  const clientFiles = [\n'
        post = b'  ];\n  return Promise.all(clientFiles.map(name => readContainedPublicText(name)));\n}\n'
        a, b = b"    'client/core.js',\n", b"    'client/bootstrap.js',\n"
        shell = sha256(pre+b'<<reviewed-public-client-list>>\n'+post).hexdigest()

        def project(src, view=rows):
            with patch.object(assets, '_WATCHFUSION_BUNDLE_SHELL', shell), patch(
                    'snapshot.git', side_effect=lambda *args: str(len(src)).encode() if args[2]=='-s' else src):
                return assets.watchfusion_bundle_inputs(Path('.'), view)

        self.assertEqual(project(pre+a+b+post), [first,second])
        self.assertEqual(project(pre+b+a+post), [second,first])
        for invalid in (a+a, b"    '../core.js',\n"+b, b'    computed(),\n'+b,
                        b"    'client/missing.js',\n"+b, a*129, a.replace(b',',b'')+b):
            with self.subTest(invalid=invalid[:70]):
                self.assertIsNone(project(pre+invalid+post))
        self.assertIsNone(project(pre+a+b+post.replace(b'clientFiles.map',b'clientFiles.reverse().map')))
        self.assertIsNone(project(pre+a+b+post, {**rows, config:{**rows[config], 'oid':'f'*40}}))
        self.assertIsNone(project(pre+a+b+post, {**rows, first:{**rows[first], 'mode':'120000'}}))
        self.assertIsNone(project(pre+a+b+post, {**rows, first.upper():rows[first]}))

    def test_written_stylesheet_roles_abstain_for_two_distinct_writers(self):
        from manifest_observations import ASSET_ASSEMBLY, ASSET_OWNER, ENTRY_PAGE, STYLES_START, declarations

        first, second = 'first.js', 'second.js'
        exact = {name: {'mode': '100644'} for name in ('a.css', 'b.css')}
        page = [f'<script src="{path}"></script>' for path in (first, second, ASSET_OWNER)]
        documents = {ENTRY_PAGE: page, ASSET_OWNER: ASSET_ASSEMBLY,
                     first: (STYLES_START + "['a.css'];").splitlines(),
                     second: ['unrelated();']}
        self.assertEqual(set(declarations(exact, documents)), {first})
        for assignment in ("['b.css'];", "computedStyles();"):
            with self.subTest(assignment=assignment):
                documents[second] = (STYLES_START + assignment).splitlines()
                self.assertEqual(declarations(exact, documents), {})
        documents[ENTRY_PAGE] = [page[0], page[2], page[1]]
        self.assertEqual(set(declarations(exact, documents)), {first})

    def test_strict_asset_audit_requires_the_exact_runner_and_policy_tuple(self):
        from manifest_observations import (AUDIT_RUNNER, BOOT_PREREQUISITE_VM, NAMED_VM_INPUTS, QUAL_MANIFEST,
                                           STRICT_BATCH_VM, STRICT_LANDED_VM, bound_asset_audit_inputs)
        runner='tools/qualification/eveos_named_unittest.py'
        catalog='tools/dex/qualification_observations.json'
        for pins in (STRICT_LANDED_VM,STRICT_BATCH_VM,BOOT_PREREQUISITE_VM):
            self.assertIs(bound_asset_audit_inputs(pins,command=True),pins)
            self.assertIsNone(bound_asset_audit_inputs(pins,command=False))
            for path in (AUDIT_RUNNER,QUAL_MANIFEST,runner,catalog):
                with self.subTest(pins=pins[runner],path=path):
                    self.assertIsNone(bound_asset_audit_inputs(dict(pins,**{path:'0'*40}),command=True))
                    self.assertIsNone(bound_asset_audit_inputs({k:v for k,v in pins.items() if k!=path},command=True))
        self.assertIsNone(bound_asset_audit_inputs(
            dict(STRICT_LANDED_VM,**{runner:STRICT_BATCH_VM[runner]}),command=True))
        for path in ('tools/audit/runtime-asset-graph.js','tools/audit/sync-runtime-asset-versions.js'):
            self.assertIsNone(bound_asset_audit_inputs(
                dict(BOOT_PREREQUISITE_VM,**{path:STRICT_BATCH_VM[path]}),command=True))
        self.assertIs(bound_asset_audit_inputs(NAMED_VM_INPUTS,command=True),NAMED_VM_INPUTS)

    def test_crossings_match_pairwise_definition_including_deletions_and_insertions(self):
        from asset_discovery import crossed_registrations
        from itertools import permutations

        prior = 'abcde'
        for after in permutations('acdef'):
            expected = {x for x in prior if x in after and any(
                (prior.index(x)<prior.index(y)) != (after.index(x)<after.index(y))
                for y in prior if y in after)}
            rows = crossed_registrations(prior,after,set(after))
            self.assertEqual([r['path'] for r in rows],[x for x in prior if x in expected])
            for row in rows:
                self.assertNotEqual(prior.index(row['path'])<prior.index(row['crossedPath']),
                                    row['successorRank']<row['crossedSuccessorRank'])

    def test_native_boot_reassessment_binds_crossings_and_page_loss(self):
        from asset_discovery import written_boot_registration_continuity, boot_registration_reassessments
        from manifest_observations import ENTRY_PAGE, VM_TAIL
        from types import SimpleNamespace

        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root=fixture.root

        def commit(page):
            if page is None:
                (root/ENTRY_PAGE).unlink()
            else:
                fixture.write(ENTRY_PAGE,''.join(f'<script src="{p}"></script>' for p in page).encode())
            fixture.git('add','--',ENTRY_PAGE,'js','tools/dex')
            fixture.git('commit','-qm','boot')
            return snapshot(root)[0]

        parts=['js/config/manifest/scripts.parts/'+name+'.js' for name in 'abcd']
        names=[*parts,*VM_TAIL]
        for path in names:
            fixture.write(path,('// '+path).encode())
        for name in ('advisory_query.py','asset_discovery.py','manifest_observations.py'):
            fixture.write('tools/dex/'+name,Path(__file__).with_name(name).read_bytes())
        before=commit(names)
        after=commit([*reversed(parts[:3]),*names[3:]])
        view=SimpleNamespace(paths={p:p for p in names},rows={p:dict(path=p) for p in names})
        delta=written_boot_registration_continuity(root,before,after)
        self.assertFalse(delta['findings'])
        self.assertEqual(delta['validPlacementCount'],len(names))
        jobs=boot_registration_reassessments(delta,view,view,{})
        self.assertEqual([j[0] for j in jobs],parts[:3])
        for row in delta['orderChanges']:
            self.assertEqual(row['predecessorRelationship']['crossedOrdinal'],names.index(row['crossedPath'])+1)
            self.assertFalse(row['relationshipRetirementAuthorityEstablished'])
        added,missing,orphan=(parts[0].replace('a.js',n+'.js') for n in ('new','missing','orphan'))
        for path in (added,missing):
            fixture.write(path,b'// candidate')
            view.paths[path]=path
            view.rows[path]=dict(path=path)
        view.paths[ENTRY_PAGE]=ENTRY_PAGE
        view.rows[ENTRY_PAGE]=dict(path=ENTRY_PAGE)
        successor=commit([added,orphan,*names])
        more=written_boot_registration_continuity(root,before,successor)
        self.assertEqual(more['orderChanges'],[])
        self.assertEqual(more['expectedCount'],len(names))
        self.assertEqual({r['path']:r['state'] for r in more['successorAdditions']},
                         {added:'NEW_WRITTEN_REGISTRATION',missing:'MISSING_WRITTEN_REGISTRATION',
                          orphan:'TARGET_NOT_TRACKED_REGULAR_FILE'})
        self.assertEqual({j[0] for j in boot_registration_reassessments(more,view,view,{})},
                         {added,missing,ENTRY_PAGE})
        fixture.git('rm','-q',added,missing)
        lost=written_boot_registration_continuity(root,after,commit(None))
        self.assertIsNone(lost['successorPageRevision'])
        self.assertEqual({j[0] for j in boot_registration_reassessments(lost,view,view,{})},set(names))
        self.assertFalse(lost['wholeAssessmentCarried'])

    def test_inverse_use_binds_peer_changes_and_marks_incomplete_ownership(self):
        from manifest_observations import (ENTRY_PAGE, CHUNK_START, ASSET_OWNER, ASSET_ASSEMBLY,
            CHUNK_ASSEMBLY, CHUNK_LOADER, POLICY, READERS, asset_use_candidates, boot_population, declarations)

        first,peer,target='first.js','peer.js','target.js'
        reader,pin=READERS['script-chunk']
        paths=[first,peer,CHUNK_LOADER,ASSET_OWNER,reader]
        exact={p:dict(mode='100644',oid=p) for p in [*paths,ENTRY_PAGE,target,POLICY]}
        exact[reader]['oid']=pin
        chunk=(CHUNK_START+"['target.js']);").splitlines()
        docs={ENTRY_PAGE:[f'<script src="{p}"></script>' for p in paths],first:chunk,peer:chunk,
              CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY}
        def read():
            known=declarations(exact,docs)
            boot=boot_population(exact,docs,known)
            return list(asset_use_candidates(target,exact,known,boot))
        rows=read()
        self.assertEqual(len(rows),2)
        for row in rows:
            self.assertEqual(row['duplicateDeclaredOwners'],[first,peer])
            self.assertTrue(set(paths)<=row['dependencies'].keys())
            self.assertEqual(row['ownershipPopulation'],'LITERAL_PEERS')
        docs[peer]=['unknown()']
        exact[peer]=dict(mode='100644',oid='changed')
        held,=read()
        self.assertEqual(held['ownershipPopulation'],'OPAQUE')
        self.assertEqual(held['dependencies'][peer]['oid'],'changed')
        self.assertFalse(held['runtimeLoadingEstablished'] or held['wholeClauseCarried'])

    def test_unsupported_registrations_do_not_claim_written_correspondence(self):
        import json
        from asset_discovery import written_boot_registration_delta
        from manifest_observations import ENTRY_PAGE, VM_MARKER, VM_TAIL, checked_vm_evaluation

        a='js/config/manifest/scripts.parts/first.js'
        names=[a,*VM_TAIL]
        objects={p:format(i,'040x') for i,p in enumerate([*names,ENTRY_PAGE],1)}
        rows=[[p,objects[p]] for p in names]
        raw=VM_MARKER+json.dumps(rows).encode()
        page=[f'<script src="{p}"></script>' for p in names]
        variants=['<base href="other/">',f'<script defer src="{a}"></script>']
        for url in ('./'+a,a+'#again','js/../'+a,a.upper(),a.replace('first','%66irst')):
            variants.append(f'<script src="{url}"></script>')
        for extra in variants:
            with self.subTest(extra=extra):
                after=[extra,*page]
                delta=written_boot_registration_delta(page,after,set(names),set(names))
                self.assertTrue(any(r['path']==a and 'REMOVED' not in r['state'] for r in delta['findings']))
                if 'defer' not in extra:
                    self.assertEqual({r['state'] for r in delta['findings']},{'UNSUPPORTED_WRITTEN_PAGE'})
                    self.assertEqual(delta['validPlacementCount'],0)
                phase=checked_vm_evaluation(raw,objects,after)
                self.assertEqual(phase['writtenBrowser']['status'],'UNSUPPORTED_WRITTEN_REGISTRATION')
                self.assertEqual([[r['path'],r['revision']] for r in phase['orderedSources']],rows)

    def test_vm_source_order_does_not_prove_browser_order_or_payload_execution(self):
        from manifest_observations import VM_TAIL, READERS, manifest_vm_file_uses

        a,b,c=('js/config/manifest/scripts.parts/'+x+'.js' for x in 'abc')
        sources=[dict(path=p,revision=str(i)*40) for i,p in enumerate([c,b,a,*VM_TAIL],1)]
        browser=dict(status='DIFFERENT_WRITTEN_ORDER',revision='f'*40,orderedParts=[a,b,c])
        phase=dict(scope='NATIVE_ASSET_AUDIT_VM_SOURCE_ONLY',binding='EXACT_EVALUATED_GIT_BLOB',
                   orderedSources=sources,writtenBrowser=browser)
        routes={(s['path'],s['revision']):dict(role='declaration',reader=READERS['script-chunk'][0],
                scope='WRITTEN_LOADER_ROUTE_ONLY',assemblySha256='b'*64,
                firstOrdinal=start,lastOrdinal=end)
                for s,(start,end) in zip(sources,[(5,6),(3,4),(1,2)])}
        def uses(data=phase,index=routes):
            evidence={'a'*64:dict(assetVersionAudit=dict(manifestVmEvaluation=data))}
            rows=manifest_vm_file_uses(evidence,index)
            self.assertEqual(len(rows),6)
            return {p:observations[0]['rangeComparison'] for (p,_),observations in rows.items()
                    if 'rangeComparison' in observations[0]}
        spans=uses()
        self.assertEqual([(spans[p]['writtenFirst'],spans[p]['projectedFirst']) for p in (a,b,c)],
                         [(1,5),(3,3),(5,1)])
        self.assertTrue(all(s['crossedPeer'] for s in spans.values()))
        self.assertFalse(any(s['actualVmPayloadObserved'] or s['browserExecutionEstablished'] for s in spans.values()))
        for patch in (dict(status='MATCH'),dict(status='UNSUPPORTED_WRITTEN_REGISTRATION'),
                      dict(orderedParts=[a,b]),dict(orderedParts=[a,a,c])):
            self.assertEqual(uses(dict(phase,writtenBrowser=dict(browser,**patch))),{})
        for patch in (dict(firstOrdinal=6),dict(assemblySha256='c'*64),dict(scope='OTHER')):
            key=next(iter(routes))
            self.assertEqual(uses(index={**routes,key:dict(routes[key],**patch)}),{})
        self.assertEqual(uses(dict(phase,orderedSources=[dict(sources[0],revision='d'*40),*sources[1:]])),{})

    def test_named_runner_requires_the_import_and_preserves_older_command_owners(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from manifest_observations import AUDIT_INPUTS, BOUND_AUDITS, NAMED_VM_INPUTS
        from named_case_evidence import advisory_boot_declaration

        target='js/config/manifest/scripts.parts/00-core.js'
        cell=dict(path=target,revision='a'*40,advisory=dict(writtenLoaderRoute=dict(
            role='declaration',scope='WRITTEN_LOADER_ROUTE_ONLY')))
        view=SimpleNamespace(commit='head',tree='tree')
        def state(inputs):
            audit=dict(inputs=inputs,scope='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY',executions=1,
                       commandAttestation='BOUND_EXECUTED_ARGV',logSha256='b'*64,
                       declarations=[dict(path=target,revision='a'*40,checked=201,relationshipsSha256='c'*64)])
            gate=dict(commit='head',tree='tree',assetVersionAudit=audit,reportSha256='d'*64,
                      scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',recordedOutcome='EXECUTED_PASS',
                      releaseQualification=False,commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION'))
            entries={p:SimpleNamespace(mode='100644',oid=r) for p,r in inputs.items()}
            with patch('unittest_observations.named_fixture_engineering_gates',return_value=[gate]):
                return advisory_boot_declaration(view,cell,entries)['state']

        self.assertEqual(state(AUDIT_INPUTS),'NO_BOUND_SHARED_VERSION_AUDIT')
        for complete in BOUND_AUDITS:
            self.assertEqual(state(complete),'EXACT_SHARED_VERSION_AUDIT')
        for path in NAMED_VM_INPUTS:
            for variant in ({p:v for p,v in NAMED_VM_INPUTS.items() if p!=path},
                            {**NAMED_VM_INPUTS,path:'e'*40}):
                self.assertEqual(state(variant),'NO_BOUND_SHARED_VERSION_AUDIT')
