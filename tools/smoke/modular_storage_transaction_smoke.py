"""Offline transaction contracts and actual handler tests on disposable data only."""
import errno
import http.client
import json
import logging
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from server_modules.eve_state_store_transaction import (  # noqa: E402
    Transaction, StaleGeneration, UncertainTransaction, scan,
)
from server_modules.eve_state_store_transaction_service import (  # noqa: E402
    GENERATION_HEADER, TransactionalStore, format_generation, parse_generation,
)


def fixture(label, count=4):
    return {
        'metadata': {'version': 'fixture'},
        'bookmarks': {'links': [
            {'id': f'{label}-{i}', 'title': f'{label} {i}', 'url': f'https://example.invalid/{label}/{i}',
             'workspace': 'main', 'category': f'Card {i%12}'} for i in range(count)],
            'folders': {}, 'pins': [], 'config': {'activeWorkspace': 'main',
            'workspaces': [{'id': 'main', 'name': 'Main', 'icon': 'M', 'subTabs': []}], 'marker': label}},
        'library': {'categories': {}, 'connections': []},
        'knowledge': {'scopedStorage': {'dex-fixture': label}},
        'audioflix': {'music': [{'id': f'music-{label}', 'title': label,
                                 'url': f'https://example.invalid/music/{label}', 'type': 'music'}], 'soundboard': []},
    }


def projection(s):
    b = s['bookmarks']; cfg = b['config']; a = s['audioflix']
    return {
        'links': sorted(tuple(x.get(k) for k in ('id', 'title', 'url', 'workspace', 'category')) for x in b['links']),
        'workspaces': sorted((x.get('id'), x.get('name')) for x in cfg['workspaces']),
        'marker': cfg.get('marker'), 'knowledge': s['knowledge']['scopedStorage'],
        'music': sorted(tuple(x.get(k) for k in ('id', 'title', 'url')) for x in a['music']),
    }


def actual_store(root):
    from server_modules import eve_state_store_io_write as wr, eve_state_store_io_read as rd, eve_state_store_runtime as rt
    def read(p):
        return rd.read_modular_state_raw(store_root=p, meta_dir=p/'_meta', tabs_dir=p/'tabs', format_version=1)
    def write(p, s, progress):
        return wr.write_modular_state_full(s, store_root=p, meta_dir=p/'_meta', tabs_dir=p/'tabs', format_version=1,
            ensure_clean_store=lambda: rt.ensure_clean_store(p, p/'_meta', p/'tabs'),
            collect_status=lambda: rt.collect_status(p), progress_callback=progress)
    def validate(p, s):
        if projection(read(p)) != projection(s):
            raise ValueError('Stage projection mismatch')
    return TransactionalStore(root, read, rt.collect_status, write, validate)


class KernelContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()/'store'
        self.root.mkdir(); (self.root/'a').write_text('old', encoding='utf-8')
        def read(p): return (p/'a').read_text(encoding='utf-8')
        def write(p, s, progress):
            p.mkdir(); (p/'a').write_text(s, encoding='utf-8'); return {'ok': True}
        def validate(p, s): self.assertEqual(read(p), s)
        self.store = TransactionalStore(self.root, read, lambda p: {'path': str(p)}, write, validate, timeout=3)
        self.old = self.store.status()['generation']

    def test_token_roundtrip_and_absent(self):
        self.assertIsNone(parse_generation('absent'))
        self.assertEqual(format_generation(None), 'absent')
        self.assertEqual(parse_generation(self.old), scan(self.root))
        for bad in (None, '', 'ABSENT', '  absent', '01:'+'a'*64, '1:'+'A'*64, '1:'+'a'*64+', absent', '1:'+'a'*65):
            with self.subTest(bad=bad), self.assertRaises(ValueError): parse_generation(bad)

    def test_nested_operation_and_canonical_status(self):
        with self.store.operation():
            result = self.store.save('new', expected=self.old)
            self.assertEqual(result['status'], self.store.status())
            self.assertEqual(self.store.read(), 'new')
        self.assertEqual(result['status']['path'], str(self.root))
        self.assertNotEqual(result['status']['generation'], self.old)

    def test_stale_conflict_no_write(self):
        new = self.store.save('new', expected=self.old)['status']['generation']
        with self.assertRaises(StaleGeneration): self.store.save('stale', expected=self.old)
        self.assertEqual(self.store.status()['generation'], new)
        self.assertEqual(self.store.read(), 'new')

    def test_missing_token_no_write(self):
        with self.assertRaises(TypeError): self.store.save('unsafe')
        self.assertEqual(self.store.status()['generation'], self.old)

    def test_two_threads_same_expected(self):
        barrier = threading.Barrier(2)
        def attempt(s):
            barrier.wait(timeout=3)
            try: self.store.save(s, expected=self.old); return ('accepted', s)
            except StaleGeneration: return ('conflict', s)
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = [pool.submit(attempt, s) for s in ('one', 'two')]
            results = [a.result(timeout=10), b.result(timeout=10)]
        self.assertEqual(sorted(x[0] for x in results), ['accepted', 'conflict'])
        self.assertEqual(self.store.read(), next(x[1] for x in results if x[0]=='accepted'))

    def test_disk_full_preserves_old(self):
        def write(p, s, progress):
            p.mkdir(); (p/'a').write_text('partial'); raise OSError(errno.ENOSPC, 'injected')
        self.store.write_raw = write
        with self.assertRaises(OSError): self.store.save('new', expected=self.old)
        self.assertEqual(self.store.status()['generation'], self.old)
        self.assertFalse(self.store.txn.control.exists())

    def test_initial_journal_failure_holds(self):
        with patch('server_modules.eve_state_store_transaction.os.replace', side_effect=OSError(errno.ENOSPC, 'injected')):
            with self.assertRaises(UncertainTransaction): self.store.save('new', expected=self.old)
        self.assertEqual(format_generation(scan(self.root)), self.old)
        self.assertTrue(self.store.txn.tmp.exists())
        with self.assertRaises(ValueError): self.store.read()

    def test_unrecognized_journal_held(self):
        self.store.txn.control.mkdir(); (self.store.txn.control/'unexpected').write_text('keep')
        with self.assertRaises(ValueError): self.store.status()
        self.assertEqual((self.store.txn.control/'unexpected').read_text(), 'keep')

    def test_recovery_of_old_moved(self):
        tx = self.store.txn
        tx.control.mkdir(); tx.stage.mkdir(); (tx.stage/'a').write_text('new')
        tx.write_plan(scan(self.root), scan(tx.stage)); self.root.rename(tx.backup)
        self.assertEqual(self.store.startup(), 'OLD_RESTORED')
        self.assertEqual(self.store.status()['generation'], self.old)

    def test_replacement_scan_budget_preserves_safety(self):
        from server_modules import eve_state_store_transaction as core
        with patch.object(core, 'scan', wraps=core.scan) as traced:
            saved = self.store.save('new', expected=self.old)
        # Baseline, staged, pre-promotion, promoted, backup cleanup, response.
        self.assertEqual(traced.call_count, 6)
        self.assertEqual(saved['status']['generation'], format_generation(scan(self.root)))
        self.assertEqual(self.store.read(), 'new')

    def test_precondition_bound_to_journal_baseline(self):
        tx = self.store.txn
        (self.root/'a').write_text('external', encoding='utf-8')
        def forbidden(*args): self.fail('Stale generation reached writer or validator')
        with self.assertRaises(StaleGeneration):
            tx.save(forbidden, forbidden, expected=parse_generation(self.old))
        self.assertFalse(tx.control.exists())
        self.assertEqual(self.store.read(), 'external')

    def test_active_change_during_staging_held(self):
        tx = self.store.txn
        def write(p, s, progress):
            p.mkdir(); (p/'a').write_text(s, encoding='utf-8')
            (self.root/'a').write_text('external', encoding='utf-8')
            return {'ok': True}
        self.store.write_raw = write
        with self.assertRaises(UncertainTransaction): self.store.save('new', expected=self.old)
        self.assertEqual((self.root/'a').read_text(encoding='utf-8'), 'external')
        self.assertTrue(tx.plan.exists())
        self.assertEqual((tx.stage/'a').read_text(encoding='utf-8'), 'new')

    def test_hardlink_rejected(self):
        os.link(self.root/'a', self.root/'other')
        with self.assertRaises(ValueError): self.store.status()


class ActualHandlerContracts(unittest.TestCase):
    """Actual production IO + conditional hook; restricted HTTP route adapter only."""
    def setUp(self):
        from server_modules.eve_state_store_api_get import handle_get_request
        from server_modules.eve_state_store_api_post import handle_post_request
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()/'store'
        self.store = actual_store(self.root); self.store.startup()
        self.legacy_calls = 0
        def unavailable(*args, **kwargs): raise RuntimeError('Outside qualified route scope')
        def legacy(*args, **kwargs):
            self.legacy_calls += 1
            raise RuntimeError('Conditional route must never reach legacy writer')
        deps = {k: unavailable for k in ('build_gemini_context','get_active_store_selection','empty_unified_state',
            'ensure_destination_ready','extract_layer_state','merge_layer_state','normalize_modular_bookmark_filenames',
            'pick_folder_path_native','read_state_from_root','resolve_destination_path','resolve_store_path',
            'set_active_store_root','write_card_layer_backup_to_root','write_folder_layer_backup_to_root','write_state_to_root')}
        deps.update(collect_status=self.store.status, read_modular_state=self.store.read,
            write_modular_state=legacy, write_modular_state_conditional=self.store.save,
            default_store_root=self.root, get_active_store_root=lambda:self.root,
            settings_file=self.root.parent/'unused.json', valid_layer_scopes=(), logger=logging.getLogger('transaction-smoke'))
        store = self.store
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                if self.path not in ('/api/eve-state/modular/status','/api/eve-state/modular/load'): return self.send_error(404)
                with store.operation(): handle_get_request(self,self.path,{},deps)
            def do_POST(self):
                if self.path != '/api/eve-state/modular/save': return self.send_error(404)
                with store.operation(): handle_post_request(self,self.path,deps)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        def cleanup():
            self.server.shutdown(); self.server.server_close(); self.thread.join(5)
        self.addCleanup(cleanup)

    def request(self, endpoint, payload=None, tokens=()):
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=30)
        try:
            c.putrequest('GET' if payload is None else 'POST', '/api/eve-state/modular/'+endpoint)
            body = b'' if payload is None else json.dumps(payload).encode()
            if payload is not None:
                c.putheader('Content-Type','application/json'); c.putheader('Content-Length',str(len(body)))
            for token in tokens: c.putheader(GENERATION_HEADER,token)
            c.endheaders(body); r = c.getresponse(); return r.status,json.loads(r.read())
        finally: c.close()

    def test_missing_and_invalid_header_never_writes(self):
        code, value = self.request('save', fixture('unsafe'))
        self.assertEqual((code,value.get('code')), (428,'GENERATION_REQUIRED'))
        for tokens in [('invalid',),('absent','absent')]:
            code, value = self.request('save',fixture('unsafe'),tokens)
            self.assertEqual((code,value.get('code')), (400,'INVALID_GENERATION'))
        self.assertFalse(self.root.exists()); self.assertEqual(self.legacy_calls,0)

    def test_actual_save_load_stale_rejection(self):
        code, a = self.request('status'); self.assertEqual((code,a['generation']),(200,'absent'))
        code, b = self.request('save',fixture('old'),('absent',)); self.assertEqual(code,200)
        token = b['status']['generation']; self.assertNotEqual(token,'absent')
        code, loaded = self.request('load'); self.assertEqual(code,200)
        self.assertEqual(projection(loaded['state']),projection(fixture('old')))
        self.assertEqual(loaded['status']['generation'],token)
        code, saved = self.request('save',fixture('new'),(token,)); self.assertEqual(code,200)
        code, refused = self.request('save',fixture('stale'),(token,))
        self.assertEqual((code,refused.get('code')),(409,'GENERATION_CONFLICT'))
        code, final = self.request('load'); self.assertEqual(code,200)
        self.assertEqual(final['status']['generation'],saved['status']['generation'])
        self.assertEqual(projection(final['state']),projection(fixture('new')))
        self.assertEqual(self.legacy_calls,0)

    def test_two_http_saves_one_accepts(self):
        code, b = self.request('save',fixture('old'),('absent',)); self.assertEqual(code,200)
        token=b['status']['generation']; barrier=threading.Barrier(2)
        def attempt(s):
            barrier.wait(timeout=5); return s,self.request('save',fixture(s),(token,))
        with ThreadPoolExecutor(max_workers=2) as pool:
            fs=[pool.submit(attempt,s) for s in ('one','two')]; results=[f.result(timeout=40) for f in fs]
        self.assertEqual(sorted(r[1][0] for r in results),[200,409])
        label=next(r[0] for r in results if r[1][0]==200)
        code, final=self.request('load');self.assertEqual(code,200)
        self.assertEqual(projection(final['state']),projection(fixture(label)))
        self.assertEqual(self.legacy_calls,0)

if __name__ == '__main__': unittest.main(verbosity=2)
