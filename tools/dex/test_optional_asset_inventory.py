"""An unavailable optional asset graph cannot erase independently sealed named outcomes."""
import json
import os
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from manifest_observations import ENTRY_PAGE, NAMED_VM_INPUTS, VM_MARKER, VM_TAIL
from named_unittest_evidence import ARGV, ARTIFACT, SCHEMA, report_named_evidence


class OptionalAssetInventoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name).resolve()
        run = root/'data/runtime/smoke-results/timed-qualification/affected-20261216T010203000000Z'
        (run/'dex-contracts.child-reports').mkdir(parents=True)
        self.report = run/'report.json'
        self.log = run/'guardrails.log'
        self.part = 'js/config/manifest/scripts.parts/fixture.js'
        self.asset = 'fixture.js'
        package = dict(scripts={'test:guardrails:shared':'npm run --silent audit:asset-versions',
                                'audit:asset-versions':'node tools/audit/sync-runtime-asset-versions.js'})
        for path in NAMED_VM_INPUTS:
            file = root/path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(package) if path == 'package.json' else 'tracked', encoding='utf-8')
        self.places = [[path, str(i)*40] for i,path in enumerate((self.part,*VM_TAIL),1)]
        pins = {**NAMED_VM_INPUTS, **dict(self.places), ENTRY_PAGE:'c'*40, self.asset:'d'*40}
        entries = [SimpleNamespace(path=path, oid=oid, mode='100644') for path,oid in pins.items()]
        self.raw = b'RUNTIME_ASSET_VERSIONS_OK (2 assets checked)\n'+VM_MARKER+json.dumps(self.places).encode()+b'\n'
        self.guard = dict(qualificationNpmScript='test:guardrails:shared',log=str(self.log.relative_to(root)),
                          commandEvidence=dict(logicalArgv=['npm.cmd' if os.name=='nt' else 'npm','run','--silent','test:guardrails:shared']))
        self.write_guard(self.raw)
        dex_log = b'-'*70+b'\nRan 1 test in 0.001s\n\nOK\n'
        (run/'dex-contracts.log').write_bytes(dex_log)
        self.artifact = run/'dex-contracts.child-reports'/ARTIFACT
        named = json.dumps(dict(schema=SCHEMA,logicalArgv=ARGV,testsRun=1,outcomes={'fixture.case':'PASS'})).encode()
        self.artifact.write_bytes(named)
        self.dex = dict(gate='dex-contracts',status='PASS',execution='executed',exitCode=0,
                        log=str((run/'dex-contracts.log').relative_to(root)),logSha256=sha256(dex_log).hexdigest(),
                        namedUnittestOutcomes=dict(name=ARTIFACT,bytes=len(named),sha256=sha256(named).hexdigest()))
        self.witness = dict(logicalArgv=ARGV,selectionAttestation='VERIFIED_AFFECTED_SELECTION')
        self.changed = False
        self.head = 'head'
        self.start(patch('snapshot.git',side_effect=self.git))
        self.start(patch('snapshot.snapshot',return_value=('head','tree',entries)))
        self.start(patch('unittest_observations.guardrail_named_cases',side_effect=lambda *args: {}))
        self.start(patch('named_unittest_evidence._written_name_correspondence',return_value=None))
        self.known = {self.part:dict(assets=(self.asset,))}
        self.graph = dict(graph=[[self.part,[self.asset]],[self.asset,[]]],reachable=[self.part,self.asset],
                          rows=[[self.part,[[0,self.asset,self.asset]]]])

    def start(self, replacement):
        value = replacement.start()
        self.addCleanup(replacement.stop)
        return value

    def git(self, _, cmd, *args):
        if cmd == 'rev-parse': return self.head.encode()
        if cmd == 'status': return b' M changed.js' if self.changed else b''
        path = args[0].split(':',1)[1]
        return b'' if path == ENTRY_PAGE else (self.root/path).read_bytes()

    def write_guard(self, raw):
        self.log.write_bytes(raw)
        self.guard['logSha256'] = sha256(raw).hexdigest()

    def read(self):
        return report_named_evidence(self.root,'head',self.report,[self.guard,self.dex],self.witness)

    def assert_named(self, received):
        self.assertEqual(received['namedDexOutcomes']['outcomes'],{'fixture.case':'PASS'})
        self.assertFalse(received['namedDexOutcomes']['wholeClauseCarried'])

    def assert_vm_only(self, received):
        self.assert_named(received)
        self.assertNotIn('assetVersionAudit',received)
        phase=received['assetManifestVmOnly']
        self.assertFalse(phase['assetRelationshipsEstablished'])
        self.assertNotIn('declarations',phase)
        self.assertNotIn('graphSha256',phase)
        self.assertEqual(phase['manifestVmEvaluation']['orderedSources'],
                         [dict(path=path,revision=oid) for path,oid in self.places])

    def test_inventory_unavailability_retains_named_and_vm_only(self):
        with patch('manifest_observations.inventory',side_effect=OSError('optional inventory unavailable')):
            self.assert_vm_only(self.read())
            self.write_guard(self.raw.split(VM_MARKER)[0])
            received=self.read()
            self.assert_named(received)
            self.assertNotIn('assetManifestVmOnly',received)
            self.assertNotIn('assetVersionAudit',received)

    def test_graph_process_or_decode_unavailability_is_not_relationship_credit(self):
        with patch('manifest_observations.inventory',return_value=self.known):
            for kwargs in (dict(side_effect=subprocess.TimeoutExpired('node',60)),dict(return_value=b'\xff'),
                           dict(return_value=b'{')):
                with self.subTest(kwargs=kwargs),patch('subprocess.check_output',**kwargs):
                    self.assert_vm_only(self.read())

    def test_full_graph_preserved_and_semantic_mismatch_refused(self):
        with patch('manifest_observations.inventory',return_value=self.known):
            with patch('subprocess.check_output',return_value=json.dumps(self.graph).encode()):
                received=self.read();self.assert_named(received)
                self.assertNotIn('assetManifestVmOnly',received)
                self.assertEqual(received['assetVersionAudit']['checked'],1)
            with patch('subprocess.check_output',return_value=json.dumps(dict(self.graph,rows=[])).encode()):
                with self.assertRaisesRegex(ValueError,'Declaration inventory differs'):
                    self.read()
            with patch('manifest_observations.inventory',side_effect=ValueError('Git object header mismatch')):
                with self.assertRaisesRegex(ValueError,'Git object header mismatch'):
                    self.read()

    def test_changed_source_is_refused_even_when_inventory_unavailable(self):
        with patch('manifest_observations.inventory',side_effect=OSError('optional inventory unavailable')):
            self.changed=True
            with self.assertRaisesRegex(ValueError,'Source changed during asset attribution'): self.read()
            self.changed=False;self.head='changed'
            with self.assertRaisesRegex(ValueError,'Source changed during asset attribution'): self.read()

    def test_malformed_or_unsealed_evidence_is_not_optional(self):
        with patch('manifest_observations.inventory',side_effect=OSError('optional inventory unavailable')) as inventory:
            for raw,reason in ((self.raw+VM_MARKER+b'[]\n','Ambiguous native manifest VM marker'),
                               (self.raw.replace(b'2 assets checked',b'0 assets checked'),'one exact asset-version'),
                               (self.raw.replace(self.places[0][1].encode(),b'f'*40),'source identity or population differs')):
                with self.subTest(reason=reason):
                    self.write_guard(raw)
                    with self.assertRaisesRegex(ValueError,reason): self.read()
            self.write_guard(self.raw);self.log.write_bytes(self.raw+b' ')
            with self.assertRaisesRegex(ValueError,'digest differs'): self.read()
            inventory.assert_not_called()
            self.write_guard(self.raw)
            self.artifact.write_bytes(b'{}')
            received=self.read()
            self.assertNotIn('namedDexOutcomes',received)
            self.assertIn('assetManifestVmOnly',received)
