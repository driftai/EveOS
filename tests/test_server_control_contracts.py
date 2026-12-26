"""Exercise control-plane decisions with inert OS, browser and worker boundaries."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from server_modules import audioflix_spotify_edge_queue as queue
from server_modules import audioflix_spotify_edge_session as edge
from server_modules import eveos_control_replace as control
from server_modules import matrix_immersive_frame as frame
from server_modules import matrix_window_control as window


class MatrixControlTests(unittest.TestCase):
    def test_window_identity_lock_and_closed_window_release(self):
        token = 'fixture-window'
        with (patch.object(window, 'is_supported', return_value=True),
              patch.object(window, '_find_matrix_window') as find,
              patch.object(window, '_apply_window_lock', return_value={'ok': True}) as apply,
              patch.object(window, '_start_enforcement') as start,
              patch.object(window, '_stop_enforcement') as stop,
              patch.object(window, '_set_taskbar_autohide', return_value={'ok': True}) as taskbar,
              patch.object(window, '_restore_taskbar_session') as restore):
            self.assertFalse(window.apply_request({'token': 'bad'})['ok'])
            self.assertFalse(window.apply_request({'token': token, 'action': 'other'})['ok'])
            find.assert_not_called()
            request = {'token': token, 'enabled': True}
            find.return_value = (None, '', 2)
            self.assertFalse(window.apply_request(request)['ok'])
            apply.assert_not_called()
            self.assertFalse(window.apply_request(dict(request, action='immersive-taskbar'))['ok'])
            restore.assert_called_once_with(token)
            find.return_value = (9, 'Matrix', 1)
            self.assertEqual(window.apply_request(request)['enforcement'], 'continuous')
            start.assert_called_once_with(token, 9)
            self.assertEqual(window.apply_request({'token': token})['enforcement'], 'off')
            self.assertEqual(apply.call_args_list, [call(9, True), call(9, False)])
            self.assertTrue(window.apply_request(dict(request, action='immersive-taskbar'))['ok'])
            self.assertTrue(window.apply_request({'token': token, 'action': 'immersive-taskbar'})['ok'])
            self.assertEqual(taskbar.call_args_list, [call(token, 9, True), call(token, None, False)])
            find.return_value = (None, '', 0)
            self.assertTrue(window.apply_request({'token': token})['windowClosed'])
            stop.assert_called_with(token)
            find.side_effect = OSError('gone')
            self.assertFalse(window.apply_request(request)['ok'])
            self.assertEqual(stop.call_count, 3)

    def test_frame_aligns_negative_monitor_and_preserves_unrelated_style_changes(self):
        rect = frame.target_outer_rect((0, 0, 820, 640), (8, 30, 808, 630), (-1920, 0, 0, 1080))
        self.assertEqual(rect, (-1928, -30, 12, 1090))
        api = Mock()
        mask = frame.IMMERSIVE_FRAME_STYLE_MASK
        with (patch.object(frame, '_api', return_value=api),
              patch.object(frame, '_read_style', side_effect=[mask | 1, mask | 1, 1, 3]),
              patch.object(frame, '_write_style') as write,
              patch.object(frame, '_read_border', return_value=7),
              patch.object(frame, '_write_border') as border,
              patch.object(frame, '_geometry', side_effect=[
                  {'clientAligned': False, 'targetOuterRect': rect}, {'clientAligned': True}])):
            saved = frame.capture_and_suppress(9)
            self.assertTrue(saved['clientAligned'])
            api.SetWindowPos.assert_called_once_with(
                9, None, -1928, -30, 1940, 1120, frame.SWP_NOACTIVATE | frame.SWP_NOOWNERZORDER)
            self.assertTrue(frame.restore(saved))
            self.assertEqual(write.call_args_list, [call(api, 9, 1), call(api, 9, mask | 3)])
            self.assertEqual(border.call_args_list, [call(9, frame.DWMWA_COLOR_NONE), call(9, 7)])
            api.IsWindow.return_value = False
            self.assertFalse(frame.restore(saved))
            with self.assertRaises(OSError):
                frame.reassert(saved)


class EdgeQueueTests(unittest.TestCase):
    def setUp(self):
        entries = [dict(itemId=i, spotifyUri='spotify:track:' + i * 22, gain=0.5) for i in 'ab']
        self.owner = SimpleNamespace(
            _lock=threading.RLock(), _running=True, _status='playing', _generation=3,
            _media_revision=7, _manual_pause_revision=-1, _ended_revision=-1, _uri=entries[0]['spotifyUri'],
            _record=Mock(), _requested_device_id='test', _failure_terminal=True, _failure_revision=7,
            _failure_kind='provider-start-timeout', _failure_reason='timeout')
        self.data = dict(index=0, entries=entries, expectedRevision=7, runId=2)
        self.thread = self.enterContext(patch.object(queue, 'threading', Mock())).Thread
        self.enterContext(patch.object(queue, 'time', Mock(monotonic=lambda: 100)))
        self.switch = self.enterContext(patch.object(edge, 'switch_track'))

    def run_claim(self):
        self.thread.return_value.start.assert_called_once()
        job = self.thread.call_args.kwargs
        job['target'](*job['args'])

    def test_exact_lease_claim_advances_once_and_stops_at_end(self):
        owner = self.owner
        for bad in [dict(index=-1), dict(expectedRevision=6), dict(runId=None),
                    dict(entries=[self.data['entries'][0]]), dict(index=1)]:
            self.assertFalse(queue.arm(owner, {**self.data, **bad})['ok'])
        lease = queue.arm(owner, self.data)['queueLease']
        self.assertEqual(queue.arm(owner, self.data)['queueLease'], lease)
        self.assertNotIn('entries', lease)
        self.assertFalse(queue.on_ended(owner, 7))
        owner._ended_revision = 7
        owner._manual_pause_revision = 7
        self.assertFalse(queue.on_ended(owner, 7))
        owner._manual_pause_revision = -1
        self.assertTrue(queue.on_ended(owner, 7))
        self.assertFalse(queue.on_ended(owner, 7))
        self.assertFalse(queue.on_terminal(owner, 7))

        def switch(target, payload):
            target._media_revision += 1
            return {'ok': True}

        self.switch.side_effect = switch
        self.run_claim()
        self.switch.assert_called_once_with(owner, {
            'spotifyUri': self.data['entries'][1]['spotifyUri'], 'deviceId': 'test', 'gain': 0.5})
        self.assertEqual(queue.public(owner)['itemId'], 'b')
        self.assertEqual(queue.public(owner)['revision'], 8)
        owner._ended_revision = 8
        self.thread.reset_mock()
        self.assertTrue(queue.on_ended(owner, 8))
        self.run_claim()
        self.assertEqual(queue.public(owner)['state'], 'finished')
        self.assertEqual(self.switch.call_count, 1)

    def test_terminal_failure_and_disarm_during_handoff(self):
        owner = self.owner
        lease = queue.arm(owner, self.data)['queueLease']
        owner._failure_kind = 'unknown'
        self.assertFalse(queue.on_terminal(owner, 7))
        owner._failure_kind = 'provider-start-timeout'
        self.assertTrue(queue.on_terminal(owner, 7))
        self.assertFalse(queue.on_terminal(owner, 7))
        self.assertEqual(queue.public(owner)['failures'][0]['itemId'], 'a')
        self.assertFalse(queue.command(owner, 'queue-disarm', {'leaseId': 'other'})['ok'])
        self.assertTrue(queue.command(owner, 'queue-disarm', lease)['ok'])
        self.run_claim()
        self.switch.assert_not_called()
        self.assertEqual(queue.public(owner)['state'], 'disarmed')


class ReplacementTests(unittest.TestCase):
    def test_retirement_requires_matching_owner_and_acknowledged_worker(self):
        with (patch.object(control, '_health', return_value={'instanceId': 'old', 'sourceFingerprint': 'v1'}),
              patch.object(control, 'subprocess', Mock()) as process,
              patch.object(control, '_schedule_current_exit') as retire):
            def request(port, old='old', source='v1'):
                return control.request_replacement(port, current_instance_id=old, current_source_fingerprint=source,
                                                   expected_source_fingerprint='v2', retire_current=True)

            for result in [request(0), request('bad'), request(1234, 'other'), request(1234, source='v0')]:
                self.assertFalse(result['accepted'])
            process.Popen.assert_not_called()
            process.CREATE_NEW_PROCESS_GROUP = process.CREATE_NO_WINDOW = 0
            process.Popen.side_effect = OSError('denied')
            self.assertFalse(request(1234)['accepted'])
            retire.assert_not_called()
            process.Popen.side_effect = None
            result = request(1234)
            self.assertTrue(result['accepted'])
            retire.assert_called_once_with()
            self.assertEqual(process.Popen.call_args.args[0][-4:],
                             ['--expected-fingerprint', 'v2', '--operation', result['operationId']])

    def test_worker_requires_new_identity_scoped_startup_and_expected_source(self):
        ready = dict(instanceId='new', sourceFingerprint='v2', scopedStartup=True)
        for statuses, code, stage in [
            ([ready], 2, 'identity-changed-before-worker-launch'),
            ([None, dict(ready, sourceFingerprint='v1'), dict(ready, scopedStartup=False), ready], 0, 'ready')
        ]:
            with self.subTest(stage=stage), patch.object(control, '_write_artifact') as record, \
                    patch.object(control, '_health', side_effect=statuses) as health, \
                    patch.object(control, '_port_available', return_value=True), \
                    patch.object(control, '_launch_replacement') as launch, patch.object(control, 'time') as clock:
                clock.monotonic.side_effect = range(10)
                launch.return_value.poll.return_value = None
                self.assertEqual(control.run_worker(1234, 'old', 'v2', 'operation'), code)
                self.assertEqual(health.call_count, len(statuses))
                self.assertEqual(launch.call_count, int(code == 0))
                self.assertEqual(record.call_args.args[0]['stage'], stage)
                self.assertEqual(record.call_args.args[0]['ok'], code == 0)
