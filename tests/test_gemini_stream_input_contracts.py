"""Offline Gemini input and stream contracts. No provider SDK or real history store."""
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
        lifecycle = load(STREAM + 'core.stream_lifecycle')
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
