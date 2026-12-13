"""Synthetic controls for signed admission and exact evidence publication."""
from contextlib import closing
import errno
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from admission_registry import NAMESPACES, persist, register, verify_registration, verify_signatures
from cell_review import canonical, sha


def signed_registry_fixture(root, result, contents, *, registration=register):
    """Run the production signature and persistence paths with ephemeral test keys."""
    signatures, rules = {}, []
    names = dict(producer='packet.json',reviewer='review.json',admitter='authority.json')
    for role,namespace in NAMESPACES.items():
        key, artifact = root/role,root/names[role]
        subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(key)],check=True,capture_output=True)
        public = ' '.join(key.with_suffix('.pub').read_text('ascii').split()[:2])
        rules.append(f'{result[role]} namespaces="{namespace}" {public}\n')
        artifact.write_bytes(contents[role])
        subprocess.run(['ssh-keygen','-Y','sign','-f',str(key),'-n',namespace,str(artifact)],
                       check=True,capture_output=True)
        signatures[role]=artifact.with_suffix('.json.sig')
    allowed=root/'allowed_signers'
    allowed.write_text(''.join(rules),encoding='ascii')
    signer_pin=sha(allowed.read_bytes())
    registry=root/'registered.sqlite'
    anchor=root/'anchor.json'
    identity=canonical(dict(schema='eveos.dex.registry-anchor.v1',registryId='fixture-registry',
                            registryPath=str(registry),allowedSignersSha256=signer_pin))
    anchor.write_bytes(identity)
    out=root/'export.json'
    repo=root/'isolated-source'
    repo.mkdir()
    args=SimpleNamespace(repo=repo,packet=root,review_evidence=root,authority=root/names['admitter'],
        **{role+'_signature':path for role,path in signatures.items()},registry=registry,out=out,
        registry_anchor=anchor,registry_anchor_sha256=sha(identity),allowed_signers=allowed,
        allowed_signers_sha256=signer_pin,expected_registry_head='EMPTY')
    exported_pin=registration(args,result)
    body=out.read_bytes()
    if sha(body)!=exported_pin:
        raise AssertionError('Synthetic registry export differs from its receipt')
    exported=json.loads(body)
    trust=(registry,anchor,sha(identity),allowed,signer_pin,exported['registryReceiptSha256'])
    return exported,trust


class AdmissionRegistryTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ssh-keygen'),'OpenSSH is unavailable')
    def test_current_and_historical_packet_receipt_boundary(self):
        from cohort_packet import packet_receipts
        from cell_review import sha
        from unittest.mock import patch

        with TemporaryDirectory() as path:
            root=Path(path).resolve()
            self.assertEqual(packet_receipts(root,{}),[])
            files=sorted((sha(data),data) for data in (b'first',b'second'))
            pins=[digest for digest,_ in files]
            with patch('runtime_statement_evidence.read_receipts',side_effect=AssertionError('unexpected read')):
                for invalid in ('string', [None], ['../other'], ['a'*64]*65):
                    with self.assertRaisesRegex(ValueError,'Invalid execution receipt'):
                        packet_receipts(root,dict(executionReceipts=invalid))
            (root/'execution').mkdir()
            for digest,data in files:
                (root/'execution'/(digest+'.json')).write_bytes(data)
            self.assertEqual(packet_receipts(root,dict(executionReceipts=pins)),files)
            for invalid in (pins[::-1],pins[:1]*2):
                with self.assertRaisesRegex(ValueError,'digest mismatch|Duplicate runtime receipt'):
                    packet_receipts(root,dict(executionReceipts=invalid))
            (root/'execution'/(pins[0]+'.json')).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'digest mismatch'):
                packet_receipts(root,dict(executionReceipts=pins))

    def test_role_keys_and_exact_signed_artifacts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            contents = {role:('synthetic exact '+role).encode() for role in NAMESPACES}
            pins = dict(producer='packetSha256',reviewer='reviewSha256',admitter='authoritySha256')
            result = {key:sha(contents[role]) for role,key in pins.items()}
            result.update({role:'fixture-'+role for role in NAMESPACES})
            signatures, public = {}, {}
            for role,namespace in NAMESPACES.items():
                key, artifact = root/role,root/(role+'.txt')
                subprocess.run(['ssh-keygen','-q','-t','ed25519','-N','','-f',str(key)],check=True,capture_output=True)
                public[role] = key.with_suffix('.pub').read_text('ascii').split()[:2]
                artifact.write_bytes(contents[role])
                subprocess.run(['ssh-keygen','-Y','sign','-f',str(key),'-n',namespace,str(artifact)],
                               check=True,capture_output=True)
                signatures[role] = artifact.with_suffix('.txt.sig')
            trust = root/'signers'
            def pin(row_keys):
                trust.write_text(''.join(f'{result[role]} namespaces="{NAMESPACES[role]}" {" ".join(row_keys[role])}\n'
                                        for role in NAMESPACES),encoding='ascii')
                return sha(trust.read_bytes())

            allowed = pin(public)
            proof = verify_signatures(result,contents,trust,allowed,signatures)
            self.assertEqual(len(proof['signatures']),3)
            swapped = dict(signatures,reviewer=signatures['producer'])
            with self.assertRaisesRegex(ValueError,'not authorized for role: reviewer'):
                verify_signatures(result,contents,trust,allowed,swapped)
            with self.assertRaisesRegex(ValueError,'signer source digest'):
                verify_signatures(result,contents,trust,'0'*64,signatures)
            alias_artifact = root/'alias.txt'
            alias_artifact.write_bytes(contents['admitter'])
            subprocess.run(['ssh-keygen','-Y','sign','-f',str(root/'producer'),'-n',NAMESPACES['admitter'],str(alias_artifact)],
                           check=True,capture_output=True)
            aliased = pin(dict(public,admitter=public['producer']))
            with self.assertRaisesRegex(ValueError,'distinct signing keys'):
                verify_signatures(result,contents,trust,aliased,dict(signatures,admitter=root/'alias.txt.sig'))

    @unittest.skipUnless(shutil.which('ssh-keygen'),'OpenSSH is unavailable')
    def test_registration_recovers_export_failure_and_lost_acknowledgment(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            contents={role:('disposable exact '+role).encode() for role in NAMESPACES}
            pins=dict(producer='packetSha256',reviewer='reviewSha256',admitter='authoritySha256')
            result={key:sha(contents[role]) for role,key in pins.items()}
            result.update({role:'fixture-'+role for role in NAMESPACES})
            result.update(commit='b'*40,cells=[dict(id='fixture-cell',revision='a'*40)])
            link=os.link

            def interrupted_then_retry(args,expected):
                def state():
                    with closing(sqlite3.connect(args.registry)) as db:
                        return db.execute('SELECT receipt,predecessor FROM ancestry').fetchall()
                unavailable=OSError(errno.ENOTSUP,'Synthetic hard links unavailable')
                with patch('cohort_admission.os.link',side_effect=unavailable), self.assertRaises(OSError) as refusal:
                    register(args,expected)
                self.assertIs(refusal.exception,unavailable)
                self.assertFalse(args.out.exists())
                self.assertEqual(list(root.glob('.dex-cohort-*')),[])
                prior=state()
                self.assertEqual(len(prior),1)
                self.assertEqual(prior[0][1],'EMPTY')

                def publish_without_ack(source,target):
                    link(source,target)
                    raise InterruptedError('Synthetic acknowledgment lost after publication')

                with patch('cohort_admission.os.link',side_effect=publish_without_ack):
                    with self.assertRaisesRegex(InterruptedError,'acknowledgment lost'):
                        register(args,expected)
                original=args.out.read_bytes()
                identity=args.out.stat()
                self.assertEqual(json.loads(original)['registryReceiptSha256'],prior[0][0])
                self.assertEqual(register(args,expected),sha(original))
                self.assertTrue(os.path.samestat(identity,args.out.stat()))
                self.assertEqual(args.out.read_bytes(),original)
                self.assertEqual(state(),prior)
                self.assertEqual(list(root.glob('.dex-cohort-*')),[])
                return sha(original)

            exported,trust=signed_registry_fixture(root,result,contents,registration=interrupted_then_retry)
            verify_registration(result,exported,trust)

    def test_producer_binding_rejects_a_redirect_even_with_exact_bytes(self):
        from producer_batches import publish_once
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            owned,redirect=root/'owned.json',root/'redirected.json'
            publish_once(owned,b'exact bound receipt')
            inode=owned.stat()
            publish_once(owned,b'exact bound receipt')
            self.assertTrue(os.path.samestat(inode,owned.stat()))
            with self.assertRaisesRegex(ValueError,'Existing producer run binding differs'):
                publish_once(owned,b'different receipt')
            try:
                redirect.symlink_to(owned)
            except OSError as error:
                self.skipTest(f'Symlinks are unavailable on the fixture volume: {error}')
            with self.assertRaisesRegex(ValueError,'exact canonical path'):
                publish_once(redirect,b'exact bound receipt')
            self.assertTrue(redirect.is_symlink())
            self.assertEqual(owned.read_bytes(),b'exact bound receipt')

    def test_manifest_intake_checks_exact_evaluators_with_legacy_compatibility(self):
        from producer_batches import EVALUATOR, EVALUATOR_OBJECTS, LEGACY_OWNER_COUNTS, LEGACY_SCHEMA, SCHEMA, manifest_cohorts
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve(); manifest=root/'producer-packets.json'
            source=SimpleNamespace(ledger=dict(commit='a'*40,tree='b'*40),digest='c'*64,
                exact={path:dict(mode='100644',oid=f'{index:040x}') for index,path in enumerate(EVALUATOR_OBJECTS,1)})
            pins={path:row['oid'] for path,row in source.exact.items()}
            packet=dict(path='producer-00001',cells=1,packetSha256='d'*64,scopeSha256='e'*64)
            def read(schema,owners):
                raw=canonical(dict(schema=schema,complete=True,**source.ledger,ledgerSha256=source.digest,
                                   packets=[packet],orderedIdentitiesSha256='1'*64,evaluatorObjects=owners))
                manifest.write_bytes(raw)
                return manifest_cohorts(root,sha(raw),source)
            returned=([(root/packet['path'],packet['packetSha256'],packet['scopeSha256'],packet['cells'])],'1'*64)
            self.assertEqual(read(SCHEMA,pins),returned)
            with self.assertRaisesRegex(ValueError,'evaluator objects differ'):
                read(SCHEMA,dict(pins,**{EVALUATOR_OBJECTS[-1]:'0'*40}))
            with self.assertRaisesRegex(ValueError,'evaluator objects differ'):
                read(SCHEMA,{path:pins[path] for path in EVALUATOR_OBJECTS[:-1]})
            with self.assertRaisesRegex(ValueError,'pinned publisher generation'):
                read(LEGACY_SCHEMA,pins)
            for count in (2,3,4):
                legacy=next(oid for oid,size in LEGACY_OWNER_COUNTS.items() if size==count)
                source.exact[EVALUATOR]['oid']=pins[EVALUATOR]=legacy
                recorded={path:pins[path] for path in EVALUATOR_OBJECTS[:count]}
                self.assertEqual(read(LEGACY_SCHEMA,recorded),returned)
                with self.assertRaisesRegex(ValueError,'evaluator objects differ'):
                    read(LEGACY_SCHEMA,dict(recorded,**{EVALUATOR_OBJECTS[count-1]:'0'*40}))
                with self.assertRaisesRegex(ValueError,'pinned publisher generation'):
                    read(SCHEMA,pins)

    def test_registry_reconciles_manifest_metadata_with_replayed_packet(self):
        from cell_registry import assessment_rows
        from cohort_packet import ROLE_PACKET
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            packet=dict(schema=ROLE_PACKET,ledgerSha256='a'*64,scopeSha256='b'*64,cells=[])
            pin='c'*64
            with patch('cell_registry.verified_packet',return_value=(packet,{})) as replay:
                for manifest_scope, count in (('d'*64,0),('b'*64,1)):
                    with self.assertRaisesRegex(ValueError,'scope or cell count differs'):
                        assessment_rows(root,'e'*40,root/'ledger.json',None,
                                        [(root/'packet',pin,manifest_scope,count)],'a'*64)
                self.assertEqual(replay.call_count,2)

    def test_registry_refuses_readable_truncated_completed_scoped_manifest(self):
        from cell_registry import build
        from test_producer_batches import ProducerBatchTest
        fixture=ProducerBatchTest();self.addCleanup(fixture.doCleanups);fixture.setUp()
        selected=['tools/dex/producer_methods.py','tools/dex/producer_batches.py',
                  'tools/fixtures/catalog.json','tools/fixtures/run.py']
        result=fixture.execute(cells=selected)
        self.assertEqual((result['scopeCells'],result['producerRecordsAdded'],len(result['packets'])),(4,40,2))
        path=fixture.output/'producer-packets.json'
        original=path.read_bytes()
        manifest=json.loads(original)
        args=(fixture.repo,fixture.head,fixture.ledger,sha(fixture.ledger.read_bytes()))
        prior=build(*args,fixture.root/'complete-scope.sqlite3',
                    producer_runs=[(fixture.output,result['producerManifestSha256'])])
        self.assertEqual(sum(prior['producerClauses'].values()),40)
        self.assertGreater(prior['unassessedClauses'],0) # sampled scope, not whole-population completion
        changed=canonical(dict(manifest,packets=manifest['packets'][:-1]))
        target=fixture.root/'truncated-scope.sqlite3'
        path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError,'exact ordered population'):
            build(*args,target,producer_runs=[(fixture.output,sha(changed))])
        self.assertFalse(target.exists())
        path.write_bytes(original)
        again=build(*args,fixture.root/'replayed-scope.sqlite3',producer_runs=[(fixture.output,result['producerManifestSha256'])])
        self.assertEqual(again['producerClauses'],prior['producerClauses'])

    def test_atomic_idempotence_and_cross_output_conflict(self):
        with TemporaryDirectory() as directory:
            path = Path(directory).resolve()/'admissions.sqlite'
            row = dict(id='fixture-cell',revision='a'*40)
            result = dict(commit='b'*40,cells=[row])
            first = persist(path,result,{'synthetic':'original scoped authority'})
            self.assertEqual(first,persist(path,result,{'synthetic':'original scoped authority'}))
            added = dict(id='different-cell',revision='1'*40)
            with self.assertRaisesRegex(ValueError,'different receipt already covers'):
                persist(path,dict(result,cells=[added,row]),{'synthetic':'competing authority'})
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('SELECT count(*) FROM admissions').fetchone(),(1,))
                self.assertEqual(db.execute('SELECT count(*) FROM cells').fetchone(),(1,))

    def test_anchored_replay_retention_and_replacement(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            path=root/'canonical.sqlite'
            row=dict(id='fixture-cell',revision='a'*40)
            result=dict(commit='b'*40,cells=[row])
            retained={str(index):f'synthetic signed payload {index}'.encode() for index in range(7)}
            kwargs=dict(anchor=b'synthetic test trust root',expected_head='EMPTY',retained=retained)
            first=persist(path,result,{'synthetic':True},**kwargs)
            self.assertEqual(first,persist(path,result,{'synthetic':True},**kwargs))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(dict(db.execute('SELECT name,body FROM signed_artifacts')),retained)
            path.unlink()
            with self.assertRaisesRegex(ValueError,'missing, rolled back or unanchored'):
                persist(path,result,{'synthetic':True},**dict(kwargs,expected_head=first['registryReceiptSha256']))


if __name__=='__main__':
    unittest.main()
