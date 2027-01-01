"""Gemini Live lifecycle checks using the real task loop with in-memory peers."""
import asyncio
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

BASE = Path(__file__).resolve().parents[1] / 'server/gemini-backend/interactions/main_server_files'
PACKAGE = 'fixture_gemini_session.'
CORE = 'session_management.core.'
HANDLER = 'websocket_server.session_handler.'


def load(name):
    key = PACKAGE + name
    path = BASE.joinpath(*name.split('.')).with_suffix('.py')
    spec = importlib.util.spec_from_file_location(key, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    spec.loader.exec_module(module)
    return module


def stub(name, **attrs):
    sys.modules[PACKAGE + name] = NS(**attrs)


async def pending(*args, **kwargs):
    await asyncio.Future()


class LiveSessions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.dict(sys.modules, {
            'websockets': NS(protocol=NS(State=NS(CLOSED=3, CLOSING=2))),
        }))
        self.socket = NS(remote_address='loopback', close=AsyncMock(), state=1)
        self.monitor = NS(is_websocket_open=Mock(return_value=True), safe_send=AsyncMock())
        self.errors = NS(handle_session_error=AsyncMock(), handle_session_slot_error=AsyncMock(),
                         send_session_closed_message=AsyncMock(), handle_session_tasks_error=AsyncMock())
        self.error_counts = Mock()
        self.safe_send = AsyncMock()
        stub('api_configuration.gemini_config', MAIN_MODEL='active', create_gemini_config=lambda **kw: kw)
        stub(CORE + 'utils', safe_send=self.safe_send)
        stub('error_handling.api_error_handler', api_error_handler=self.error_counts)
        stub('error_handling', api_error_handler=self.error_counts)
        self.registry = load(CORE + 'session_registry')
        self.registry.time = NS(time=lambda: 400)
        self.limits = load(CORE + 'session_limits')
        self.cleanup = load(CORE + 'session_cleanup')
        self.sessions = self.registry.active_sessions
        stub('session_management.session_manager', active_sessions=self.sessions,
             session_semaphore=self.limits.session_semaphore, semaphore_acquired=self.limits.semaphore_acquired,
             MAIN_MODEL_SESSION_LIMIT=self.limits.MAIN_MODEL_SESSION_LIMIT,
             cleanup_resources=self.cleanup.cleanup_resources,
             register_active_session=self.registry.register_active_session,
             update_session_activity=self.registry.update_session_activity)
        stub('audio_processing.audio_processor', AudioProcessor=Mock())
        stub('session_management.connection_monitor', ConnectionMonitor=Mock())
        stub('error_handling.session_error_handler', SessionErrorHandler=Mock())
        self.connection = load(HANDLER + 'connection_setup')

    async def test_only_peers_of_the_same_role_are_replaced(self):
        others = [NS(close=AsyncMock()), NS(close=AsyncMock())]
        for key, socket in enumerate([self.socket, *others]):
            self.registry.register_active_session(key, socket)
        self.registry.set_session_role(2, ' World_Book_Narration ')
        self.assertEqual(await self.registry.disconnect_other_sessions(0), 1)
        self.socket.close.assert_not_awaited()
        self.assertEqual(others[0].close.await_args.kwargs['code'], 4001)
        others[1].close.assert_not_awaited()
        self.assertEqual(self.registry.get_session_info(2)['session_role'], 'world_book_narration')
        self.assertEqual(self.registry.get_active_sessions()[0]['remote'], 'loopback')

    async def test_slot_timeout_and_double_cleanup_do_not_over_release(self):
        limit = self.limits.MAIN_MODEL_SESSION_LIMIT
        self.assertEqual(limit, 2)
        self.assertEqual(self.limits.get_session_limit_for_model('GEMINI-2.5-FLASH-NATIVE-AUDIO-PREVIEW-12-2025'), 1)
        for cid in ['a', 'b']:
            self.registry.register_active_session(cid, self.socket)
            self.assertTrue(await self.limits.acquire_session_slot(self.socket, cid, timeout=1))
        self.assertFalse(await self.limits.acquire_session_slot(self.socket, 'c', timeout=0))
        self.assertTrue(json.loads(self.safe_send.await_args.args[1])['is_error'])
        self.assertEqual(self.limits.semaphore_acquired, {'a', 'b'})
        for _ in range(2):
            await self.cleanup.cleanup_resources('b')
        self.assertNotIn('b', self.sessions)
        self.assertTrue(await self.limits.acquire_session_slot(self.socket, 'c', timeout=1))
        self.assertTrue(self.limits.session_semaphore.locked())
        self.error_counts.cleanup_connection.assert_called_with('b')

    async def test_disconnect_while_acquiring_releases_slot_and_cleans_connection(self):
        self.monitor.is_websocket_open.side_effect = [True, False, False]
        acquire = self.connection.acquire_session_slot
        self.registry.register_active_session('b', self.socket)
        self.assertFalse(await acquire(self.monitor, self.errors, 'b'))
        self.assertNotIn('b', self.sessions)
        self.assertFalse(self.limits.semaphore_acquired)
        self.error_counts.cleanup_connection.assert_called_once_with('b')
        self.assertFalse(await acquire(self.monitor, self.errors, 'c'))
        self.errors.handle_session_slot_error.assert_awaited_once_with('closed_before_acquire')
        self.assertEqual(self.monitor.safe_send.await_count, 1)

    async def test_periodic_cleanup_reclaims_orphans_and_expired_sessions_only(self):
        for cid in ['orphan', 'old']:
            self.assertTrue(await self.limits.acquire_session_slot(self.socket, cid, timeout=1))
        for cid, last in [('old', 99), ('edge', 100), ('recent', 0)]:
            self.registry.register_active_session(cid, self.socket)
            self.sessions[cid]['last_active'] = last
        self.registry.update_session_activity('recent')
        self.cleanup.time = NS(time=lambda: 400)
        self.cleanup.asyncio = NS(sleep=AsyncMock(side_effect=[None, asyncio.CancelledError()]))
        with self.assertRaises(asyncio.CancelledError):
            await self.cleanup.periodic_cleanup(20)
        self.assertEqual(set(self.sessions), {'edge', 'recent'})
        self.assertFalse(self.limits.semaphore_acquired)
        self.assertEqual(self.sessions['recent']['last_active'], 400)
        for cid in ['new1', 'new2']:
            self.assertTrue(await self.limits.acquire_session_slot(self.socket, cid, timeout=1))

    async def run_loop(self, config, *, rotate=False, failure=None):
        self.keep = NS(start_keep_alive=AsyncMock(), stop=AsyncMock())
        self.audio = NS(process_audio_queue=AsyncMock(side_effect=pending))
        self.sender = AsyncMock(side_effect=pending)
        async def finish(**kwargs):
            self.monitor.planned_session_rotation = rotate
        self.receiver = AsyncMock(side_effect=finish)
        stub('session_management.keep_alive_manager', KeepAliveManager=lambda *args: self.keep)
        stub('websocket_server.message_processor', send_to_gemini=self.sender)
        stub('response_processing.stream_handling.stream_controller', receive_from_gemini=self.receiver)
        stub('api_configuration.live_tools', build_live_tools=lambda: ['fixture-tool'])
        stub('api_configuration.model_registry', resolve_live_model=lambda name: 'active',
             model_capabilities=lambda kind, name: {'output_audio_transcription': True})
        loop = load(HANDLER + 'session_loop')
        self.live = object()
        @contextlib.asynccontextmanager
        async def connect(**kwargs):
            self.request = kwargs
            if failure:
                raise failure
            yield self.live
        self.client = NS(aio=NS(live=NS(connect=connect)))
        self.registry.register_active_session(7, self.socket)
        monitor_task = asyncio.create_task(pending())
        try:
            await loop.execute_session_loop(self.socket, self.client, self.monitor, self.audio, self.errors,
                                            7, 'Voice', config, monitor_task)
            if not failure:
                self.errors.handle_session_tasks_error.assert_not_awaited()
                self.errors.handle_session_error.assert_not_awaited()
                self.assertTrue(monitor_task.cancelled())
                self.keep.start_keep_alive.assert_awaited_once()
                self.keep.stop.assert_awaited_once()
                self.audio.process_audio_queue.assert_awaited_once()
                self.sender.assert_awaited_once_with(self.live, self.socket, self.monitor, 7, self.audio, self.client)
                self.receiver.assert_awaited_once()
        finally:
            monitor_task.cancel()
            await asyncio.gather(monitor_task, return_exceptions=True)
        return [json.loads(c.args[0]) for c in self.monitor.safe_send.await_args_list]

    async def test_migration_preserves_setup_and_rotation_suppresses_terminal_close(self):
        setup = {'generationConfig': {'temperature': 0.2}, 'safetySettings': ['fixture'],
                 'systemInstruction': {'parts': [{'text': 'one'}, {}, {'text': 'two'}]},
                 'speechConfig': {'voiceConfig': {'prebuiltVoiceConfig': {'speakingRate': 1.2, 'pitch': 0.5}}}}
        notices = await self.run_loop(dict(model='retired', setup=setup, sequentialAudioPlay=True,
                                           responseTimeout=17, sessionResumptionHandle='  resume  '), rotate=True)
        self.assertEqual([n.get('type') for n in notices], ['model_migrated', None, 'session_ready'])
        self.assertEqual([notices[0]['from'], notices[0]['to']], ['retired', 'active'])
        self.assertTrue(notices[-1]['resumed'])
        self.assertEqual(self.request['model'], 'active')
        self.assertEqual(self.request['config'], dict(voice_name='Voice', generation_config=setup['generationConfig'],
            safety_settings=['fixture'], context='one\ntwo', speaking_rate=1.2, pitch=0.5, model_name='active',
            enable_input_transcription=False, enable_output_transcription=True, session_resumption_handle='resume',
            tools=['fixture-tool']))
        self.assertEqual(self.sessions[7]['remote'], 'loopback')
        self.assertIs(self.sessions[7]['session'], self.live)
        self.assertIs(self.sessions[7]['audio_processor'], self.audio)
        self.assertTrue(self.audio.is_sequential)
        self.assertEqual(self.receiver.await_args.kwargs['response_timeout'], 17)
        self.errors.send_session_closed_message.assert_not_awaited()

    async def test_narration_has_no_tools_and_does_not_request_a_second_transcript(self):
        notices = await self.run_loop(dict(sessionRole=' World_Book_Narration ', outputTranscriptionEnabled=False,
                                           setup={'systemInstruction': 'read'}))
        config = self.request['config']
        self.assertNotIn('tools', config)
        self.assertEqual(config['context'], 'read')
        self.assertFalse(config['enable_output_transcription'])
        self.assertTrue(self.receiver.await_args.kwargs['inline_transcription_mode'])
        self.assertEqual(notices[-1]['sessionRole'], 'world_book_narration')
        self.assertFalse(notices[-1]['resumed'])
        self.errors.send_session_closed_message.assert_awaited_once()

    async def test_rejected_resume_requests_a_clean_reconnect_once(self):
        notices = await self.run_loop(dict(sessionResumptionHandle='x' * 17000), failure=RuntimeError('stale handle'))
        self.assertEqual(len(self.request['config']['session_resumption_handle']), 16384)
        self.assertEqual(notices[-1]['type'], 'session_resumption_rejected')
        self.errors.handle_session_error.assert_not_awaited()
        self.keep.start_keep_alive.assert_not_awaited()

    async def test_quota_failure_does_not_loop_through_clean_reconnect(self):
        failure = RuntimeError('quota exceeded')
        notices = await self.run_loop(dict(sessionResumptionHandle='resume'), failure=failure)
        self.errors.handle_session_error.assert_awaited_once_with(failure, 'active')
        self.assertNotIn('session_resumption_rejected', [n.get('type') for n in notices])

    async def dispatch(self, config, *, accept=True, client_ok=True, voice='Voice'):
        self.slot = AsyncMock(return_value=accept)
        self.monitor.monitor_connection = pending
        self.audio = NS()
        self.nexus = AsyncMock()
        self.loop = AsyncMock()
        self.init_client = Mock(return_value=object() if client_ok else None)
        self.persist = Mock()
        self.release = AsyncMock(wraps=self.cleanup.cleanup_resources)
        self.cid = id(self.socket)
        self.registry.register_active_session(self.cid, self.socket)
        sys.modules[PACKAGE + HANDLER + 'connection_setup'] = NS(
            setup_connection_resources=lambda *args: (self.monitor, self.audio, self.errors),
            acquire_session_slot=self.slot)
        stub(HANDLER + 'config_manager', handle_initial_config=AsyncMock(return_value=(voice, config)))
        stub(HANDLER + 'session_loop', execute_session_loop=self.loop)
        stub(HANDLER + 'nexus_chat_session', execute_nexus_chat_session=self.nexus)
        stub(HANDLER + 'sonic_forge_session', execute_sonic_forge_with_fallback=AsyncMock())
        sys.modules.update({
            'main_server_files.session_management.session_manager': NS(
                cleanup_resources=self.release, disconnect_other_sessions=self.registry.disconnect_other_sessions,
                set_session_role=self.registry.set_session_role),
            'main_server_files.api_configuration.api_client_manager': NS(initialize_api_client=self.init_client),
            'main_server_files.api_configuration.api_key_manager': NS(persist_api_key=self.persist),
            'main_server_files.api_configuration.model_registry': NS(music_api_versions=Mock()),
        })
        handler = load('websocket_server.gemini_session_handler')
        await handler.gemini_session_handler(self.socket, None)
        self.release.assert_awaited_once_with(self.cid)
        self.assertNotIn(self.cid, self.sessions)
        self.errors.handle_session_error.assert_not_awaited()

    async def test_nexus_owns_neither_a_provider_client_nor_a_live_slot(self):
        await self.dispatch({'sessionRole': 'nexus_chat'})
        self.nexus.assert_awaited_once_with(self.socket, None, self.monitor, self.audio, self.cid)
        self.loop.assert_not_awaited()
        self.slot.assert_not_awaited()
        self.init_client.assert_not_called()
        self.persist.assert_not_called()

    async def test_declined_slot_prevents_provider_setup(self):
        await self.dispatch({'sessionRole': 'interactive'}, accept=False)
        self.slot.assert_awaited_once_with(self.monitor, self.errors, self.cid)
        self.loop.assert_not_awaited()
        self.init_client.assert_not_called()

    async def test_failed_initialization_does_not_store_the_proposed_setting(self):
        await self.dispatch({'apiKey': 'fixture-only'}, client_ok=False)
        self.persist.assert_not_called()
        self.loop.assert_not_awaited()
        message = json.loads(self.monitor.safe_send.await_args.args[0])
        self.assertTrue(message['is_error'])
        self.assertNotIn('fixture-only', message['text'])

    async def test_accepted_session_uses_one_client_for_both_loop_and_audio(self):
        await self.dispatch({'apiKey': 'fixture-only'})
        self.init_client.assert_called_once_with('fixture-only')
        self.persist.assert_called_once_with('fixture-only')
        self.assertIs(self.audio.client, self.init_client.return_value)
        self.assertIs(self.loop.await_args.args[1], self.audio.client)
        self.assertIs(self.loop.await_args.args[3], self.audio)
        self.assertEqual(self.loop.await_args.args[5:7], (self.cid, 'Voice'))

    async def test_missing_handshake_data_releases_registry_entry_without_starting_a_session(self):
        await self.dispatch({}, voice=None)
        self.slot.assert_not_awaited()
        self.loop.assert_not_awaited()
        self.nexus.assert_not_awaited()
        self.init_client.assert_not_called()
