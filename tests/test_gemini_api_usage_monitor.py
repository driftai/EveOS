"""Behavioral unit tests for server/gemini-backend APIUsageTracker diagnostics."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest


def load_api_usage_monitor():
    root = Path(__file__).resolve().parents[1]
    mod_path = root / 'server/gemini-backend/interactions/main_server_files/status_monitoring/api_usage_monitor.py'
    pkg = types.ModuleType('msf_pkg')
    pkg.__path__ = []
    cfg_pkg = types.ModuleType('msf_pkg.api_configuration')
    cfg_pkg.__path__ = []
    cfg_mod = types.ModuleType('msf_pkg.api_configuration.gemini_config')
    cfg_mod.usage_monitor = types.SimpleNamespace(get_stats=lambda: {'requests': 2})
    cfg_mod.TimeoutConfig = types.SimpleNamespace(
        RESPONSE_TIMEOUT=30, RESPONSE_TIMEOUT_EXTENDED=60, WEBSOCKET_PING_TIMEOUT=20,
        CIRCUIT_BREAKER_COOLDOWN=45, MAX_CONSECUTIVE_DEADLINE_ERRORS=3,
    )
    err_pkg = types.ModuleType('msf_pkg.error_handling')
    err_pkg.__path__ = []
    err_mod = types.ModuleType('msf_pkg.error_handling.api_error_handler')
    cb_state = {'gemini-live': {'active': False, 'remaining_cooldown': 0}}
    err_mod.api_error_handler = types.SimpleNamespace(get_circuit_breaker_status=lambda: cb_state)
    stat_pkg = types.ModuleType('msf_pkg.status_monitoring')
    stat_pkg.__path__ = []
    injected = {
        'msf_pkg': pkg, 'msf_pkg.api_configuration': cfg_pkg,
        'msf_pkg.api_configuration.gemini_config': cfg_mod,
        'msf_pkg.error_handling': err_pkg, 'msf_pkg.error_handling.api_error_handler': err_mod,
        'msf_pkg.status_monitoring': stat_pkg,
    }
    saved = {k: sys.modules.get(k) for k in injected}
    try:
        sys.modules.update(injected)
        spec = importlib.util.spec_from_file_location('msf_pkg.status_monitoring.api_usage_monitor', mod_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, cb_state
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


class APIUsageTrackerTests(unittest.TestCase):
    def test_tracks_requests_errors_timeouts_reports_and_exports(self):
        mod, cb_state = load_api_usage_monitor()
        tracker = mod.APIUsageTracker()

        i0 = tracker.log_request_start('conn-1', 'live')
        tracker.log_request_completion(i0, success=True, response_time=10.0)
        i1 = tracker.log_request_start('conn-1', 'live')
        tracker.log_request_completion(i1, success=True, response_time=60.0)
        i2 = tracker.log_request_start('conn-2', 'chat')
        tracker.log_request_completion(i2, success=False, response_time=5.0)
        tracker.log_error('conn-2', 'deadline', 'Deadline exceeded', is_deadline_error=True)
        tracker.log_timeout('conn-2', 30.0)

        stats = tracker.get_current_stats()
        self.assertEqual(stats['request_stats']['total_requests'], 3)
        self.assertEqual(stats['request_stats']['successful_requests'], 2)
        self.assertEqual(stats['request_stats']['failed_requests'], 1)
        self.assertEqual(stats['request_stats']['timeout_requests'], 1)
        self.assertAlmostEqual(stats['performance_metrics']['average_response_time'], 35.0)
        self.assertAlmostEqual(stats['performance_metrics']['peak_response_time'], 60.0)
        self.assertEqual(stats['error_stats']['total_errors'], 2)
        self.assertEqual(stats['error_stats']['deadline_errors'], 1)
        self.assertEqual(stats['connection_metrics']['conn-2']['deadline_errors'], 1)

        cb_state['gemini-live'] = {'active': True, 'remaining_cooldown': 15}
        report = tracker.get_diagnostic_report()
        self.assertIn('High deadline error rate', report)
        self.assertIn('High overall error rate', report)
        self.assertIn('Slow response times', report)
        self.assertIn('gemini-live: ACTIVE', report)

        self.assertEqual(tracker._format_duration(42.5), '42.5s')
        self.assertEqual(tracker._format_duration(180.0), '3.0m')
        self.assertEqual(tracker._format_duration(7200.0), '2.0h')

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'usage.json'
            tracker.export_logs(str(out))
            exported = json.loads(out.read_text(encoding='utf-8'))
            self.assertEqual(len(exported['request_history']), 3)
            self.assertEqual(exported['stats']['error_stats']['deadline_errors'], 1)


if __name__ == '__main__':
    unittest.main()
