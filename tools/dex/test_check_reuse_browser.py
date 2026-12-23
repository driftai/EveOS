"""Browser configuration and attachment are part of suite/case reuse eligibility."""
import hashlib
import os
import sys
import unittest

import check_reuse
import test_check_reuse as fixture


class BrowserReuseContext(unittest.TestCase):
    repo = fixture.CheckReuse.repo
    script = fixture.CheckReuse.script
    run_check = fixture.CheckReuse.run_check

    def setUp(self):
        fixture.CheckReuse.setUp(self)
        for name in list(os.environ):
            if name.startswith(('PW_', 'PLAYWRIGHT_')):
                os.environ.pop(name)

    def test_browser_override_failure_and_restoration_at_suite_and_case_levels(self):
        root = self.repo()
        self.script(root, 'import os, unittest\nclass A(unittest.TestCase):\n'
                          '    def test_owned(self):\n'
                          '        self.assertTrue(not os.environ.get("PW_CDP_ENDPOINT") or '
                          'os.environ.get("PW_TEST_ALLOW_ATTACHMENT") == "1")\n'
                          'unittest.main()\n')
        argv = [sys.executable, 'check.py']
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        self.assertEqual(len(check_reuse.case_carry(root, argv)), 1)

        # A direct owned-browser check rejects the override. The fixture never connects.
        endpoint = 'http://test-user:fake-secret@127.0.0.1:9'
        os.environ['PW_CDP_ENDPOINT'] = endpoint
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        code, out = self.run_check(root)
        self.assertNotEqual(code, 0)
        self.assertNotIn('DEX_REUSED', out)
        self.assertNotIn(endpoint, out)
        row = check_reuse.entry(root, argv)
        self.assertEqual(row['context']['browser']['settings']['PW_CDP_ENDPOINT'],
                         hashlib.sha256(endpoint.encode()).hexdigest())
        self.assertNotIn(endpoint, (root/check_reuse.STORE).read_text())

        # Even a successful synthetic attachment-dependent test must rerun every time.
        os.environ['PW_TEST_ALLOW_ATTACHMENT'] = '1'
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertIn('DEX_CASES carried 0 | ran 1', out)
        self.assertNotIn('DEX_REUSED', out)
        self.assertNotIn(endpoint, out)
        self.assertNotIn(endpoint, (root/check_reuse.STORE).read_text())

        del os.environ['PW_TEST_ALLOW_ATTACHMENT']
        del os.environ['PW_CDP_ENDPOINT']
        self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_local_settings_empty_unset_and_legacy_receipt(self):
        root = self.repo()
        argv = [sys.executable, 'check.py']
        base = check_reuse.browser_context()
        self.assertEqual(base, dict(settings={}, attachment=False))
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

        os.environ['PLAYWRIGHT_BROWSER_NAME'] = ''
        self.assertNotEqual(check_reuse.browser_context(), base)
        self.assertFalse(check_reuse.decide(root, argv)[0])
        os.environ['PLAYWRIGHT_BROWSER_NAME'] = 'firefox'
        self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        del os.environ['PLAYWRIGHT_BROWSER_NAME']
        self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

        row = check_reuse.entry(root, argv)
        del row['context']['browser']
        check_reuse.update_checks(root, {' '.join(argv): row})
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_named_live_check_and_its_cases_share_nonreuse_policy(self):
        root = self.repo()
        argv = ['node', 'live_check.js']
        check_reuse.record(root, argv, 0, {'fixture.txt': 1}, source_stable=True)
        check_reuse.record_cases(root, argv, {'case': dict(files=['fixture.txt'], reads=[], outcome='pass')},
                                 source_stable=True)
        self.assertEqual(check_reuse.decide(root, argv), (False, 1.0, ['live service: by name']))
        self.assertEqual(check_reuse.case_carry(root, argv), [])

    def test_existing_attachment_aliases_and_case_legacy_refresh(self):
        root = self.repo()
        argv = ['node', 'check.js']
        rows = {'case': dict(files=['fixture.txt'], reads=[], outcome='pass')}
        check_reuse.record_cases(root, argv, rows, source_stable=True)
        self.assertEqual(check_reuse.case_carry(root, argv), ['case'])
        for name in ('PW_CDP_ENDPOINT', 'PLAYWRIGHT_CDP_ENDPOINT',
                     'PW_BROWSER_WS_ENDPOINT', 'PLAYWRIGHT_BROWSER_WS_ENDPOINT'):
            os.environ[name] = 'example'
            self.assertTrue(check_reuse.browser_context()['attachment'])
            self.assertEqual(check_reuse.case_carry(root, argv), [])
            del os.environ[name]
        self.assertEqual(check_reuse.case_carry(root, argv), ['case'])
        key = ' '.join(argv) + ' :: case'
        row = check_reuse.load(root)['checks'][key]
        del row['context']['browser']
        check_reuse.update_checks(root, {key: row})
        self.assertEqual(check_reuse.case_carry(root, argv), [])


if __name__ == '__main__':
    unittest.main()
