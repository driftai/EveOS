import json, subprocess, tempfile, unittest
from pathlib import Path

import check_lanes

RUNNER = """const PROFILES = Object.freeze({
  fast: ['smoke:profiled'],
  'ai-control': ['smoke:ai-only'],
});
if (process.argv.includes('--list-scripts')) console.log(JSON.stringify(PROFILES[process.argv[process.argv.indexOf('--profile') + 1]]));
"""


class CheckLanes(unittest.TestCase):
    def repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        files = {
            'tools/smoke/eveos_profile_runner.mjs': RUNNER,
            'tools/qualification/eveos_qualification_manifest.v3.json': json.dumps({'gates': [{'script': 'test:gate'}]}),
            'tools/smoke/registry.js': "module.exports = ['tools/smoke/registered_smoke.js'];\n",
            'tools/smoke/registered_smoke.js': '', 'tools/smoke/gated.js': '', 'tools/smoke/profiled.js': '',
            'tools/smoke/ai_only.js': '',
            'tools/smoke/orphan_pass.js': '', 'tools/smoke/orphan_fail.js': '', 'tools/smoke/orphan_unrun.js': '',
        }
        scripts = {
            'test': 'npm run --silent test:gate', 'test:gate': 'node tools/smoke/gated.js && npm run smoke:fast',
            'smoke:fast': 'node tools/smoke/eveos_profile_runner.mjs --profile fast',
            'smoke:profiled': 'node tools/smoke/profiled.js && node tools/smoke/registry.js',
            'smoke:registered': 'node tools/smoke/registered_smoke.js',
            'smoke:gated-alias': 'node tools/smoke/gated.js', 'smoke:ai-only': 'node tools/smoke/ai_only.js',
            'smoke:gated-native': 'node tools/smoke/gated.js --native',
            'smoke:wrapped': 'npm run smoke:profiled && npm run test:gate',
            'smoke:partial': 'npm run smoke:profiled && npm run smoke:orphan-pass',
            'smoke:orphan-pass': 'node tools/smoke/orphan_pass.js', 'smoke:orphan-fail': 'node tools/smoke/orphan_fail.js',
            'smoke:orphan-unrun': 'node tools/smoke/orphan_unrun.js', 'build': 'node build.js',
        }
        files['package.json'] = json.dumps({'scripts': scripts})
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        (root / 'status.tsv').write_text('smoke:orphan-pass\t0\t1\nsmoke:orphan-fail\t1\t2\n')
        subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
        subprocess.run(['git', 'add', '.'], cwd=root, check=True)
        return root

    def test_lanes_follow_gates_profiles_and_runner_registries(self):
        root = self.repo()
        data = check_lanes.classify(str(root), str(root / 'status.tsv'))
        states = {row['script']: row['state'] for row in data['rows']}
        self.assertEqual(states['test:gate'], 'LANED')
        self.assertEqual(states['smoke:fast'], 'LANED')
        self.assertEqual(states['smoke:profiled'], 'LANED')
        self.assertEqual(states['smoke:registered'], 'RUNNER_REFERENCE_UNVERIFIED')
        self.assertEqual(states['smoke:gated-alias'], 'LANED_INDIRECT')
        self.assertEqual(states['smoke:gated-native'], 'FILE_REACHED_COMMAND_UNVERIFIED')
        self.assertEqual(states['smoke:ai-only'], 'LANED')
        self.assertEqual(states['smoke:orphan-pass'], 'UNLANED_PASSING')
        self.assertEqual(states['smoke:orphan-fail'], 'UNLANED_FAILING')
        self.assertEqual(states['smoke:orphan-unrun'], 'UNLANED_UNRUN')
        self.assertNotIn('build', states)
        rows = {row['script']: row for row in data['rows']}
        self.assertEqual(states['smoke:wrapped'], 'LEAF_COMMANDS_REACHED_SEQUENCE_UNVERIFIED')
        self.assertEqual(rows['smoke:wrapped']['leafCoverage']['unmatchedCount'], 0)
        partial = rows['smoke:partial']['leafCoverage']
        self.assertEqual((partial['totalWrittenCommands'], partial['matchedWrittenCommands']), (3, 2))
        self.assertEqual(partial['unmatchedScripts'], ['smoke:orphan-pass'])


    def test_explicit_laned_filter_lists_rows_but_default_remains_concise(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace

        root = self.repo()
        def output(state=None, json_mode=False):
            with redirect_stdout(StringIO()) as stream:
                check_lanes.cli(SimpleNamespace(repo=root, results=None, state=state, json=json_mode))
            return stream.getvalue()

        default = output().splitlines()
        self.assertFalse(any(line.startswith('LANED ') for line in default[1:]))
        filtered = output('LANED').splitlines()
        data = json.loads(output('LANED', True))
        self.assertEqual(filtered[0], default[0])
        self.assertTrue(data['rows'])
        self.assertEqual(len(filtered) - 1, len(data['rows']))
        self.assertEqual(len(data['rows']), data['counts']['LANED'])
        self.assertEqual({line.split()[1] for line in filtered[1:]},
                         {row['script'] for row in data['rows']})
        self.assertTrue(all(line.startswith('LANED ') for line in filtered[1:]))
        self.assertGreater(data['checks'], len(data['rows']))
        other = output('UNLANED_UNRUN').splitlines()
        self.assertTrue(any(line.startswith('UNLANED_UNRUN ') for line in other[1:]))
    def test_failed_native_profile_is_not_an_empty_lane(self):
        root = self.repo()
        runner = root / 'tools/smoke/eveos_profile_runner.mjs'
        runner.write_text(RUNNER + '\nprocess.exitCode = 7;\n')
        with self.assertRaisesRegex(ValueError, 'fast.*exit 7'):
            check_lanes.profiles(root)


    def test_failed_native_verify_plan_is_not_an_empty_lane(self):
        root = self.repo()
        (root / 'tools/qualification/eveos_timed_qualification.py').write_text('raise SystemExit(3)\n')
        with self.assertRaisesRegex(ValueError, 'verify gate plan.*exit 3'):
            check_lanes.verify_scripts(root)


if __name__ == '__main__':
    unittest.main()
