"""Offline Gemini input and stream contracts. No provider SDK or real history store."""
import asyncio
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1] / 'server/gemini-backend/interactions/main_server_files'
BASE = 'main_server_files.'
STREAM = BASE + 'response_processing.stream_handling.'


def load(name):
    path = ROOT.joinpath(*name.removeprefix(BASE).split('.')).with_suffix('.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class GeminiStreamTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.history = Mock()
        self.tracker = Mock()
        self.monitor = SimpleNamespace(is_websocket_open=lambda: True, safe_send=AsyncMock())
        self.session = SimpleNamespace(send_client_content=AsyncMock(), send=AsyncMock())
        self.enterContext(patch.dict(sys.modules, {
            'google.genai': SimpleNamespace(types=SimpleNamespace(
                Blob=SimpleNamespace, Part=SimpleNamespace, Content=SimpleNamespace)),
            'websockets': SimpleNamespace(),
            BASE + 'chat_history.chat_history_handler': SimpleNamespace(save_chat_history=self.history),
            BASE + 'api_configuration.gemini_config': SimpleNamespace(
                MODEL='test', TimeoutConfig=SimpleNamespace(MAX_CONSECUTIVE_DEADLINE_ERRORS=2),
                usage_monitor=Mock()),
            BASE + 'status_monitoring.api_usage_monitor': SimpleNamespace(api_usage_tracker=self.tracker),
            BASE + 'error_handling.api_error_handler': SimpleNamespace(
                api_error_handler=SimpleNamespace(handle_api_error=AsyncMock(return_value=(True, 'retry')))),
            BASE + 'response_processing.response_handler': SimpleNamespace(GeminiResponseHandler=Mock()),
            STREAM + 'response_parser': SimpleNamespace(_receive_responses=AsyncMock())
        }))
        self.input = load(BASE + 'media_processing.realtime_input_processor')
        self.input.asyncio = SimpleNamespace(sleep=AsyncMock())
        self.input.time = Mock(time=Mock(return_value=100))
        sys.modules[STREAM + 'core.stream_error_logic'] = load(STREAM + 'core.stream_error_logic')
        self.lifecycle = lifecycle = load(STREAM + 'core.stream_lifecycle')
        self.stream = lifecycle.StreamSession(self.session, None, self.monitor, 'example', SimpleNamespace(audio_data=b''))

    async def submit(self, text, *media, **opts):
        chunks = [*media, {'mime_type': 'text/plain', 'data': text}]
        await self.input.process_realtime_input(
            dict(opts, realtime_input={'media_chunks': chunks}), self.session, self.monitor, None)

    async def test_hidden_context_is_consumed_once_and_never_saved_as_user_text(self):
        context = self.input.MODE2_TURN_CONTEXT_PREFIXES[0] + ' example]'
        options = dict(is_system_context=True, source='modular_gemini_context', silent_response=True)
        await self.submit(context, **options)
        self.session.send.assert_not_awaited()
        self.session.send_client_content.assert_not_awaited()
        self.history.assert_not_called()
        await self.submit('Question')
        self.history.assert_called_once_with('Question', is_user=True)
        first = self.session.send_client_content.await_args.kwargs['turns'].parts[0].text
        self.assertTrue(first.startswith(context))
        self.assertTrue(first.endswith('Question'))
        await self.submit('Next')
        self.assertEqual(self.session.send_client_content.await_args.kwargs['turns'].parts[0].text, 'Next')
        await self.submit(context, **options)
        self.input.time.time.return_value = 131
        await self.submit('Late')
        self.assertEqual(self.session.send_client_content.await_args.kwargs['turns'].parts[0].text, 'Late')
        self.assertEqual(self.monitor.mode2_pending_turn_context, '')

    async def test_silent_screen_frame_and_audio_ack_do_not_suppress_next_question(self):
        await self.submit('Observe', {'mime_type': 'audio/pcm', 'seq': 0},
                          {'mime_type': 'image/png', 'data': 'AA=='}, source='screen_share', silent_response=True)
        self.assertEqual(json.loads(self.monitor.safe_send.await_args.args[0]), {'audio_ack': 0})
        frame, description = self.session.send_client_content.await_args.kwargs['turns'].parts
        self.assertEqual(frame.inline_data.mime_type, 'image/png')
        self.assertEqual(frame.inline_data.data, 'AA==')
        self.assertEqual(description.text, 'Observe')
        self.assertTrue(self.monitor.screen_share_silent_response_pending)
        self.history.assert_not_called()
        await self.submit('What changed?', source='screen_share_user_message', screen_share={'silent': True})
        self.history.assert_called_once_with('What changed?', is_user=True)
        self.assertFalse(self.monitor.screen_share_silent_response_pending)
        self.assertTrue(json.loads(self.monitor.safe_send.await_args.args[0])['is_processing'])

    async def test_resumable_close_rotates_once_but_permission_and_deadline_errors_require_reconnect(self):
        self.monitor.session_resumption_handle = 'available'
        problem = RuntimeError('permission denied')
        problem.code = 1008
        await self.stream._handle_connection_closed(problem)
        self.assertEqual(json.loads(self.monitor.safe_send.await_args.args[0])['type'], 'session_reconnect_required')
        problem.code = 1011
        await self.stream._handle_connection_closed(problem)
        self.assertEqual(self.stream.error_handler.deadline_consecutive_errors, 1)
        self.assertEqual(self.tracker.log_error.call_args.args[1], 'deadline_error')
        await self.stream._handle_success()
        self.assertEqual(self.stream.error_handler.consecutive_errors, 0)
        await self.stream._handle_generic_error(RuntimeError('received 1008'))
        self.assertTrue(self.monitor.planned_session_rotation)
        self.assertEqual(json.loads(self.monitor.safe_send.await_args.args[0])['type'], 'session_go_away')
        await self.stream._handle_connection_closed(problem)
        self.assertEqual(self.monitor.safe_send.await_count, 3)
        self.assertEqual(self.tracker.log_error.call_count, 2)

    async def test_stream_retry_limits_and_idle_audio_flush(self):
        errors = self.stream.error_handler
        self.assertTrue((await errors.handle_deadline_error('first'))[0])
        self.assertFalse((await errors.handle_deadline_error('second'))[0])
        self.stream.response_handler.handle_turn_complete = AsyncMock()
        self.stream.audio_processor.audio_data = b'abc'
        await self.stream._handle_idle_timeout(1)
        self.stream.response_handler.handle_turn_complete.assert_awaited_once()
        self.assertEqual(errors.deadline_consecutive_errors, 0)
        retries = [(await errors.handle_general_error(RuntimeError('closed')))[0] for _ in range(5)]
        self.assertEqual(retries, [True, True, True, True, False])

    async def run_receiver(self, *responses):
        receiver = AsyncMock(side_effect=list(responses))
        self.lifecycle._receive_responses = receiver
        self.stream.response_timeout = 3
        self.lifecycle.usage_monitor.get_stats.return_value = stats()
        self.lifecycle.websockets.exceptions = SimpleNamespace(ConnectionClosed=Closed, ConnectionClosedOK=Normal)
        self.tracker.log_request_start.return_value = 27
        await self.stream.run()
        self.assertEqual(receiver.await_count, len(responses))
        self.tracker.log_request_completion.assert_called_once()
        index, success, elapsed = self.tracker.log_request_completion.call_args.args
        self.assertEqual(index, 27)
        self.assertGreaterEqual(elapsed, 0)
        return success

    async def test_normal_close_after_a_turn_does_not_trigger_reconnect(self):
        self.stream.retry_attempt = 2
        self.assertTrue(await self.run_receiver(None, Normal('done')))
        self.assertEqual(self.stream.retry_attempt, 0)
        self.tracker.log_error.assert_not_called()
        self.monitor.safe_send.assert_not_awaited()

    async def test_planned_rotation_ends_receiving_without_an_error(self):
        self.assertTrue(await self.run_receiver('rotate'))
        self.monitor.safe_send.assert_not_awaited()

    async def test_transport_deadline_is_classified_once_and_never_reported_as_success(self):
        self.assertFalse(await self.run_receiver(Closed('backend deadline')))
        self.assertEqual(self.tracker.log_error.call_args.args[1], 'deadline_error')
        self.assertEqual(self.monitor.safe_send.await_count, 1)
        self.assertEqual(json.loads(self.monitor.safe_send.await_args.args[0])['type'], 'session_reconnect_required')

    async def test_receiver_timeout_is_a_failure_not_an_idle_watchdog_tick(self):
        self.stream.response_handler.last_audio_time = 0
        self.stream.audio_processor.audio_data = b'pending'
        self.stream.response_handler.handle_turn_complete = AsyncMock()
        self.assertFalse(await self.run_receiver(TimeoutError('receive failed')))
        self.stream.response_handler.handle_turn_complete.assert_not_awaited()
        self.assertEqual(self.tracker.log_error.call_args.args[1], 'response_error')

    async def test_rotation_requires_a_resumption_handle_and_a_recoverable_reason(self):
        self.monitor.session_resumption_handle = 'fixture'
        self.assertFalse(await self.stream._prepare_resumable_rotation(RuntimeError('received 1008 RESOURCE_EXHAUSTED')))
        self.assertFalse(await self.run_receiver(RuntimeError('received 1008 quota exceeded')))
        self.assertFalse(getattr(self.monitor, 'planned_session_rotation', False))
        self.assertEqual(self.tracker.log_error.call_args.args[1], 'response_error')

    async def test_resumable_receive_error_does_not_publish_failure(self):
        self.monitor.session_resumption_handle = 'fixture'
        self.assertTrue(await self.run_receiver(RuntimeError('received 1008')))
        self.assertTrue(self.monitor.planned_session_rotation)
        self.assertEqual(json.loads(self.monitor.safe_send.await_args.args[0])['type'], 'session_go_away')
        self.tracker.log_error.assert_not_called()

    async def test_watchdog_extends_active_audio_then_cancels_and_drains_a_silent_receiver(self):
        import time
        receiver_done = asyncio.Event()
        async def receive(*args):
            try:
                await asyncio.Future()
            finally:
                receiver_done.set()
        turns = []
        async def tick(tasks, timeout):
            await asyncio.sleep(0)
            turns.append(timeout)
            if len(turns) > 2:
                raise RuntimeError('watchdog did not stop')
            self.stream.response_handler.last_audio_time = time.time() if len(turns) == 1 else 0
            return set(), tasks
        self.monitor.is_websocket_open = Mock(side_effect=[True, False])
        self.lifecycle.asyncio = Mock(wraps=asyncio, wait=tick)
        self.lifecycle._receive_responses = receive
        self.lifecycle.usage_monitor.get_stats.return_value = stats()
        self.stream.response_timeout = 5
        self.stream.audio_processor.audio_data = b'pending'
        self.stream.response_handler.handle_turn_complete = AsyncMock()
        await self.stream.run()
        self.assertEqual(turns, [5, 5])
        self.assertTrue(receiver_done.is_set())
        self.stream.response_handler.handle_turn_complete.assert_awaited_once()
        self.tracker.log_error.assert_not_called()


class Closed(Exception):
    code, reason = 1011, 'closed'


class Normal(Closed):
    code = 1000


def stats():
    return dict(requests=4, errors=1, error_rate=0.25, deadline_errors=1, deadline_error_rate=0.25)


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.now = 100
        self.sleep = AsyncMock()
        self.usage = Mock()
        self.usage.get_stats.return_value = stats()
        self.states = SimpleNamespace(CLOSING=2, CLOSED=3)
        self.enterContext(patch.dict(sys.modules, {
            'websockets': SimpleNamespace(protocol=SimpleNamespace(State=self.states),
                                         exceptions=SimpleNamespace(ConnectionClosed=Closed)),
            BASE + 'api_configuration.gemini_config': SimpleNamespace(usage_monitor=self.usage,
                TimeoutConfig=SimpleNamespace(CIRCUIT_BREAKER_COOLDOWN=40, MAX_CONSECUTIVE_DEADLINE_ERRORS=3,
                                              DEADLINE_RETRY_BASE_DELAY=5)),
        }))
        self.socket = SimpleNamespace(send=AsyncMock(), ping=AsyncMock(), state=1)
        self.touch = Mock()
        self.mod = load(BASE + 'session_management.connection_monitor')
        self.mod.time = SimpleNamespace(time=lambda: self.now)
        self.monitor = self.mod.ConnectionMonitor(self.socket, 7, self.touch)
        api = load(BASE + 'error_handling.api_error_handler')
        api.logging = Mock()
        api.asyncio = SimpleNamespace(get_event_loop=lambda: SimpleNamespace(time=lambda: self.now), sleep=self.sleep)
        api.random = SimpleNamespace(uniform=lambda a, b: 1)
        self.errors = api.api_error_handler
        sys.modules[api.__name__] = api
        key = BASE + 'error_handling.session_initialization_handler'
        sys.modules[key] = load(key)
        session = load(BASE + 'error_handling.session_error_handler')
        self.handler = session.SessionErrorHandler(self.monitor, 7, self.errors)

    async def error(self, message, model='stable', conn='7'):
        return await self.errors.handle_api_error(RuntimeError(message), conn, model)

    async def test_breaker_expires_at_the_exact_boundary_without_a_new_failure(self):
        for i in range(3):
            retry, _ = await self.error('DEADLINE_EXCEEDED')
            self.assertEqual(retry, i < 2)
        self.assertEqual([c.args[0] for c in self.sleep.await_args_list], [5, 10])
        self.assertEqual(self.usage.increment_deadline_error.call_count, 2)
        self.assertEqual(self.errors.get_connection_stats('7'),
                         dict(error_count=3, deadline_error_count=3, last_error_time=100))
        self.now += 39
        self.assertEqual(self.errors.get_circuit_breaker_status()['stable'], dict(active=True, remaining_cooldown=1))
        self.assertFalse((await self.error('network', conn='8'))[0])
        self.assertTrue((await self.error('network', 'other', '9'))[0])
        self.errors.cleanup_connection('7')
        self.assertEqual(self.errors.get_connection_stats('7'),
                         dict(error_count=0, deadline_error_count=0, last_error_time=0))
        self.now += 1
        self.assertEqual(self.errors.get_circuit_breaker_status()['stable'], dict(active=False, remaining_cooldown=0))
        self.assertTrue((await self.error('network'))[0])

    async def test_provider_quota_code_uses_cooldown_instead_of_immediate_retries(self):
        retry, note = await self.error('429 RESOURCE_EXHAUSTED')
        self.assertFalse(retry)
        self.assertIn('60 seconds', note)
        self.now += 59
        self.assertIn('1 seconds', (await self.error('quota exceeded', conn='8'))[1])
        self.now += 1
        self.assertTrue((await self.error('rate limit'))[0])
        self.assertIsNone(self.errors.quota_reset_time)
        self.sleep.assert_not_awaited()

    async def test_retry_backoff_is_bounded_by_category_and_isolated_by_connection(self):
        for i, (message, model, delays) in enumerate([
            ('socket closed', 'voice-preview', [1, 2]), ('TLS handshake', 'stable', [2, 4]),
            ('invalid model', 'alpha', [3, 6]), ('other', 'stable', [2, 4]),
        ]):
            with self.subTest(message=message):
                self.sleep.reset_mock()
                results = [await self.error(message, model, str(i)) for _ in range(3)]
                self.assertEqual([retry for retry, _ in results], [True, True, False])
                self.assertEqual([c.args[0] for c in self.sleep.await_args_list], delays)
        self.assertEqual(set(self.errors.get_circuit_breaker_status()), {'voice-preview'})

    async def test_error_messages_use_real_connection_envelopes_and_skip_closed_peers(self):
        h = self.handler
        await h.handle_session_error(RuntimeError('network'), 'audio-preview')
        await h.handle_session_slot_error('max_reached', 12)
        await h.handle_timeout_error()
        await h.handle_voice_config_timeout()
        await h.handle_voice_change_error(ValueError('invalid voice'))
        notices = [json.loads(c.args[0]) for c in self.socket.send.await_args_list]
        self.assertTrue(all(n['is_error'] and n['is_system_message'] for n in notices))
        self.assertTrue(notices[0]['should_retry'])
        self.assertEqual(notices[0]['model_name'], 'audio-preview')
        for notice, term in zip(notices, ['Preview', '12 concurrent', 'timeout', 'voice configuration', 'invalid voice'], strict=True):
            self.assertIn(term, notice['text'])
        self.now += 7
        await h.send_session_closed_message()
        await h.send_text_part_string('text')
        await h.send_image_part_string('image')
        await h.send_text_part_stream(b'text')
        await h.send_image_part_stream(b'image')
        sent = [c.args[0] for c in self.socket.send.await_args_list[5:]]
        self.assertEqual([json.loads(s)['text'] for s in sent[:3]], ['Session closed', 'text', 'image'])
        self.assertEqual(sent[3:], [b'text', b'image'])
        self.assertEqual(self.monitor.last_activity_time, 107)
        self.socket.state = self.states.CLOSING
        await h.handle_timeout_error()
        self.assertFalse(await self.monitor.safe_send('too late'))
        self.assertEqual(self.touch.call_count, 10)
        self.assertEqual(self.socket.send.await_count, 10)
        tasks = [Mock(done=Mock(return_value=x)) for x in [True, False]]
        await h.handle_session_tasks_error(RuntimeError('done'), tasks)
        tasks[0].cancel.assert_not_called()
        tasks[1].cancel.assert_called_once()

    async def test_failed_send_is_terminal_and_never_counts_as_activity(self):
        for failure in [Closed('gone'), RuntimeError('transport')]:
            self.socket.send.side_effect = failure
            monitor = self.mod.ConnectionMonitor(self.socket, 7, self.touch)
            self.assertFalse(await monitor.safe_send('first'))
            self.assertFalse(await monitor.safe_send('second'))
            self.assertFalse(monitor.is_websocket_open())
        self.assertEqual(self.socket.send.await_count, 2)
        self.touch.assert_not_called()

    async def test_monitor_warns_idle_peer_and_exits_on_missing_pong_without_real_delays(self):
        self.now += 91
        self.sleep.side_effect = [None] * 5
        self.socket.ping.side_effect = TimeoutError()
        self.mod.asyncio = SimpleNamespace(sleep=self.sleep, TimeoutError=TimeoutError)
        await self.monitor.monitor_connection()
        self.socket.ping.assert_awaited_once()
        self.assertFalse(self.monitor.connection_active)
        self.assertEqual(self.sleep.await_count, 4)
        self.assertTrue(all('90 seconds' in json.loads(c.args[0])['text'] for c in self.socket.send.await_args_list))
        self.assertGreater(self.socket.send.await_count, 0)
        self.touch.assert_not_called()

    def processor(self):
        self.transcribe = Mock(return_value='fixture transcript')
        sys.modules['google'] = SimpleNamespace(genai=Mock())
        sys.modules[BASE + 'transcription.vosk_handler'] = SimpleNamespace(
            get_transcriber=lambda: SimpleNamespace(transcribe=self.transcribe))
        audio = load(BASE + 'audio_processing.audio_processor')
        return audio.AudioProcessor(self.socket, 7, update_activity_callback=self.touch)

    async def test_turn_cannot_complete_while_the_last_dequeued_chunk_is_still_sending(self):
        processor = self.processor()
        sending, release = asyncio.Event(), asyncio.Event()
        async def send(data):
            sending.set()
            await release.wait()
        self.socket.send.side_effect = send
        processor.is_sequential = True
        await processor.process_audio_data(b'first')
        worker = asyncio.create_task(processor.process_audio_queue())
        try:
            await asyncio.wait_for(sending.wait(), 1)
            self.assertTrue(processor.audio_queue.empty())
            completion = asyncio.create_task(processor.process_turn_complete(skip_transcription=True))
            await asyncio.sleep(0)
            self.assertFalse(completion.done())
            self.assertTrue(processor.is_playing_audio)
            release.set()
            await asyncio.wait_for(completion, 1)
            self.assertFalse(processor.is_playing_audio)
            self.assertEqual(processor.audio_data, b'')
            self.assertEqual(json.loads(self.socket.send.await_args.args[0]), {'audio': 'Zmlyc3Q=', 'sequential': True})
            self.transcribe.assert_not_called()
        finally:
            release.set()
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    async def test_direct_audio_retries_once_and_transcribes_the_ordered_turn_only(self):
        processor = self.processor()
        self.socket.send.side_effect = [RuntimeError('busy'), None, None, None]
        await processor.process_audio_data(b'a')
        await processor.process_audio_data(b'b')
        await processor.process_turn_complete()
        self.transcribe.assert_called_once_with(b'ab')
        sent = [json.loads(c.args[0]) for c in self.socket.send.await_args_list]
        self.assertEqual(sent[:3], [{'audio': value, 'sequential': False} for value in ('YQ==', 'YQ==', 'Yg==')])
        self.assertEqual(sent[3], {'text': 'fixture transcript', 'type': 'transcription', 'is_transcription': True})
        self.assertEqual(self.touch.call_count, 3)
        self.assertEqual(processor.audio_data, b'')
        self.socket.state = self.states.CLOSED
        await processor.process_audio_data(b'late')
        await processor.process_turn_complete()
        self.assertEqual(processor.audio_data, b'')
        self.assertEqual(self.socket.send.await_count, 4)
        self.transcribe.assert_called_once()

    async def test_reset_releases_the_backpressured_producer_and_queue_join(self):
        processor = self.processor()
        for _ in range(processor.audio_queue.maxsize):
            await processor.audio_queue.put(b'old')
        blocked = asyncio.create_task(processor.process_audio_data(b'next', True))
        await asyncio.sleep(0)
        self.assertFalse(blocked.done())
        processor.reset()
        await asyncio.wait_for(blocked, 1)
        processor.reset()
        await asyncio.wait_for(processor.audio_queue.join(), 1)
        self.assertTrue(processor.audio_queue.empty())
