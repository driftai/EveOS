"""Root-bound generations: synthetic core plus actual writer and HTTP hooks."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import modular_storage_transaction_smoke as previous
from modular_storage_transaction_smoke import actual_store, fixture, projection
from server_modules.eve_state_store_transaction_service import (
    TransactionalStore, parse_wire_generation, REVISION_MARKER,
)
from server_modules.eve_state_store_transaction import StaleGeneration, scan


def synthetic(root, bound=True, **options):
    def read(p): return (p/'data').read_text(encoding='utf8')
    def write(p, s, progress):
        p.mkdir(); (p/'data').write_text(s, encoding='utf8'); return {'ok': True}
    def validate(p, s):
        if read(p) != s: raise ValueError('Projection mismatch')
    return TransactionalStore(root, read, lambda p: {'path': str(p)}, write, validate, bound_generation=bound, **options)


class BoundKernelContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        parent = Path(self.tmp.name).resolve()
        self.a = synthetic(parent/'a'); self.b = synthetic(parent/'b')
    def token(self, store): return store.status()['generation']

    def test_windows_path_and_handle_ctime_preserve_same_provider_checks(self):
        from server_modules import eve_state_store_transaction as core, eve_state_store_raw_guard as guard
        from server_modules.eve_state_store_transaction_facade import FullStoreFacade
        self.a.root.mkdir()
        path=self.a.root/'data'
        path.write_bytes(b'{"value": "exact fixture"}')
        expected=scan(self.a.root)
        settings=SimpleNamespace(settings=path)
        witness=FullStoreFacade._settings_witness(settings)
        digest=guard._digest(path)
        native=os.fstat
        fields=('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns','st_mode','st_nlink')
        def handle(fd, *, offset=100, different_inode=False):
            info=native(fd)
            values={key:getattr(info,key) for key in fields}
            values['st_ctime_ns']+=offset
            values['st_ino']+=different_inode
            return SimpleNamespace(**values)
        with patch.object(core,'_COMPARE_PATH_HANDLE_CTIME',False):
            with patch.object(core.os,'fstat',side_effect=handle):
                self.assertEqual(scan(self.a.root),expected)
                self.assertEqual(guard._json(path),{'value':'exact fixture'})
                self.assertEqual(guard._digest(path),digest)
                self.assertEqual(FullStoreFacade._settings_witness(settings),witness)
            with patch.object(core.os,'fstat',side_effect=lambda fd: handle(fd,different_inode=True)):
                with self.assertRaisesRegex(ValueError,'File identity changed'):
                    scan(self.a.root)
            offsets=iter((100,200))
            with patch.object(core.os,'fstat',side_effect=lambda fd: handle(fd,offset=next(offsets))):
                with self.assertRaisesRegex(ValueError,'File changed during hash'):
                    scan(self.a.root)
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
            for invalid_version in ('fixture', True, 3):
                with self.subTest(invalid_version=invalid_version):
                    invalid = dict(state, metadata={'version': invalid_version})
                    with self.assertRaisesRegex(ValueError, 'Unsupported Store representation version'):
                        store.save(invalid, expected=t0)
                    self.assertFalse(root.exists())
                    self.assertEqual(t0, store.status()['generation'])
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


STORE = ('store', '', '', '', '')
TAB = ('tab', 'main', '', '', '')
CARD = ('card', 'main', 'Card 0', '', '')
EPOCH = '1' * 32


class SelectionKernelContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / 'store'
    def make(self, selection=STORE, epoch=EPOCH, **options):
        return synthetic(self.root, selection=selection, selection_epoch=epoch, **options)
    def test_same_root_selection_isolation(self):
        stores = [self.make(s) for s in (STORE, TAB, CARD, ('card','main','Card 1','',''))]
        tokens = [s.status()['generation'] for s in stores]
        self.assertEqual(len(set(tokens)), 4)
        for i, store in enumerate(stores):
            for j, token in enumerate(tokens):
                if i != j:
                    with self.assertRaises(StaleGeneration): store.save('unsafe', expected=token)
        self.assertFalse(self.root.exists())
        outsider = synthetic(self.root.with_name('other'), selection=STORE, selection_epoch=EPOCH)
        with self.assertRaises(StaleGeneration): outsider.save('unsafe', expected=tokens[0])
        self.assertFalse(outsider.root.exists())
        old = stores[0].save('old', expected=tokens[0])['status']['generation']
        for store in stores[1:]:
            with self.assertRaises(StaleGeneration): store.save('unsafe', expected=old)
        self.assertEqual(stores[0].read(), 'old')
    def test_epoch_rotation_and_reconstruction(self):
        a = self.make(TAB); t = a.status()['generation']
        self.assertEqual(self.make(TAB).status()['generation'], t)
        b = self.make(TAB, '2'*32)
        self.assertNotEqual(b.status()['generation'], t)
        with self.assertRaises(StaleGeneration): b.save('unsafe', expected=t)
        self.assertFalse(self.root.exists())
        committed = a.save('old', expected=t)['status']['generation']
        self.assertNotEqual(b.status()['generation'], committed)
        with self.assertRaises(StaleGeneration): b.save('unsafe', expected=committed)
        self.assertEqual(b.read(), 'old')
    def test_scope_modes_do_not_mix(self):
        a = self.make(); legacy = synthetic(self.root, False); v2 = synthetic(self.root)
        for left, right in ((a, v2), (v2, a), (legacy, a), (a, legacy)):
            with self.assertRaises(StaleGeneration): left.save('unsafe', expected=right.status()['generation'])
        self.assertFalse(self.root.exists())
    def test_scope_identity_is_immutable_snapshot(self):
        selection = list(TAB); a = self.make(selection); token = a.status()['generation']
        selection[1] = 'other'
        self.assertEqual(a.status()['generation'], token)
        self.assertNotEqual(self.make(selection).status()['generation'], token)
    def test_invalid_scope_and_epoch_refused(self):
        for selection in [('folder','main','Card 0','f',''), ('bookmark','main','Card 0','','b'),
                          ('tab','','','',''), ('store','main','','',''), ('card','main','','',''),
                          ('tab',' main','','',''), ('tab','main','','','x'), ('tab',)]:
            with self.assertRaises(ValueError): self.make(selection)
        for epoch in ('', 'not-an-epoch', None):
            with self.assertRaises(ValueError): self.make(TAB, epoch)
        with self.assertRaises(ValueError): self.make(TAB, bound=False)
        with self.assertRaises(ValueError): synthetic(self.root, selection_epoch=EPOCH)
        self.assertFalse(self.root.exists())
    def test_advisory_observation_is_selection_bound(self):
        a,b = self.make(TAB),self.make(CARD)
        self.assertNotEqual(a.poll_observation()['changeHint'], b.poll_observation()['changeHint'])
        with self.assertRaises(ValueError): a.save('unsafe', expected=a.poll_observation()['changeHint'])
    def test_scope_wire_codec(self):
        t = self.make().status()['generation']; binding,value = parse_wire_generation(t)
        self.assertTrue(binding.startswith('v3:')); self.assertIsNone(value)
        for bad in ('v3:bad:absent', 'v3:'+'0'*64+':', t+', '+t, t.upper()):
            with self.assertRaises(ValueError): parse_wire_generation(bad)
    def test_scope_marker_recovery(self):
        a = self.make(TAB); old = a.save('old', expected=a.status()['generation'])['status']['generation']
        class Stop(BaseException): pass
        def checkpoint(phase):
            if phase == 'old-moved': raise Stop()
        with self.assertRaises(Stop): a.save('new', expected=old, checkpoint=checkpoint)
        b = self.make(TAB); b.startup()
        self.assertEqual(b.status()['generation'], old); self.assertEqual(b.read(), 'old')
        with self.assertRaises(StaleGeneration): self.make(CARD).save('unsafe', expected=old)


class SelectionHTTPContracts(unittest.TestCase):
    bound_generation = True
    request = previous.ActualHandlerContracts.request
    def setUp(self):
        # The actual route adapter still uses full-state fixture IO. This tests
        # the precondition namespace, not scoped merge or production routing.
        with patch.object(previous, 'actual_store', side_effect=lambda root, **opts:
                          actual_store(root, selection=TAB, selection_epoch=EPOCH, **opts)):
            previous.ActualHandlerContracts.setUp(self)
    def test_actual_handler_scope_preconditions(self):
        code, status = self.request('status'); self.assertEqual(code,200); token=status['generation']
        other = actual_store(self.root, bound_generation=True, selection=CARD, selection_epoch=EPOCH)
        stale_epoch = actual_store(self.root, bound_generation=True, selection=TAB, selection_epoch='2'*32)
        v2 = actual_store(self.root, bound_generation=True)
        for wrong in (other, stale_epoch, v2):
            code, response = self.request('save', fixture('unsafe'), (wrong.status()['generation'],))
            self.assertEqual((code,response.get('code')),(409,'GENERATION_CONFLICT'))
        self.assertFalse(self.root.exists())
        code, saved = self.request('save', fixture('safe'), (token,)); self.assertEqual(code,200)
        code, loaded = self.request('load'); self.assertEqual(code,200)
        self.assertEqual(loaded['status']['generation'], saved['status']['generation'])
        self.assertEqual(projection(loaded['state']), projection(fixture('safe')))
        self.assertEqual(self.legacy_calls,0)


if __name__=='__main__': unittest.main(verbosity=2)
