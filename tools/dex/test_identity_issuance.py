"""Exercise real signatures and atomic issuance only with disposable custody."""
from base64 import b64decode
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import json
import sys
import tempfile
import unittest

from cell_review import canonical, sha
from identity_issuance import inline_postimage, register_external, register_inline
from ledger import seed
from snapshot import git, snapshot


_ID = '11111111-1111-4111-8111-111111111111'


class Issuance(unittest.TestCase):
    def test_inline_exact_roundtrip_not_application(self):
        original = b'def greet():\n    return "hi"\n'
        post, evidence = inline_postimage(original, 'fixture.py', _ID, sha(original), maximum_lines=440)
        self.assertEqual(post[evidence['recoveryPrefixBytes']:], original)
        self.assertEqual(sha(post), evidence['postimageSha256'])
        self.assertEqual(evidence['linesShifted'], 1)
        self.assertFalse(evidence['applied'])
        shell = b"PAYLOAD='constant'\n"
        changed, shell_receipt = inline_postimage(shell, 'fixture.sh', _ID, sha(shell), maximum_lines=440)
        self.assertEqual(changed[shell_receipt['recoveryPrefixBytes']:], shell)
        with self.assertRaises(ValueError):
            shell = b"echo 'not a supported assignment'\n"
            inline_postimage(shell, 'fixture.sh', _ID, sha(shell), maximum_lines=440)
        for bad in (b'#!/python\n'+original, b'# coding: ascii\n'+original, b'x=1\n', b'\xff\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                inline_postimage(bad, 'fixture.py', _ID, sha(bad), maximum_lines=440)
        with self.assertRaises(ValueError):
            inline_postimage(original, 'fixture.py', _ID, sha(original), maximum_lines=2)

    @unittest.skipUnless(shutil.which('ssh-keygen'),'OpenSSH required')
    def test_disposable_signed_issue_rollback_retry(self):
        self.disposable_issue(inline=False)

    @unittest.skipUnless(shutil.which('ssh-keygen'),'OpenSSH required')
    def test_disposable_inline_interruption_and_exact_recovery(self):
        self.disposable_issue(inline=True)

    def disposable_issue(self, *, inline):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[3]) as folder:
            work = Path(folder).resolve()
            repo = work/'repo'; repo.mkdir()
            git(repo,'init','-q','--template=')
            (repo/'fixture.py').write_bytes(b'def greet():\n    return "hi"\n')
            git(repo,'add','fixture.py')
            git(repo,'-c','user.name=Fixture','-c','user.email=fixture@invalid',
                '-c','commit.gpgsign=false','commit','-qm','fixture')
            git(repo,'checkout','--detach','-q')
            commit, tree, entries = snapshot(repo)
            original = (repo/'fixture.py').read_bytes()
            target = repo/'fixture.py'
            post, _ = inline_postimage(original,'fixture.py',_ID,sha(original),maximum_lines=440)
            acknowledgment = 'RETAINED_DRAFT_SIDECAR' if inline else 'UNKNOWN'
            register = register_inline if inline else register_external
            ledger = work/'ledger.json'; ledger.write_bytes(canonical(seed(commit,tree,entries,{'fixture.py':_ID})))
            sidecar = work/'sidecar.json'
            sidecar.write_bytes(canonical(dict(schema='machine-spaces-draft-lineage-readback-v1',
                authority='DRAFT_NOT_ISSUED', physicalPermanentIdsIssued=0, commit=commit, tree=tree,
                currentLedgerSHA256=sha(ledger.read_bytes()), active=1, unknown=[] if inline else [dict(path="fixture.py",id=_ID)], unknownAncestry=int(not inline),
                preservedAuthenticatedDraftIds=int(inline), reservedAuthenticTombstones=0)))
            dbpath = work/'custody.sqlite3'
            allowed = work/'allowed_signers'
            anchor = work/'anchor.json'
            plan = work/'plan.json'
            roles = ('producer','reviewer','custodian')
            def ssh(*args):
                subprocess.run(['ssh-keygen',*args],capture_output=True,check=True,timeout=15)
            for role in roles:
                ssh('-q','-t','ed25519','-N','','-f',str(work/role))
            allowed.write_text(''.join(role+' '+(work/(role+'.pub')).read_text().strip()+'\n'
                                       for role in roles),encoding='ascii')
            anchor.write_bytes(canonical(dict(schema='eveos.dex.issuance-custody-anchor.v1',
                registryPath=str(dbpath),allowedSignersSha256=sha(allowed.read_bytes()),
                principals={r:r for r in roles}, **({"inlineCheckoutPath":str(repo)} if inline else {}))))
            pin = sha(anchor.read_bytes())
            row = dict(path='fixture.py', id=_ID, oid=entries[0].oid, mode='100644',
                       reason='LINE_SENSITIVE', ancestryAcknowledgment=acknowledgment, justification='Synthetic fixture only; retain exact line offsets.')
            approval = dict(schema='eveos.dex.external-identity-plan.v1',anchorSha256=pin,
                            ledgerSha256=sha(ledger.read_bytes()),sidecarSha256=sha(sidecar.read_bytes()),commit=commit,tree=tree,
                            expectedHead='EMPTY',rows=[row])
            if inline:
                row.update(reason='INLINE_STANDALONE_REVIEWED',preimageSha256=sha(original),
                           postimageSha256=sha(post),maximumLines=440)
                approval.update(schema='eveos.dex.inline-identity-plan.v1',checkoutPath=str(repo))
            def sign():
                plan.write_bytes(canonical(approval))
                sigs = {}
                for role in roles:
                    signed = work/(role+'.json')
                    signed.write_bytes(plan.read_bytes())
                    sig = signed.with_suffix('.json.sig')
                    sig.unlink(missing_ok=True)
                    ssh('-Y','sign','-f',str(work/role),'-n','eveos-dex-identity-issuance-'+role+'-v1',str(signed))
                    sigs[role] = sig
                return sigs
            sigs = sign()
            def issue():
                return register(repo,dbpath,anchor,pin,allowed,plan,
                                         sha(plan.read_bytes()),ledger,sidecar,sigs)
            with self.assertRaises(ValueError):
                issue()
            self.assertFalse(dbpath.exists())
            with closing(sqlite3.connect(dbpath)) as db, db:
                db.executescript("""
                  CREATE TABLE custody(singleton INTEGER PRIMARY KEY, anchor BLOB, head TEXT);
                  CREATE TABLE inline_intent(singleton INTEGER PRIMARY KEY,digest TEXT,body BLOB);
                  CREATE TABLE issuance_receipts(digest TEXT PRIMARY KEY, body BLOB);
                  CREATE TABLE issued_identities(id TEXT PRIMARY KEY,path TEXT UNIQUE,oid TEXT,mode TEXT,
                       receipt TEXT REFERENCES issuance_receipts(digest));
                  CREATE TRIGGER simulate_failure BEFORE INSERT ON issued_identities BEGIN
                    SELECT RAISE(ABORT,'fixture interruption');
                  END;
                """)
                db.execute("INSERT INTO custody VALUES (1,?,'EMPTY')",(anchor.read_bytes(),))
            with self.assertRaises(sqlite3.IntegrityError):
                issue()
            with closing(sqlite3.connect(dbpath)) as db, db:
                self.assertEqual(db.execute('SELECT count(*) FROM issuance_receipts').fetchone()[0],0)
                self.assertEqual(db.execute('SELECT head FROM custody').fetchone()[0],'EMPTY')
                self.assertEqual(db.execute('SELECT count(*) FROM inline_intent').fetchone()[0],int(inline))
                db.execute('DROP TRIGGER simulate_failure')
            if inline:
                self.assertEqual(target.read_bytes(),post)
                target.write_bytes(b'foreign bytes\n')
                with self.assertRaisesRegex(ValueError,'differs from both approved images'):
                    issue()
                target.write_bytes(post)
            cli = [sys.executable, '-B', str(Path(__file__).with_name('dex.py')),
                   ('register-inline-identity' if inline else 'register-external-identity'), '--repo', str(repo), '--registry', str(dbpath),
                   '--anchor', str(anchor), '--anchor-sha256', pin, '--allowed-signers', str(allowed),
                   '--plan', str(plan), '--plan-sha256', sha(plan.read_bytes()), '--ledger', str(ledger),
                   '--sidecar', str(sidecar)]
            for role in roles:
                cli += ['--'+role+'-signature', str(sigs[role])]
            result = json.loads(subprocess.check_output(cli, timeout=20))
            self.assertFalse(result['replay'])
            self.assertEqual(result['unknownAncestry'],int(not inline))
            self.assertEqual(target.read_bytes(),post if inline else original)
            with closing(sqlite3.connect(dbpath)) as db, db:
                raw_receipt, = db.execute('SELECT body FROM issuance_receipts').fetchone()
                envelope = json.loads(raw_receipt)
                evidence = envelope['approvalEvidence']
                if inline:
                    post_oid = subprocess.check_output(['git','hash-object',str(target)],cwd=repo).decode().strip()
                    self.assertEqual(result['postimageGitBlob'],post_oid)
                    self.assertEqual(db.execute('SELECT oid FROM issued_identities').fetchone(),(post_oid,))
                    with self.assertRaisesRegex(ValueError,'external placement'):
                        inline_postimage(original,'dist/fixture.py',row['id'],sha(original),maximum_lines=440)
                self.assertEqual(b64decode(evidence['plan']),plan.read_bytes())
                self.assertEqual(b64decode(evidence['allowedSigners']),allowed.read_bytes())
                self.assertEqual({r:b64decode(b) for r,b in evidence['signatures'].items()},
                                 {r:p.read_bytes() for r,p in sigs.items()})
                self.assertEqual(envelope['receipt']['approvalEvidenceSha256'],sha(canonical(evidence)))
                db.execute('UPDATE issuance_receipts SET body=?',(b'corrupt',))
            with self.assertRaisesRegex(ValueError,'Corrupt committed issuance receipt'):
                issue()
            with closing(sqlite3.connect(dbpath)) as db, db:
                db.execute('UPDATE issuance_receipts SET body=?',(raw_receipt,))
            self.assertTrue(issue()['replay'])
            approval['expectedHead'] = result['head']
            with self.assertRaisesRegex(ValueError,'distinct direct signing keys'):
                register(repo,dbpath,anchor,pin,allowed,plan,
                    sha(plan.read_bytes()),ledger,sidecar,{**sigs,'reviewer':sigs['producer']})
            row['ancestryAcknowledgment'] = 'UNKNOWN' if inline else 'RETAINED_DRAFT_SIDECAR'
            sigs = sign()
            with self.assertRaisesRegex(ValueError,'ancestry acknowledgment differs'):
                issue()
            row['ancestryAcknowledgment'] = acknowledgment
            sigs = sign()
            with self.assertRaisesRegex(ValueError,'already records'):
                issue()
            self.assertEqual(target.read_bytes(),post if inline else original)


if __name__=='__main__':
    unittest.main()
