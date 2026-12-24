"""The profile runner skips DEX observation on owned fresh FAST runs, which forbid preloads and never carry."""
import json, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNNER = 'tools/smoke/eveos_profile_runner.mjs'


class ProfileRunnerObserver(unittest.TestCase):
    def run_runner(self, extra):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for rel in (RUNNER, 'tools/smoke/helpers/quiet_child_suite.js'):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, root / rel)
        (root / 'tools/dex').mkdir(parents=True)
        (root / 'tools/dex/check_reuse.py').write_text('')
        # Stand-in observer: records that it was used, then fails so the profile stops after one script.
        (root / 'tools/dex/dex.py').write_text("open('observed.txt','w').write('1')\nraise SystemExit(1)\n")
        (root / 'package.json').write_text(json.dumps({'scripts': {'test:guardrails': 'node -e "process.exit(1)"'}}))
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('DEX_', 'EVEOS_', 'NODE_'))}
        env.update(extra)
        subprocess.run(['node', str(root / RUNNER), '--profile', 'fast', '--scoped'], cwd=root, env=env,
                       capture_output=True, timeout=60)
        return (root / 'observed.txt').exists()

    def test_ordinary_runs_are_observed(self):
        self.assertTrue(self.run_runner({}))
        self.assertTrue(self.run_runner({'EVEOS_EVENT_BUS_OWNED_RUN': 'affected-20261224T000000000000Z:x'}))
        self.assertTrue(self.run_runner({'EVEOS_REQUIRE_FRESH_SMOKES': '1'}))

    def test_owned_fresh_fast_runs_plainly(self):
        self.assertFalse(self.run_runner({'EVEOS_EVENT_BUS_OWNED_RUN': 'affected-20261224T000000000000Z:x',
                                          'EVEOS_REQUIRE_FRESH_SMOKES': '1'}))
        self.assertFalse(self.run_runner({'DEX_OBSERVE': '0'}))


if __name__ == '__main__':
    unittest.main()
