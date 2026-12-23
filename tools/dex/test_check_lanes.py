import json, subprocess, tempfile, unittest
from pathlib import Path

import check_lanes

RUNNER = """const PROFILES = Object.freeze({
  fast: ['smoke:profiled'],
});
if (process.argv.includes('--list-scripts')) console.log(JSON.stringify(PROFILES[process.argv[process.argv.indexOf('--profile') + 1]]));
"""


class CheckLanes(unittest.TestCase):
    def repo(self):
        root = Path(tempfile.mkdtemp())
        files = {
            'tools/smoke/eveos_profile_runner.mjs': RUNNER,
            'tools/qualification/eveos_qualification_manifest.v3.json': json.dumps({'gates': [{'script': 'test:gate'}]}),
            'tools/smoke/registry.js': "module.exports = ['tools/smoke/registered_smoke.js'];\n",
            'tools/smoke/registered_smoke.js': '', 'tools/smoke/gated.js': '', 'tools/smoke/profiled.js': '',
            'tools/smoke/orphan_pass.js': '', 'tools/smoke/orphan_fail.js': '', 'tools/smoke/orphan_unrun.js': '',
        }
        scripts = {
            'test': 'npm run --silent test:gate', 'test:gate': 'node tools/smoke/gated.js && npm run smoke:fast',
            'smoke:fast': 'node tools/smoke/eveos_profile_runner.mjs --profile fast',
            'smoke:profiled': 'node tools/smoke/profiled.js && node tools/smoke/registry.js',
            'smoke:registered': 'node tools/smoke/registered_smoke.js',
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
        self.assertEqual(states['smoke:registered'], 'LANED_INDIRECT')
        self.assertEqual(states['smoke:orphan-pass'], 'UNLANED_PASSING')
        self.assertEqual(states['smoke:orphan-fail'], 'UNLANED_FAILING')
        self.assertEqual(states['smoke:orphan-unrun'], 'UNLANED_UNRUN')
        self.assertNotIn('build', states)


if __name__ == '__main__':
    unittest.main()
