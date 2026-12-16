"""Maintained test bodies; discovery remains in the original registered test classes."""
from pathlib import Path

def test_route_applicability_uses_correlated_exact_versions(self):
    from cell_review_policy import ROUTE_DATA_EXCLUSION, ROUTE_DATA_PATH, ROUTE_DATA_PINS, excludes_executable_scope
    from invalidation import registered_route_continuity

    resolver='tools/fixtures/storage/eveos_storage_fixture_inputs.py'
    server='tools/fixtures/storage/server.py'
    old={p:dict(mode='100644',oid=oid) for p,oid in ROUTE_DATA_PINS.items()}
    new={**old, ROUTE_DATA_PATH:dict(mode='100644',oid='d7bee60b9800eec7c7077a5252f1869055cb1f8c'),
         resolver:dict(mode='100644',oid='35a9c5ec23439da2c46e338203dec7b20291fa56')}
    def applicable(objects,path=ROUTE_DATA_PATH):
        return excludes_executable_scope(path,'100644',ROUTE_DATA_EXCLUSION,objects)
    self.assertTrue(applicable(old))
    self.assertTrue(applicable(new))
    for path in (ROUTE_DATA_PATH,resolver):
        self.assertFalse(applicable({**old,path:new[path]}))
    self.assertFalse(applicable({**new,server:dict(mode='100644',oid='0'*40)}))
    self.assertFalse(applicable(new,'js/modules/features/data-transfer/data-transfer.shared.restore.js'))
    policy={'tools/dex/cell_review_policy.py':dict(mode='100644',oid='a'*40)}
    continuity=registered_route_continuity(ROUTE_DATA_PATH,{**old,**policy},{**new,**policy})
    self.assertEqual((continuity['state'],continuity['wholeAssessmentCarried']),('REVIEW_REQUIRED',False))


def test_exact_current_successor_witness_and_refusals(self):
    from copy import deepcopy
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    from cell_review import canonical, sha
    import markdown_reference_evidence as owner
    from snapshot import git

    path='js/config/manifest/scripts.parts/06-library-stats.js'
    part='js/config/manifest/scripts.parts/12-existing-features.js'
    reader='js/script-loader.js'
    regular=lambda oid:dict(mode='100644',oid=oid)
    old=owner.BOOT_GUIDE_PINS
    successor=owner.CURRENT_BOOT_GUIDE_SUCCESSOR_PINS
    self.assertEqual(successor,{**old,
        'EveOS.html':'4529973b709f199081f0578f3505f103674644a3',
        part:'b8294344d4aac3fb2528f655d46cc7f5fd5516fd'})
    self.assertEqual(old['EveOS.html'],'f856ccc2ee55264a8afb4d4d1e79489107fa5cba')
    self.assertNotIn(part,old)
    with TemporaryDirectory() as folder:
        repo=Path(folder)
        git(repo,'init','-q')
        # Independent synthetic guide fixture, pinned to an actual Git blob.
        # The native replay exercises the unmodified production guide pin.
        raw=('\n'.join(('# Fixture','',*owner.CURRENT_BOOT_GUIDE_CLAIM))+'\n').encode()
        (repo/'guide.md').write_bytes(raw)
        oid=git(repo,'hash-object','-w','guide.md').decode().strip()
        exact={p:regular(v) for p,v in successor.items()}
        exact.update({owner.BOOT_GUIDE:regular(oid),path:regular('a'*40),
            owner.BOOT_GUIDE_EVALUATOR:regular('b'*40),owner.BOOT_GUIDE_MARKDOWN:regular('c'*40),owner.BOOT_GUIDE_ROUTE_EVALUATOR:regular('d'*40)})
        known=dict(kind='script-chunk',assets=[])
        def source(objects):
            verified=[]
            return SimpleNamespace(exact=deepcopy(objects),arguments=(repo,),
                verified=verified,verify_policy=verified.append)
        with patch.object(owner,'CURRENT_BOOT_GUIDE_REVISION',oid):
            current=source(exact)
            witness=owner.current_boot_guide_witness(current,path,known,reader)
            self.assertEqual(witness['scope'],'CURRENT_WRITTEN_BOOT_ROLE_ONLY')
            self.assertEqual(witness['lines'],[3,4,5])
            self.assertEqual(witness['inputs'][part],exact[part])
            shared={p:exact[p] for p in (owner.BOOT_GUIDE,*successor)}
            self.assertEqual(witness['claimSha256'],sha(canonical(dict(
                claim=owner.CURRENT_BOOT_GUIDE_CLAIM,lines=(3,4,5),inputs=shared))))
            self.assertEqual(set(current.verified),{owner.BOOT_GUIDE_EVALUATOR,owner.BOOT_GUIDE_MARKDOWN,owner.BOOT_GUIDE_ROUTE_EVALUATOR})
            self.assertFalse(witness['wholeClauseCarried'])
            self.assertFalse(witness['runtimeExecutionEstablished'])
            self.assertNotIn('contexts',witness)
            self.assertIsNone(owner.boot_guide_witness(current,reader))
            result=dict(dependencies=[],measurement={},observations={'documented-contract':dict(result='UNKNOWN')})
            owner.attach_boot_guide(current,reader,result,path=path,known=known)
            self.assertEqual(result['measurement']['currentWrittenBootGuide'],witness)
            self.assertIn(part,result['dependencies'])
            self.assertEqual(witness['inputs'][owner.BOOT_GUIDE_ROUTE_EVALUATOR],exact[owner.BOOT_GUIDE_ROUTE_EVALUATOR])
            self.assertEqual(result['observations']['documented-shared-boot-role']['result'],'PASS')
            self.assertEqual(result['observations']['documented-contract']['result'],'UNKNOWN')
            self.assertNotIn('written-boot-guide-responsibility',result['observations'])
            prior=source({**exact,'EveOS.html':regular(old['EveOS.html'])})
            previous=owner.current_boot_guide_witness(prior,path,known,reader)
            self.assertNotIn(part,previous['inputs'])
            self.assertNotEqual(previous['claimSha256'],witness['claimSha256'])
            self.assertNotEqual(previous['membershipSha256'],witness['membershipSha256'])
            invalid=[('EveOS.html',regular('0'*40)),('EveOS.html',dict(mode='100755',oid=successor['EveOS.html'])),
                (part,None),(part,regular('1'*40)),(part,dict(mode='100755',oid=successor[part])),
                (owner.BOOT_GUIDE,regular(owner.BOOT_GUIDE_REVISION)),(owner.BOOT_GUIDE,regular('2'*40)),
                (owner.BOOT_GUIDE,dict(mode='100755',oid=oid)),(reader,regular('3'*40)),
                ('js/style-loader.js',regular('4'*40)),('js/config/manifest.js',regular('5'*40)),
                (owner.BOOT_GUIDE_MARKDOWN,None),(owner.BOOT_GUIDE_ROUTE_EVALUATOR,None),(path,dict(mode='100755',oid=exact[path]['oid']))]
            for name,value in invalid:
                with self.subTest(name=name,value=value):
                    objects=deepcopy(exact)
                    if value is None: objects.pop(name)
                    else: objects[name]=value
                    refused=source(objects)
                    self.assertIsNone(owner.current_boot_guide_witness(refused,path,known,reader))
                    self.assertIsNone(owner.boot_guide_witness(refused,reader))
                    self.assertEqual(refused.verified,[])
                    # Warm claim caches do not bypass current exact inputs.
                    current.exact=objects
                    self.assertIsNone(owner.current_boot_guide_witness(current,path,known,reader))
            from advisory_loader_routes import _RUNTIME_BATCH_PAGE_PINS
            parsed={**exact,**{p:regular(oid) for p,oid in _RUNTIME_BATCH_PAGE_PINS.items()}}
            parsed_source=source(parsed)
            parsed_witness=owner.current_boot_guide_witness(parsed_source,path,known,reader)
            self.assertIsNotNone(parsed_witness)
            self.assertNotEqual(parsed_witness['claimSha256'],witness['claimSha256'])
            self.assertTrue(all(parsed_witness['inputs'][p]==parsed[p] for p in _RUNTIME_BATCH_PAGE_PINS))
            self.assertIsNone(owner.boot_guide_witness(parsed_source,reader))
            for p in _RUNTIME_BATCH_PAGE_PINS:
                parsed_source.exact={**parsed,p:regular('0'*40)}
                self.assertIsNone(owner.current_boot_guide_witness(parsed_source,path,known,reader))
            parsed_source.exact=parsed
            self.assertEqual(owner.current_boot_guide_witness(parsed_source,path,known,reader),parsed_witness)
            from advisory_loader_routes import _INITIALIZER_BATCH_PAGE_PINS
            initialized={**parsed,**{p:regular(oid) for p,oid in _INITIALIZER_BATCH_PAGE_PINS.items()}}
            initialized_source=source(initialized)
            initialized_witness=owner.current_boot_guide_witness(initialized_source,path,known,reader)
            self.assertIsNotNone(initialized_witness)
            self.assertNotEqual(initialized_witness['claimSha256'],parsed_witness['claimSha256'])
            self.assertTrue(all(initialized_witness['inputs'][p]==initialized[p] for p in _INITIALIZER_BATCH_PAGE_PINS))
            for p in _INITIALIZER_BATCH_PAGE_PINS:
                initialized_source.exact={**initialized,p:regular('0'*40)}
                self.assertIsNone(owner.current_boot_guide_witness(initialized_source,path,known,reader))
            part='js/config/manifest/scripts.parts/11-scraper.features.js'
            initialized_source.exact={**initialized,part:parsed[part]}
            self.assertIsNone(owner.current_boot_guide_witness(initialized_source,path,known,reader))
            initialized_source.exact=initialized
            self.assertEqual(owner.current_boot_guide_witness(initialized_source,path,known,reader),initialized_witness)
            current.exact=exact
            self.assertIsNone(owner.current_boot_guide_witness(current,path,known,'js/style-loader.js'))
            self.assertEqual(owner.current_boot_guide_witness(current,path,known,reader),witness)
