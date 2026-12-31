"""Exercise control-plane decisions with inert OS, browser and worker boundaries."""
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from server_modules import audioflix_spotify_edge_queue as queue
from server_modules import audioflix_spotify_edge_session as edge
from server_modules import eveos_control_replace as control
from server_modules import matrix_immersive_frame as frame
from server_modules import matrix_taskbar_control as tray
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


class MatrixTaskbarTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tray, '_SESSION', {}))
        self.shell = self.enterContext(patch.object(tray.ctypes, 'WinDLL', create=True)).return_value
        self.frames = self.enterContext(patch.object(tray, 'matrix_immersive_frame'))
        self.frames.capture_and_suppress.return_value = {'clientAligned': True}
        self.threads = self.enterContext(patch.object(tray, 'threading', Mock(wraps=threading)))
        self.threads.Thread = Mock()
        self.worker = self.enterContext(patch.object(tray, 'subprocess'))
        self.process = self.worker.Popen.return_value
        self.state = 2

        def appbar(message, pointer):
            data = pointer._obj
            self.assertEqual(data.cbSize, tray.ctypes.sizeof(tray.APPBARDATA))
            if message == tray.ABM_SETSTATE:
                self.state = data.lParam
                return 1
            self.assertEqual(message, tray.ABM_GETSTATE)
            return self.state

        self.shell.SHAppBarMessage.side_effect = appbar

    def test_session_reuses_the_owner_and_only_the_owner_can_restore(self):
        result = tray.set_taskbar_autohide('first', 41, True)
        self.assertEqual((result['taskbarOriginalState'], result['taskbarState']), (2, 3))
        self.assertTrue(result['clientAligned'])
        stop = tray._SESSION['stop']
        self.assertTrue(tray.set_taskbar_autohide('first', 41, True)['taskbarAutoHide'])
        self.assertFalse(tray.set_taskbar_autohide('stale', None, False)['taskbarRestored'])
        self.assertEqual(self.state, 3)
        self.assertFalse(stop.is_set())
        self.worker.Popen.assert_called_once()
        self.assertEqual(self.worker.Popen.call_args.args[0][-3:], ['--watchdog', '2', '3'])
        self.assertEqual(self.threads.Thread.call_count, 3)
        self.shell.IsWindow.return_value = False
        with patch.object(stop, 'wait', return_value=False):
            tray._watch_window('first', 41, stop)
        self.assertTrue(stop.is_set())
        self.assertEqual(self.state, 2)
        self.frames.restore.assert_called_once_with({'clientAligned': True})
        self.assertEqual(self.process.stdin.method_calls, [call.write(b'cancel\n'), call.flush(), call.close()])
        self.assertFalse(tray.restore_taskbar_session())

    def test_verification_failure_rolls_back_and_cancels_even_when_pipe_is_broken(self):
        self.process.stdin.write.side_effect = BrokenPipeError
        with patch.object(tray, '_write_taskbar_state', side_effect=[7, 2]) as write, \
             patch.object(tray, '_taskbar_state', side_effect=[2, 3]):
            with self.assertRaisesRegex(OSError, 'verification mismatch'):
                tray.set_taskbar_autohide('failed', 9, True)
        self.assertEqual(write.call_args_list, [call(3), call(2)])
        self.process.stdin.close.assert_called_once()
        self.frames.restore.assert_called_once()
        self.threads.Thread.assert_not_called()
        self.assertEqual(tray._SESSION, {})

    def test_watchdog_only_recovers_owned_state_on_unexpected_eof(self):
        with patch.object(tray, 'sys') as system, patch.object(tray, 'os', name='platform') as platform:
            platform.name = 'nt'
            for line, current, writes in [(b'cancel\n', 3, []), (b'', 7, []), (b'', 3, [call(2)])]:
                system.stdin.buffer.readline.return_value = line
                with patch.object(tray, '_taskbar_state', return_value=current), \
                     patch.object(tray, '_write_taskbar_state') as write:
                    tray._watchdog_main(2, 3)
                    self.assertEqual(write.call_args_list, writes)

    def test_edge_guard_resizes_reveals_and_demotes_without_changing_auto_hide(self):
        ui = self.shell
        ui.GetSystemMetrics.side_effect = [100, 80, 120, 90, 120, 90]
        ui.CreateWindowExW.return_value = 17
        ui.FindWindowW.return_value = 23
        ui.PeekMessageW.return_value = 0
        ui.GetWindowRect.return_value = False
        stop = Mock()
        stop.wait.side_effect = [False, False, True]
        def point(pointer):
            pointer._obj.x, pointer._obj.y = 20, 89 if stop.wait.call_count == 2 else 40
            return True
        ui.GetCursorPos.side_effect = point
        tray._edge_guard_loop(stop, 2, 3)
        styles = ui.CreateWindowExW.call_args.args[0]
        for style in (tray.WS_EX_TRANSPARENT, tray.WS_EX_LAYERED, tray.WS_EX_NOACTIVATE):
            self.assertTrue(styles & style)
        moves = [c.args for c in ui.SetWindowPos.call_args_list]
        self.assertEqual(moves[0][2:6], (0, 88, 120, 2))
        self.assertEqual([m[1] for m in moves if m[0] == 23], [tray.HWND_TOPMOST, tray.HWND_NOTOPMOST])
        ui.UpdateWindow.assert_called_once_with(17)
        ui.ShowWindow.assert_called_once_with(17, tray.SW_HIDE)
        ui.DestroyWindow.assert_called_once_with(17)
        ui.SHAppBarMessage.assert_not_called()


class MatrixLockTests(unittest.TestCase):
    def setUp(self):
        self.ui = self.enterContext(patch.object(window, '_user32')).return_value
        self.enterContext(patch.object(window.ctypes, 'set_last_error', create=True))
        self.enterContext(patch.object(window.ctypes, 'get_last_error', return_value=0, create=True))
        self.enterContext(patch.object(window, '_ACTIVE_LOCKS', {}))

    def test_window_matching_ignores_invisible_and_unrelated_titles_and_rejects_ambiguity(self):
        titles = {1: 'other-token', 2: window.TITLE_PREFIX + 'token', 3: window.TITLE_PREFIX + 'token'}
        ui = self.ui
        ui.EnumWindows.side_effect = lambda callback, param: all(callback(i, param) for i in titles)
        ui.IsWindowVisible.side_effect = lambda handle: handle != 3
        ui.GetWindowTextLengthW.side_effect = lambda handle: len(titles[handle])
        ui.GetWindowTextW.side_effect = lambda handle, buf, length: setattr(buf, 'value', titles[handle])
        self.assertEqual(window._find_matrix_window('token'), (2, titles[2], 1))
        ui.IsWindowVisible.side_effect = None
        ui.IsWindowVisible.return_value = True
        self.assertEqual(window._find_matrix_window('token'), (None, '', 2))

    def test_lock_preserves_existing_styles_and_rolls_back_failed_reposition(self):
        locked = 16 | window.WS_EX_NOACTIVATE | window.WS_EX_APPWINDOW
        self.ui.GetWindowLongW.side_effect = [16, locked, 16]
        self.ui.SetWindowPos.side_effect = [True, False]
        result = window._apply_window_lock(4, True)
        self.assertEqual((result['styleBefore'], result['styleAfter']), (16, locked))
        self.assertTrue(self.ui.SetWindowPos.call_args.args[-1] & window.SWP_NOACTIVATE)
        with self.assertRaisesRegex(OSError, 'SetWindowPos failed'):
            window._apply_window_lock(4, True)
        self.assertEqual([c.args[2] for c in self.ui.SetWindowLongW.call_args_list], [locked, locked, 16])

    def test_old_monitor_cannot_retire_replacement_or_steal_foreground(self):
        self.ui.GetWindowLongW.return_value = window.WS_EX_NOACTIVATE | window.WS_EX_APPWINDOW
        self.ui.GetForegroundWindow.return_value = 11
        self.ui.GetWindow.side_effect = [8, 11, 0]
        self.assertFalse(window._lock_needs_reassertion(self.ui, 4))
        self.assertTrue(window._lock_needs_reassertion(self.ui, 4))
        self.ui.GetForegroundWindow.return_value = 4
        old, new = Mock(), Mock()
        old.wait.return_value = False
        window._ACTIVE_LOCKS['token'] = {'stop': new}
        with patch.object(window, '_apply_window_lock', side_effect=OSError) as lock:
            window._enforcement_loop('token', 4, old)
        lock.assert_called_once_with(4, True)
        self.assertFalse(old.set.called)
        self.assertTrue(window._stop_enforcement('token'))
        new.set.assert_called_once()
