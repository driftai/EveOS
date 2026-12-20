import json
from pathlib import Path
import unittest
from unittest.mock import patch

from cell_review import sha
from identity_readiness_preview import preview
from snapshot import Entry


class Readiness(unittest.TestCase):
    def check(self, paths=('x.py',), *, bad=None):
        row = dict(path='x.py', id='draft-only', mode='100644', oid='blob', state='active')
        ledger = dict(commit='commit', tree='tree', records=[row])
        proof = dict(schema='machine-spaces-draft-lineage-readback-v1', authority='DRAFT_NOT_ISSUED',
                     physicalPermanentIdsIssued=0, commit='commit', tree='tree',
                     currentLedgerSHA256='ledger-pin', active=1, unknown=[], unknownAncestry=0,
                     preservedAuthenticatedDraftIds=1, reservedAuthenticTombstones=0)
        if bad == 'duplicate':
            ledger['records'].append(dict(row, state='retired'))
        if bad == 'ancestry':
            proof.update(unknown=[dict(path='x.py', id='foreign')],
                         unknownAncestry=1, preservedAuthenticatedDraftIds=0)
        raw = json.dumps(proof).encode()
        entries = [Entry('x.py', '100644', 'blob', 'blob', 1)]
        with patch('identity_readiness_preview.exact_ledger', return_value=(ledger, entries, 'ledger-pin')), \
             patch('identity_readiness_preview.read_bounded', return_value=raw):
            return preview(Path('.'), 'commit', Path('draft'), 'ledger-pin', Path('sidecar'),
                           'wrong' if bad == 'pin' else sha(raw), paths)

    def test_external_only_without_approved_inline_class(self):
        result = self.check()
        self.assertEqual(result['permanentIdsIssued'], 0)
        self.assertEqual(result['approvalState'], 'NOT_APPROVABLE_NO_POSTIMAGE')
        self.assertEqual(result['items'][0]['preimageGitBlob'], 'blob')
        self.assertIsNone(result['items'][0]['postimageGitBlob'])
        self.assertNotIn('draft-only', repr(result))

    def test_synthetic_standalone_python_header_has_exact_inverse(self):
        import ast
        import hashlib
        from identity import markers

        original = b'def greet():\n    return "hello"\n'
        synthetic_marker = b'# @dex-id: 11111111-1111-4111-8111-111111111111\n'
        postimage = synthetic_marker + original
        found, = markers('fixture.py', postimage.decode('ascii').splitlines())
        self.assertEqual(found[2], '11111111-1111-4111-8111-111111111111')
        self.assertEqual(ast.dump(ast.parse(original)), ast.dump(ast.parse(postimage)))
        recovered = postimage.removeprefix(synthetic_marker)
        self.assertEqual(recovered, original)
        self.assertEqual(hashlib.sha256(recovered).digest(), hashlib.sha256(original).digest())
        self.assertNotEqual(ast.parse(original).body[0].lineno, ast.parse(postimage).body[0].lineno)

    def test_refuses_foreign_or_duplicate_bindings(self):
        for bad in ('pin', 'ancestry', 'duplicate'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(bad=bad)
        for paths in (('x.py', 'x.py'), ('absent.py',)):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                self.check(paths)


if __name__ == '__main__':
    unittest.main()
