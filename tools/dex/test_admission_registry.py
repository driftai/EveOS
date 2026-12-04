"""Synthetic controls for signature separation and atomic admission replay."""
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import unittest

from admission_registry import NAMESPACES, persist, verify_signatures
from cell_review import canonical, sha


def signed_registry_fixture(root, result, contents):
    """Run the production signature and persistence paths with ephemeral test keys."""
    signatures, rules = {}, []
    for role,namespace in NAMESPACES.items():
        key, artifact = root/role,root/(role+'.json')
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
    retained={}
    proof=verify_signatures(result,contents,allowed,signer_pin,signatures,retained=retained)
    registered=persist(registry,result,proof,anchor=identity,expected_head='EMPTY',retained=retained)
    trust=(registry,anchor,sha(identity),allowed,signer_pin,registered['registryReceiptSha256'])
    return dict(result,**registered),trust


class AdmissionRegistryTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ssh-keygen'),'OpenSSH is unavailable')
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
