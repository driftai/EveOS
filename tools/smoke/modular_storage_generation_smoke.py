"""Root-bound generations: synthetic core plus actual writer and HTTP hooks."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import modular_storage_transaction_smoke as previous
from modular_storage_transaction_smoke import actual_store, fixture, projection
from server_modules.eve_state_store_transaction_service import (
    TransactionalStore, parse_wire_generation, REVISION_MARKER,
)
from server_modules.eve_state_store_transaction import StaleGeneration, scan


def synthetic(root, bound=True):
    def read(p): return (p/'data').read_text(encoding='utf8')
    def write(p, s, progress):
        p.mkdir(); (p/'data').write_text(s, encoding='utf8'); return {'ok': True}
    def validate(p, s):
        if read(p) != s: raise ValueError('Projection mismatch')
    return TransactionalStore(root, read, lambda p: {'path': str(p)}, write, validate, bound_generation=bound)


class BoundKernelContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        parent = Path(self.tmp.name).resolve()
        self.a = synthetic(parent/'a'); self.b = synthetic(parent/'b')
    def token(self, store): return store.status()['generation']
    def test_cross_root_absent_and_identical_legacy(self):
        self.assertNotEqual(self.token(self.a), self.token(self.b))
        for initial in (False, True):
            if initial:
                for s in (self.a, self.b):
                    s.root.mkdir(); (s.root/'data').write_text('same')
                self.assertEqual(scan(self.a.root), scan(self.b.root))
            with self.assertRaises(StaleGeneration): self.b.save('unsafe', expected=self.token(self.a))
            self.assertFalse(self.b.txn.control.exists())
            if initial: self.assertEqual(self.b.read(), 'same')
            else: self.assertFalse(self.b.root.exists())
    def test_repeat_payload_changes_generation_and_survives_new_instance(self):
        t0 = self.token(self.a); t1 = self.a.save('same', expected=t0)['status']['generation']
        t2 = self.a.save('same', expected=t1)['status']['generation']
        self.assertEqual(len({t0,t1,t2}), 3)
        fresh = synthetic(self.a.root)
        self.assertEqual(self.token(fresh), t2)
        with self.assertRaises(StaleGeneration): fresh.save('unsafe', expected=t1)
        self.assertEqual(fresh.read(), 'same')
        self.assertEqual(len(json.loads((fresh.root/REVISION_MARKER).read_text())['revision']),32)
    def test_legacy_mode_isolated(self):
        with self.assertRaises(StaleGeneration): self.a.save('unsafe', expected='absent')
        legacy = synthetic(self.b.root, False)
        with self.assertRaises(StaleGeneration): legacy.save('unsafe', expected=self.token(self.b))
        self.assertFalse(self.a.root.exists()); self.assertFalse(self.b.root.exists())
    def test_marker_failure_preserves_old(self):
        old = self.a.save('old', expected=self.token(self.a))['status']['generation']
        with patch('server_modules.eve_state_store_transaction_service.write_revision_marker',side_effect=OSError('injected')):
            with self.assertRaises(OSError): self.a.save('new',expected=old)
        self.assertEqual(self.token(self.a),old); self.assertEqual(self.a.read(),'old')
    def test_marker_part_of_recovery(self):
        old = self.a.save('old',expected=self.token(self.a))['status']['generation']
        # BaseException deliberately bypasses automatic exception recovery,
        # leaving actual kernel journal for the next instance to recover.
        class Stop(BaseException): pass
        for phase in ('old-moved','new-promoted'):
            def checkpoint(at):
                if at==phase: raise Stop()
            with self.assertRaises(Stop): self.a.save('new',expected=old,checkpoint=checkpoint)
            fresh = synthetic(self.a.root); fresh.startup(); token=self.token(fresh)
            if phase=='old-moved': self.assertEqual(token,old); self.assertEqual(fresh.read(),'old')
            else: self.assertNotEqual(token,old); self.assertEqual(fresh.read(),'new')
            self.assertFalse(fresh.txn.control.exists())
    def test_wire_codec_rejects_advisory_and_malformed(self):
        token=self.token(self.a); binding,value=parse_wire_generation(token)
        self.assertEqual(len(binding),64); self.assertIsNone(value)
        for bad in ('v2:bad:absent','v2:'+binding+':absent, absent','v2:'+binding+':','a'*64):
            with self.assertRaises(ValueError): parse_wire_generation(bad)
        with self.assertRaises(ValueError): self.a.save('unsafe',expected=self.a.poll_observation()['changeHint'])
    def test_bound_scan_budget(self):
        self.a.save('old',expected=self.token(self.a)); old=self.token(self.a)
        from server_modules import eve_state_store_transaction as core
        with patch.object(core,'scan',wraps=core.scan) as traced:
            self.a.save('new',expected=old)
        self.assertEqual(traced.call_count,6)


class BoundActualWriterContracts(unittest.TestCase):
    def test_real_writer_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()/'store'; store=actual_store(root,bound_generation=True)
            t0=store.status()['generation']; state=fixture('same')
            t1=store.save(state,expected=t0)['status']['generation']
            t2=store.save(state,expected=t1)['status']['generation']
            fresh=actual_store(root,bound_generation=True)
            self.assertNotEqual(t1,t2); self.assertEqual(t2,fresh.status()['generation'])
            self.assertEqual(projection(fresh.read()),projection(state))
            with self.assertRaises(StaleGeneration): fresh.save(state,expected=t1)


class BoundHTTPContracts(unittest.TestCase):
    bound_generation=True
    setUp=previous.ActualHandlerContracts.setUp
    request=previous.ActualHandlerContracts.request
    def test_versioned_http_contract(self):
        code, status=self.request('status'); self.assertEqual(code,200); token=status['generation']
        self.assertTrue(token.startswith('v2:'))
        other=actual_store(self.root.with_name('other'),bound_generation=True).status()['generation']
        for tokens, expected in [((),428),(('invalid',),400),((token,token),400),(('absent',),409),((other,),409)]:
            code,_=self.request('save',fixture('unsafe'),tokens); self.assertEqual(code,expected)
        self.assertFalse(self.root.exists())
        code,saved=self.request('save',fixture('same'),(token,)); self.assertEqual(code,200)
        t1=saved['status']['generation']; code,loaded=self.request('load'); self.assertEqual(code,200)
        self.assertEqual(loaded['status']['generation'],t1)
        code,_=self.request('save',fixture('stale'),(token,)); self.assertEqual(code,409)
        self.assertEqual(self.legacy_calls,0)


if __name__=='__main__': unittest.main(verbosity=2)
