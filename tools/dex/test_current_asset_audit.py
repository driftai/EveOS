"""Exercise owned FAST child publication and readback in a disposable real Git fixture."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import current_asset_audit as audit
from cell_review import canonical, sha
from manifest_observations import (ASSET_ASSEMBLY, CHUNK_ASSEMBLY, CHUNK_START,
                                   STYLES_START, ENTRY_PAGE, VM_TAIL)
from snapshot import git, snapshot


class OwnedCurrentAssetAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = root = Path(cls.temp.name).resolve()
        source = Path(__file__).resolve().parents[2]
        for p in ('tools/audit/sync-runtime-asset-versions.js','tools/audit/owned-asset-audit-receipt.js',
                  'tools/audit/runtime-asset-graph.js','tools/smoke/helpers/quiet_child_suite.js',audit.FAST[1],audit.READER,*audit.DERIVED):
            (root/p).parent.mkdir(parents=True,exist_ok=True)
            if p == audit.READER:
                # The fixture disables autocrlf; match the reader's committed LF identity.
                (root/p).write_bytes((source/p).read_bytes().replace(b'\r\n',b'\n'))
            else:
                shutil.copyfile(source/p,root/p)
        scripts = {name:'node -e ""' for name in audit.STAGES}
        scripts.update({'test:guardrails':'npm run --silent test:guardrails:shared',
                        'test:guardrails:shared':'npm run --silent audit:asset-versions',
                        'audit:asset-versions':' '.join(audit.ARGV)})
        cls.write('package.json',json.dumps(dict(scripts=scripts)))
        cls.write('tools/qualification/eveos_qualification_manifest.v3.json',json.dumps({'gates':[{'id':'fast'},{'id':'dex-contracts'},{'id':'unused'}]}))
        cls.write('.gitignore','data/runtime/\n')
        parts = {}
        stats = 'js/modules/features/library/stats/stats-calc'
        for name,prefix,ends in (
                ('02-dashboard-categories.js','js/modules/ui/dashboard/categories/folder-view-v2.scope',('shared','links')),
                ('09-api-search.js','js/modules/features/api-search/api-cache',('shared','storage')),
                ('06-library-stats.js',stats,('shared.core','shared.origin','shared.utils','shared.metrics','shared'))):
            paths = [prefix+'.'+end+'.js' for end in ends]
            for p in paths: cls.write(p,'// fixture asset\n')
            part = 'js/config/manifest/scripts.parts/'+name
            cls.write(part,CHUNK_START+json.dumps(paths)+');\n')
            parts[part] = paths
        cls.write('css/fixture.css','body{}\n')
        cls.write(VM_TAIL[0],'\n'.join(CHUNK_ASSEMBLY)+'\n')
        cls.write(VM_TAIL[1],STYLES_START+'["css/fixture.css"];\n')
        cls.write(VM_TAIL[2],'\n'.join(ASSET_ASSEMBLY)+'\n')
        cls.write(ENTRY_PAGE,'\n'.join('<script src="'+p+'"></script>' for p in [*sorted(parts),*VM_TAIL]))
        git(root,'init','-q'); git(root,'config','core.autocrlf','false')
        git(root,'config','user.email','fixture@example.invalid'); git(root,'config','user.name','Fixture')
        git(root,'add','.')
        cls.command(['node',audit.ARGV[1],'--write'])
        git(root,'add','.'); git(root,'commit','-qm','fixture')
        cls.head,cls.tree,entries=snapshot(root)
        cls.objects={e.path:e.oid for e in entries}
        cls.pins={p:cls.objects[p] for p in ('package.json','tools/audit/sync-runtime-asset-versions.js',
                    'tools/audit/owned-asset-audit-receipt.js','tools/audit/runtime-asset-graph.js',
                    'tools/smoke/helpers/quiet_child_suite.js',audit.FAST[1])}
        cls.parent=root/'data/runtime/smoke-results/timed-qualification/affected-20261216T010203000000Z'
        cls.directory=cls.parent/'fast.child-reports'; cls.directory.mkdir(parents=True)
        cls.run_id=cls.parent.name+':'+str(uuid4())
        cls.env=dict(EVEOS_REQUIRE_FRESH_SMOKES='1',EVEOS_EVENT_BUS_OWNED_RUN=cls.run_id,
                     EVEOS_TIMED_CHILD_REPORT_DIR=str(cls.directory))
        result=cls.command(audit.FAST,cls.env)
        cls.log=cls.parent/'fast.log';cls.log.write_bytes(result.stdout)
        cls.sidecars={json.loads(p.read_bytes())['name']:p for p in cls.directory.glob('*.json')}
        if set(cls.sidecars)!={audit.NAME,'smoke-profile-fast'}:
            raise AssertionError('Actual scoped profile did not publish both owned receipts: '+repr(cls.sidecars))
        cls.saved={p:p.read_bytes() for p in cls.sidecars.values()}
        source_material=dict(head=cls.head,tree=cls.tree,status=[],workingChanges={})
        from tools.qualification import eveos_timed_qualification_execution as execution
        with patch.object(execution,'ROOT',root):
            collected=execution.nested_reports(cls.directory)
        if len(collected)!=2: raise AssertionError('Ordinary collector did not seal both receipts')
        cls.report=dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,
                        inputSourceMaterial=source_material,inputSourceFingerprint=sha(canonical(source_material).rstrip(b'\n')),
                        gates=[dict(gate='fast',status='PASS',execution='executed',exitCode=0,qualificationNpmScript=None,
                                    dependencies=[],commandEvidence=dict(logicalArgv=audit.FAST,freshSmokes=True,ownedRun=cls.run_id),
                                    log=cls.log.relative_to(root).as_posix(),logSha256=sha(result.stdout),
                                    nestedReports=collected)])
        cls.named={'namedDexOutcomes':{'outcomes':{'fixture.case':'PASS'},'wholeClauseCarried':False}}

    @classmethod
    def write(cls,p,value):
        target=cls.root/p; target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(value.encode() if isinstance(value,str) else value)

    @classmethod
    def command(cls,argv,extra=None):
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','NODE_','EVEOS_','NPM_'))}
        env.update(extra or {})
        result=subprocess.run(argv,cwd=cls.root,env=env,capture_output=True,timeout=90)
        if result.returncode: raise AssertionError(repr(result.stdout+result.stderr))
        return result

    @classmethod
    def summary(cls,p):
        raw=p.read_bytes(); doc=json.loads(raw)
        return dict(path=p.relative_to(cls.root).as_posix(),bytes=len(raw),sha256=sha(raw),
                    **{k:doc[k] for k in ('name','totalSeconds','results')})

    def setUp(self):
        self.addCleanup(self.restore)
        replacement=patch.object(audit,'OWNERS',self.pins);replacement.start();self.addCleanup(replacement.stop)
        self.current=deepcopy(self.report)

    def restore(self):
        for p,raw in self.saved.items(): p.write_bytes(raw)
        for p in self.directory.glob('*.json'):
            if p not in self.saved: p.unlink()
        git(self.root,'restore','--worktree','--','package.json')

    def read(self):
        return audit.enrich_fast_asset(self.root,self.head,self.parent/'report.json',self.current,self.named)

    def healthy(self):
        result=self.read()
        self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
        self.assertNotIn('assetManifestVmOnly',result)
        receipt=result['assetVersionAudit']
        self.assertEqual(receipt['scope'],'SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY')
        self.assertGreater(receipt['checked'],0)
        self.assertTrue(audit.matches_current_asset_binding(receipt))
        return receipt

    def rewrite(self,change):
        p=self.sidecars[audit.NAME]; doc=json.loads(self.saved[p]); change(doc)
        p.write_bytes(json.dumps(doc).encode())
        self.current['gates'][0]['nestedReports']=[self.summary(p) if r['name']==audit.NAME else r
                                                   for r in self.current['gates'][0]['nestedReports']]

    def reset(self):
        self.restore(); self.current=deepcopy(self.report)

    def test_actual_owned_fast_child_and_graph(self):
        self.assertEqual(self.healthy()['ownedRun'],self.run_id)
        raw=json.loads(self.saved[self.sidecars[audit.NAME]])['results'][0]['output']
        self.assertIn('RUNTIME_ASSET_VERSIONS_OK',raw)
        self.assertNotIn(b'RUNTIME_ASSET_VERSIONS_OK',self.log.read_bytes())

    def test_owned_runner_inherited_git_environment_and_restoration(self):
        from tools.qualification import eveos_timed_qualification_execution as execution
        inherited = dict(GIT_PAGER='cat', GIT_PYTHON_GIT_EXECUTABLE='git', GIT_PYTHON_REFRESH='quiet')
        base = {k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','NODE_','EVEOS_','NPM_'))}
        hostile = ({'GIT_INDEX_FILE':str(self.root/'.git/index')},
                   {'GIT_WORK_TREE':str(self.root)}, {'GIT_DIR':str(self.root/'.git')},
                   {'GIT_OBJECT_DIRECTORY':str(self.root/'.git/objects')})
        controls = [('clean',{},True),('inherited',inherited,True)]
        controls += [(key,{key:value},True) for key,value in inherited.items()]
        controls += [(next(iter(override)),{**inherited,**override},False) for override in hostile]
        controls.append(('restored',inherited,True))
        for index,(name,extra,expected) in enumerate(controls):
            with self.subTest(case=name):
                parent = self.parent.parent/f'affected-20261216T010204{index:06d}Z'
                parent.mkdir()
                with patch.object(os, 'environ', {**base,**extra}), patch.object(execution,'ROOT',self.root):
                    original = dict(os.environ)
                    gate = execution.run_gate(dict(label='fast',argv=audit.FAST),parent,
                        registry=execution.ProcessRegistry(),quiet=True,fresh_nested=True)
                    self.assertEqual(dict(os.environ),original)
                self.assertEqual((gate['status'],gate['exitCode']),('PASS',0))
                self.assertIn('commandEvidence',gate)
                self.assertIn('smoke-profile-fast',{r['name'] for r in gate['nestedReports']})
                owned = [r for r in gate['nestedReports'] if r['name']==audit.NAME]
                self.assertEqual(len(owned),int(expected))
                report = deepcopy(self.report); report['gates'] = [gate]
                result = audit.enrich_fast_asset(self.root,self.head,parent/'report.json',report,self.named)
                self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
                self.assertNotIn('assetManifestVmOnly',result)
                self.assertEqual('assetVersionAudit' in result,expected)
                if expected:
                    receipt = result['assetVersionAudit']
                    self.assertGreater(receipt['checked'],0)
                    self.assertEqual(receipt['ownedRun'],gate['commandEvidence']['ownedRun'])
        # Outside the exact owned fresh FAST invocation, inherited settings are not scrubbed.
        import sys
        parent = self.parent.parent/'environment-scope-control'; parent.mkdir()
        with patch.object(os, 'environ', {**base,**inherited}), patch.object(execution,'ROOT',self.root):
            gate = execution.run_gate(dict(label='fast',argv=[sys.executable,'-c',
                'import os; print(os.environ.get("GIT_PAGER"),os.environ.get("GIT_PYTHON_GIT_EXECUTABLE"),os.environ.get("GIT_PYTHON_REFRESH"))']),
                parent,registry=execution.ProcessRegistry(),quiet=True,fresh_nested=True)
        self.assertEqual(gate['status'],'PASS')
        self.assertNotIn('commandEvidence',gate)
        self.assertEqual((parent/'fast.log').read_text().strip(),'cat git quiet')

    def test_unavailable_inventory_and_restoration(self):
        self.healthy()
        with patch.object(audit,'inventory',side_effect=OSError('optional inventory unavailable')):
            result=self.read()
        self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
        self.assertNotIn('assetVersionAudit',result)
        self.assertFalse(result['assetManifestVmOnly']['assetRelationshipsEstablished'])
        self.healthy()

    def test_missing_invalid_stale_mixed_and_restoration(self):
        cases=[lambda d:d.update(ownedRun=self.parent.name+':'+str(uuid4())),
               lambda d:d['results'][0]['source'].update(tree='f'*40),
               lambda d:d['results'][0].update(outputSha256='f'*64),
               lambda d:d['results'][0].update(logicalArgv=[*audit.ARGV,'--write']),
               lambda d:d['results'][0].update(exitCode=1)]
        for change in cases:
            with self.subTest(change=change):
                self.rewrite(change);self.assertEqual(self.read(),self.named);self.reset();self.healthy()
        original=self.sidecars[audit.NAME]
        duplicate=self.directory/(audit.NAME+'-'+str(uuid4())+'.json')
        duplicate.write_bytes(self.saved[original]);self.assertEqual(self.read(),self.named);self.reset()
        original.unlink();self.assertEqual(self.read(),self.named);self.reset()
        self.sidecars[audit.NAME].write_bytes(b'{}');self.assertEqual(self.read(),self.named);self.reset()
        self.current['gates'][0]['logSha256']='f'*64;self.assertEqual(self.read(),self.named);self.reset()
        with patch.object(audit, '_CONVERGED', self.pins), patch.object(
                audit, 'OWNERS', {**self.pins, 'package.json':'f'*40}):
            self.assertTrue(audit.asset_owner_generation(self.pins))
            self.assertEqual(self.read(), self.named)
        with patch.object(audit,'OWNERS',{**self.pins,'package.json':'f'*40}):
            self.assertEqual(self.read(),self.named)
        self.healthy()
        with patch.object(audit,'inventory',return_value={}):
            with self.assertRaisesRegex(ValueError,'Declaration inventory differs'): self.read()
        self.healthy()

    def test_source_drift_never_becomes_vm_only(self):
        def unavailable(*args):
            self.write('package.json',(self.root/'package.json').read_bytes()+b' ')
            raise OSError('inventory unavailable')
        with patch.object(audit,'inventory',side_effect=unavailable):
            with self.assertRaisesRegex(ValueError,'Source changed during asset attribution'): self.read()
        self.reset();self.healthy()

    def test_standalone_or_dirty_child_does_not_publish(self):
        before=set(self.directory.glob('*.json'))
        self.command(audit.ARGV,self.env)
        self.assertEqual(set(self.directory.glob('*.json')),before)
        self.write('package.json',(self.root/'package.json').read_bytes()+b' ')
        npm=shutil.which('npm.cmd' if os.name=='nt' else 'npm')
        self.command([npm,'run','--silent','audit:asset-versions'],self.env)
        self.assertEqual(set(self.directory.glob('*.json')),before)
        self.reset();self.healthy()

    def test_current_generation_projection_is_not_historical_repin(self):
        from advisory_test_vitality import advisory_boot_declaration
        from asset_discovery import manifest_vm_file_uses
        receipt=self.healthy();self.assertTrue(audit.matches_current_asset_binding(receipt))
        for key in ('auditReceiptSha256','auditOutputSha256','ownedRun','auditBinding'):
            invalid=deepcopy(receipt);invalid.pop(key)
            self.assertFalse(audit.matches_current_asset_binding(invalid))
        declaration=receipt['declarations'][0]
        row=dict(path=declaration['path'],revision=declaration['revision'],advisory=dict(writtenLoaderRoute=dict(role='declaration',scope='WRITTEN_LOADER_ROUTE_ONLY')))
        entries={p:SimpleNamespace(mode='100644',oid=o) for p,o in self.objects.items()}
        gate=dict(commit=self.head,tree=self.tree,assetVersionAudit=receipt,reportSha256='d'*64,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',recordedOutcome='EXECUTED_PASS',releaseQualification=False,commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION'))
        view=SimpleNamespace(commit=self.head,tree=self.tree,summary={'advisory':{'nativeQualification':{'affectedEngineeringGates':[gate]}}})
        self.assertEqual(advisory_boot_declaration(view,row,entries)['state'],'EXACT_SHARED_VERSION_AUDIT')
        # A valid binding alone cannot vouch for a positive count or an intact report pin.
        for field, value in [('checked', 0), ('checked', True), ('relationshipsSha256', 'a' * 63)]:
            with self.subTest(field=field, value=value), patch.dict(declaration, {field: value}):
                self.assertEqual(advisory_boot_declaration(view, row, entries)['state'], 'NO_BOUND_SHARED_VERSION_AUDIT')
        with patch.dict(gate, reportSha256='not-a-report'):
            self.assertEqual(advisory_boot_declaration(view, row, entries)['state'], 'NO_BOUND_SHARED_VERSION_AUDIT')
        with patch.object(audit,'inventory',side_effect=OSError('optional')):
            vm=self.read()['assetManifestVmOnly']
        gate.pop('assetVersionAudit');gate['assetManifestVmOnly']=vm
        self.assertEqual(advisory_boot_declaration(view,row,entries)['state'],'NO_BOUND_SHARED_VERSION_AUDIT')
        self.assertEqual(manifest_vm_file_uses({'d'*64:gate}),{})
        invalid=deepcopy(receipt);invalid['inputs']['tools/audit/sync-runtime-asset-versions.js']='f'*40
        self.assertFalse(audit.matches_current_asset_binding(invalid))
        for derived in sorted(audit.DERIVED):
            self.assertEqual(receipt['inputs'][derived],self.objects[derived])  # bound to the audited head
            for wrong in (None,'','F'*40,'f'*39):
                invalid=deepcopy(receipt);invalid['inputs'][derived]=wrong
                self.assertFalse(audit.matches_current_asset_binding(invalid))
            invalid=deepcopy(receipt);invalid['inputs'].pop(derived)
            self.assertFalse(audit.matches_current_asset_binding(invalid))
        self.healthy()

    def test_combined_named_reader_calls_owned_enrichment(self):
        from qualification_log_evidence import combined_named_gate
        report=deepcopy(self.current)
        report.update(profile='affected',status='PASS',qualificationScope='partial',releaseEligible=False,
                      dependencyClosureComplete=True,metadata={'changedFiles':['fixture']},
                      expectedGates=2,observedGates=2,executedChecks=2,reusedChecks=0,
                      skippedChecks=[dict(gate='unused',reason='not selected by affected profile')])
        report['gates'].append(dict(gate='dex-contracts',status='PASS',execution='executed',exitCode=0))
        with patch('role_obligations.affected_dex_command',return_value={'selectionAttestation':'VERIFIED_AFFECTED_SELECTION'}),                 patch('named_unittest_evidence._dex_named_evidence',return_value=self.named):
            result=combined_named_gate(self.root,self.head,self.parent/'report.json',report)
            self.assertTrue(result['combinedNamedReadback']);self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
            self.assertGreater(result['assetVersionAudit']['checked'],0)
            with patch.object(audit,'inventory',side_effect=OSError('optional inventory unavailable')):
                result=combined_named_gate(self.root,self.head,self.parent/'report.json',report)
            self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
            self.assertNotIn('assetVersionAudit',result);self.assertIn('assetManifestVmOnly',result)
            self.sidecars[audit.NAME].unlink()
            result=combined_named_gate(self.root,self.head,self.parent/'report.json',report)
            self.assertEqual(result['namedDexOutcomes'],self.named['namedDexOutcomes'])
            self.assertNotIn('assetVersionAudit',result);self.assertNotIn('assetManifestVmOnly',result)
        self.reset();self.healthy()
