import asyncio
import hashlib
import importlib.util
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
QUAL_DIR = ROOT / 'tools' / 'qualification'
PIANO_DIR = ROOT / 'tools' / 'Piano-Auto-Player'
GEMINI_DIR = ROOT / 'server' / 'gemini-backend' / 'interactions'


def _minimal_midi_bytes() -> bytes:
    # Minimal valid SMF format 0 MIDI with a single C4 note on/off
    header = b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480)
    track_events = bytes([
        0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20,  # 120 BPM
        0x00, 0x90, 60, 96,                         # Note On C4
        0x83, 0x60, 0x80, 60, 0,                    # Note Off C4 after 480 ticks
        0x00, 0xFF, 0x2F, 0x00,                     # End of track
    ])
    track = b'MTrk' + struct.pack('>I', len(track_events)) + track_events
    return header + track


class TloPhase3AndRehearsalWave41Contracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if str(QUAL_DIR) not in sys.path:
            sys.path.insert(0, str(QUAL_DIR))

    def test_tlo_phase3_disposable_acceptance_guards_and_controlled_run(self):
        import tlo_phase3_disposable_acceptance as mod

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            for rel in mod.DOCS:
                p = troot / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('protected ' + rel, encoding='utf-8')

            head = 'a' * 40
            def fake_git(*args):
                if args == ('branch', '--show-current'): return mod.BRANCH
                if args == ('rev-parse', 'HEAD'): return head
                if args == ('ls-remote', '--heads', 'origin', mod.BRANCH): return f'{head}\trefs/heads/{mod.BRANCH}'
                return ''

            # Wrong branch refused
            with patch.object(mod, 'git_text', side_effect=lambda *a: 'other-branch' if a[0] == 'branch' else head):
                with self.assertRaisesRegex(RuntimeError, 'authorized machine-spaces branch'):
                    mod.checks()

            # Remote mismatch refused
            with patch.object(mod, 'git_text', side_effect=lambda *a: 'b'*40 + '\tref' if a[0] == 'ls-remote' else fake_git(*a)):
                with self.assertRaisesRegex(RuntimeError, 'published remote branch'):
                    mod.checks()

            # Unexpected dirty paths refused
            with patch.object(mod, 'git_text', side_effect=fake_git), \
                 patch.object(mod, 'git_worktree_paths', return_value=['unrelated.py']):
                with self.assertRaisesRegex(RuntimeError, 'unexpected dirty paths'):
                    mod.checks()

            # Check-only mode passes cleanly without spawning eve_run
            with patch.object(mod, 'ROOT', troot), \
                 patch.object(mod, 'git_text', side_effect=fake_git), \
                 patch.object(mod, 'git_worktree_paths', return_value=list(mod.DOCS)), \
                 patch.object(mod, 'validate_tlo', return_value=None), \
                 patch.object(sys, 'argv', ['tlo_phase3_disposable_acceptance.py']):
                self.assertEqual(mod.main(), 0)

            # --run mode success, non-zero stop, and protected doc tamper detection
            with patch.object(mod, 'ROOT', troot), \
                 patch.object(mod, 'git_text', side_effect=fake_git), \
                 patch.object(mod, 'git_worktree_paths', return_value=list(mod.DOCS)), \
                 patch.object(mod, 'validate_tlo', return_value=None), \
                 patch.object(mod.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                 patch.object(sys, 'argv', ['tlo_phase3_disposable_acceptance.py', '--run']):
                self.assertEqual(mod.main(), 0)

            with patch.object(mod, 'ROOT', troot), \
                 patch.object(mod, 'git_text', side_effect=fake_git), \
                 patch.object(mod, 'git_worktree_paths', return_value=list(mod.DOCS)), \
                 patch.object(mod, 'validate_tlo', return_value=None), \
                 patch.object(mod.subprocess, 'run', return_value=SimpleNamespace(returncode=2)), \
                 patch.object(sys, 'argv', ['tlo_phase3_disposable_acceptance.py', '--run']):
                self.assertEqual(mod.main(), 2)

            def tamper_doc(*_a, **_kw):
                (troot / mod.DOCS[0]).write_text('TAMPERED', encoding='utf-8')
                return SimpleNamespace(returncode=0)

            with patch.object(mod, 'ROOT', troot), \
                 patch.object(mod, 'git_text', side_effect=fake_git), \
                 patch.object(mod, 'git_worktree_paths', return_value=list(mod.DOCS)), \
                 patch.object(mod, 'validate_tlo', return_value=None), \
                 patch.object(mod.subprocess, 'run', side_effect=tamper_doc), \
                 patch.object(sys, 'argv', ['tlo_phase3_disposable_acceptance.py', '--run']):
                with self.assertRaisesRegex(RuntimeError, 'PROTECTED_WIP_CHANGED'):
                    mod.main()

    def test_tlo_rehearsal_triage_stream_parsing_and_retry_recovery(self):
        import tlo_rehearsal_triage as triage
        from tlo_rehearsal_common import RehearsalError

        receipt = {
            'runId': 'r1', 'deterministicOutcome': 'RED',
            'binding': {'expected': {'eveosVersion': '0.7.5'}, 'bindingRevision': 'b1'},
            'git': {'head': 'a' * 40, 'branch': 'eve/nexus-machine-spaces'},
            'test': {'path': 'tests/x.js', 'status': 1, 'durationMs': 42, 'importantLines': ['err']},
        }
        prompt = triage.triage_prompt(receipt, {'agent': {'definition': {'revision': 'rev1'}}})
        self.assertIn('PASSING_EVIDENCE', prompt)

        sse = (
            b'data: {"meta": 1}\n'
            b'data: not-json\n'
            b'data: {"choices":[{"delta":{"content":"```json\\n{\\"classification\\": \\"FAILURE_FOUND\\", "}}]}\n'
            b'data: {"choices":[{"text":"\\"confidence\\": \\"high\\"}\\n```"}]}\n'
            b'data: [DONE]\n'
        )
        text, meta = triage.extract_stream_text(sse)
        self.assertEqual(len(meta), 1)
        parsed = triage.parse_json_object(text)
        self.assertEqual(parsed['classification'], 'FAILURE_FOUND')

        # Embedded JSON inside prose with escaped quotes
        embedded = triage.parse_json_object('Here is the result: {"a": "x\\"y", "b": 2} trailing')
        self.assertEqual(embedded['b'], 2)

        with self.assertRaises(RehearsalError) as ctx:
            triage.extract_stream_text(b'data: {"error": "model overloaded"}\n')
        self.assertEqual(ctx.exception.state, 'TLO_INFERENCE_FAILURE')

        with self.assertRaises(RehearsalError) as ctx2:
            triage.parse_json_object('not json at all')
        self.assertEqual(ctx2.exception.state, 'TLO_RESPONSE_INVALID')

        # Retry recovery: first response invalid text, second response valid JSON
        responses = [
            SimpleNamespace(status=200, read=lambda _n: b'data: {"choices":[{"text":"oops no json"}]}\n'),
            SimpleNamespace(status=200, read=lambda _n: b'data: {"choices":[{"text":"{\\"classification\\":\\"PASSING_EVIDENCE\\"}"}]}\n'),
        ]
        class FakeConn:
            def __init__(self, *_a, **_kw): pass
            def request(self, *_a, **_kw): pass
            def getresponse(self): return responses.pop(0)
            def close(self): pass

        with patch.object(triage.http.client, 'HTTPConnection', FakeConn), \
             patch.object(triage, 'eveos_port', return_value=8765):
            obj, raw, _ = triage.request_tlo_triage('test prompt')
            self.assertEqual(obj['classification'], 'PASSING_EVIDENCE')
            self.assertIn('PASSING_EVIDENCE', raw)

        # HTTP >= 400 and OSError map to RehearsalError states
        class FakeErrConn(FakeConn):
            def getresponse(self): return SimpleNamespace(status=503, read=lambda _n: b'down')
        with patch.object(triage.http.client, 'HTTPConnection', FakeErrConn), \
             patch.object(triage, 'eveos_port', return_value=8765):
            with self.assertRaises(RehearsalError) as ctx3:
                triage.request_tlo_triage('p')
            self.assertEqual(ctx3.exception.state, 'TLO_INFERENCE_FAILURE')

        class FakeDownConn(FakeConn):
            def request(self, *_a, **_kw): raise OSError('refused')
        with patch.object(triage.http.client, 'HTTPConnection', FakeDownConn), \
             patch.object(triage, 'eveos_port', return_value=8765):
            with self.assertRaises(RehearsalError) as ctx4:
                triage.request_tlo_triage('p')
            self.assertEqual(ctx4.exception.state, 'UNAVAILABLE')

    def test_tlo_handoff_rehearsal_main_flow_and_mismatch_paths(self):
        import tlo_handoff_rehearsal as hr
        from tlo_rehearsal_common import RehearsalError

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            res_dir = troot / 'results'
            fake_test = troot / 'tests' / 'tlo_fake_probe.js'
            binding = {'status': 'MATCH', 'bindingRevision': 'rev1', 'expected': {'eveosVersion': '0.7.5'}}
            git_state = {'head': 'a'*40, 'branch': hr.DEFAULT_BRANCH, 'worktreePaths': [], 'candidateDigest': 'd0'}
            live_match = {'status': 'MATCH', 'agent': {'definition': {'revision': 'r1'}}}
            live_bad = {'status': 'VERSION_MISMATCH', 'mismatches': ['model']}

            with patch.object(hr, 'ROOT', troot), \
                 patch.object(hr, 'RESULT_DIR', res_dir), \
                 patch.object(hr, 'repository_binding', return_value=binding), \
                 patch.object(hr, 'git_preflight', return_value=git_state), \
                 patch.object(hr, 'safe_test_path', return_value=fake_test), \
                 patch.object(hr, 'http_json', return_value=(200, {'ok': True})), \
                 patch.object(hr, 'validate_running_eveos', return_value={'status': 'MATCH'}), \
                 patch.object(hr, 'validate_live_tlo', return_value=live_match), \
                 patch.object(hr, 'run_process', return_value={'status': 0, 'durationMs': 12, 'stdout': 'ok', 'stderr': '', 'error': ''}), \
                 patch.object(hr, 'git_text', side_effect=lambda *a: 'a'*40 if a[0] == 'rev-parse' else ''), \
                 patch.object(hr, 'git_worktree_paths', return_value=[]), \
                 patch.object(hr, 'worktree_digest', return_value='d0'), \
                 patch.object(hr, 'request_tlo_triage', return_value=({'classification': 'PASSING_EVIDENCE'}, '{}', [])), \
                 patch.object(sys, 'argv', ['tlo_handoff_rehearsal.py']):
                self.assertEqual(hr.main(), 0)
                self.assertEqual(len(list(res_dir.glob('*.tlo.json'))), 1)

            # Post-test TLO version drift returns exit code 4
            with patch.object(hr, 'ROOT', troot), \
                 patch.object(hr, 'RESULT_DIR', res_dir), \
                 patch.object(hr, 'repository_binding', return_value=binding), \
                 patch.object(hr, 'git_preflight', return_value=git_state), \
                 patch.object(hr, 'safe_test_path', return_value=fake_test), \
                 patch.object(hr, 'http_json', return_value=(200, {'ok': True})), \
                 patch.object(hr, 'validate_running_eveos', return_value={'status': 'MATCH'}), \
                 patch.object(hr, 'validate_live_tlo', side_effect=[live_match, live_bad]), \
                 patch.object(hr, 'run_process', return_value={'status': 0, 'durationMs': 5, 'stdout': '', 'stderr': '', 'error': ''}), \
                 patch.object(hr, 'git_text', side_effect=lambda *a: 'a'*40 if a[0] == 'rev-parse' else ''), \
                 patch.object(hr, 'git_worktree_paths', return_value=[]), \
                 patch.object(hr, 'worktree_digest', return_value='d0'), \
                 patch.object(sys, 'argv', ['tlo_handoff_rehearsal.py']):
                self.assertEqual(hr.main(), 4)

            # Post-state mutation raises POST_STATE_CHANGED
            with patch.object(hr, 'ROOT', troot), \
                 patch.object(hr, 'RESULT_DIR', res_dir), \
                 patch.object(hr, 'repository_binding', return_value=binding), \
                 patch.object(hr, 'git_preflight', return_value=git_state), \
                 patch.object(hr, 'safe_test_path', return_value=fake_test), \
                 patch.object(hr, 'http_json', return_value=(200, {'ok': True})), \
                 patch.object(hr, 'validate_running_eveos', return_value={'status': 'MATCH'}), \
                 patch.object(hr, 'validate_live_tlo', return_value=live_match), \
                 patch.object(hr, 'run_process', return_value={'status': 0, 'durationMs': 5, 'stdout': '', 'stderr': '', 'error': ''}), \
                 patch.object(hr, 'git_text', side_effect=lambda *a: 'b'*40 if a[0] == 'rev-parse' else 'M x'), \
                 patch.object(hr, 'git_worktree_paths', return_value=['x']), \
                 patch.object(hr, 'worktree_digest', return_value='changed'), \
                 patch.object(sys, 'argv', ['tlo_handoff_rehearsal.py']):
                with self.assertRaises(RehearsalError) as ctx:
                    hr.main()
                self.assertEqual(ctx.exception.state, 'POST_STATE_CHANGED')


class PianoAndGeminiServerWave41Contracts(unittest.TestCase):
    def test_musicboxmaniacs_search_fetch_midi_scoring_and_validation(self):
        if str(PIANO_DIR) not in sys.path:
            sys.path.insert(0, str(PIANO_DIR))
        from app.providers import musicboxmaniacs as mbm

        provider = mbm.MusicBoxManiacsProvider()
        self.assertTrue(provider.accepts('https://musicboxmaniacs.com/explore/melody/river-flows-1/'))
        self.assertFalse(provider.accepts('https://evil.example/explore/melody/x'))
        self.assertEqual(provider.search('   '), [])

        search_html = '''
        <a href="/explore/melody/river-flows-1/">River Flows In You</a>
        <a href="/about/">Ignore</a>
        '''
        with patch.object(mbm, 'get_html', return_value=(search_html, 'https://musicboxmaniacs.com/explore/?q=river')):
            rows = provider.search('river flows')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['provider'], 'musicboxmaniacs')
        self.assertEqual(rows[0]['fidelity'], 'midi')

        # Scored MIDI link selection and regex data-url fallback
        self.assertEqual(
            provider._midi_url('<a href="/dl?id=1">MIDI</a><a href="/dl/song.mid">Download MIDI</a>', 'https://musicboxmaniacs.com/x'),
            'https://musicboxmaniacs.com/dl/song.mid',
        )
        self.assertEqual(
            provider._midi_url('<button data-url="/export/melody.midi">Export</button>', 'https://musicboxmaniacs.com/x'),
            'https://musicboxmaniacs.com/export/melody.midi',
        )
        self.assertEqual(provider._midi_url('<p>none</p>', 'https://musicboxmaniacs.com/x'), '')

        melody_url = 'https://musicboxmaniacs.com/explore/melody/river-flows-1/'
        melody_html = '<h1>River Flows</h1><a href="/files/river.mid">MIDI</a>'
        with patch.object(mbm, 'get_html', return_value=(melody_html, melody_url)), \
             patch.object(mbm, 'get_bytes', return_value=(_minimal_midi_bytes(), 'https://musicboxmaniacs.com/files/river.mid')):
            result = provider.fetch(melody_url)
        self.assertEqual(result['title'], 'River Flows')
        self.assertEqual(result['timing_profile'], 'midi')
        self.assertTrue(len(result['performance']) >= 1)

        with patch.object(mbm, 'get_html', return_value=('<h1>No Midi</h1>', melody_url)):
            with self.assertRaisesRegex(ValueError, 'MIDI download link'):
                provider.fetch(melody_url)

        with self.assertRaisesRegex(ValueError, 'Not a Music Box Maniacs'):
            provider.fetch('https://example.com/other')

    def test_gemini_websocket_server_handler_and_main_entry_contracts(self):
        if str(GEMINI_DIR) not in sys.path:
            sys.path.insert(0, str(GEMINI_DIR))
        from main_server_files.websocket_server import websocket_server_handler as wsh
        from main_server_files.server_initialization import main_entry as me

        async def run_ws_cases():
            fake_server = MagicMock()
            async def fake_cleanup(_sec): return None

            # Happy path on retry after EADDRINUSE
            calls = {'n': 0}
            async def serve_retry(*_a, **_kw):
                calls['n'] += 1
                if calls['n'] == 1:
                    raise OSError('Address already in use')
                return fake_server

            with patch.object(wsh.websockets, 'serve', side_effect=serve_retry), \
                 patch.object(wsh, 'periodic_cleanup', side_effect=fake_cleanup), \
                 patch.object(wsh.asyncio, 'sleep', new=AsyncMock()):
                srv, task = await wsh.initialize_websocket_server(9084, lambda *_: None, 5)
                self.assertIs(srv, fake_server)
                await task

            # Regression: falsy serve() must increment retry_count and terminate with (None, None) instead of looping forever!
            falsy_calls = {'n': 0}
            async def serve_none(*_a, **_kw):
                falsy_calls['n'] += 1
                return None
            with patch.object(wsh.websockets, 'serve', side_effect=serve_none):
                srv, task = await wsh.initialize_websocket_server(9084, lambda *_: None, 5)
                self.assertIsNone(srv)
                self.assertIsNone(task)
                self.assertEqual(falsy_calls['n'], 3)

            # Unexpected error retries then exits cleanly returning (None, None)
            err_calls = {'n': 0}
            async def serve_boom(*_a, **_kw):
                err_calls['n'] += 1
                raise RuntimeError('boom')
            with patch.object(wsh.websockets, 'serve', side_effect=serve_boom), \
                 patch.object(wsh.asyncio, 'sleep', new=AsyncMock()):
                srv, task = await wsh.initialize_websocket_server(9084, lambda *_: None, 5)
                self.assertIsNone(srv)
                self.assertIsNone(task)
                self.assertEqual(err_calls['n'], 3)

        asyncio.run(run_ws_cases())

        # main_entry.py: initialize_main_server cleanup + run_main_server KeyboardInterrupt/fatal paths
        fake_status = MagicMock()
        fake_srv = MagicMock()
        cleanup_srv = AsyncMock()
        cleanup_res = AsyncMock()

        async def fake_lifecycle(handler, cleanup_interval_sec, port):
            return fake_srv, None

        async def fake_monitor(_sessions):
            return None

        with patch.object(me, 'validate_server_port', return_value=9084), \
             patch.object(me, 'setup_api_environment', return_value=object()), \
             patch.object(me, 'start_status_server', return_value=fake_status), \
             patch.object(me, 'start_monitoring_service', side_effect=fake_monitor), \
             patch.object(me, 'manage_server_lifecycle', side_effect=fake_lifecycle), \
             patch.object(me, 'cleanup_server', cleanup_srv), \
             patch.object(me, 'cleanup_resources', cleanup_res), \
             patch.object(me, 'get_active_sessions', return_value={}):
            res = asyncio.run(me.initialize_main_server(9084))
            self.assertIs(res[0], fake_srv)
            cleanup_srv.assert_awaited_once_with(fake_srv)
            cleanup_res.assert_awaited_once()
            fake_status.shutdown.assert_called_once()
            fake_status.server_close.assert_called_once()

        with patch.object(me, 'parse_server_port', return_value=9084), \
             patch.object(me.asyncio, 'run', side_effect=KeyboardInterrupt):
            me.run_main_server([])

        with patch.object(me, 'parse_server_port', return_value=9084), \
             patch.object(me.asyncio, 'run', side_effect=RuntimeError('fatal')):
            me.run_main_server([])


if __name__ == '__main__':
    unittest.main()
