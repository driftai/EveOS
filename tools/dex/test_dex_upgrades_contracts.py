"""Behavioral contracts for DEX speed, smart catching, and zero-token automation upgrades."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import admission
import awareness
import brief
import cell_clauses
import check_reuse
import checkout_discovery
import cycle
import dex_blob_cache as cache
import relationships
import usefulness_fast


def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    return subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout


def _init_repo(tmp, files, *, gitignore=''):
    repo = Path(tmp)
    _git(repo, 'init', '-q')
    _git(repo, 'config', 'user.name', 'Fixture')
    _git(repo, 'config', 'user.email', 'fixture@example.invalid')
    if gitignore:
        (repo / '.gitignore').write_text(gitignore, encoding='utf-8')
    for rel, text in files.items():
        fp = repo / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(text, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-qm', 'init')
    return repo


class DexUpgradesContracts(unittest.TestCase):
    def test_cached_python_ast_matches_relationships_inspect_exactly(self):
        paths = {'pkg/mod.py', 'pkg/helper.py', 'tools/smoke/run_smoke.js', 'pkg/bad.py'}
        samples = [
            ('pkg/mod.py', 'source-candidate',
             'import importlib\nfrom . import helper\nfrom .missing import nope\n'
             'SMOKE = "tools/smoke/run_smoke.js"\n'
             'def main(): pass\ndef CustomWidgetBuilder(): pass\n'
             'def dyn(): return importlib.import_module("pkg.helper")\n'),
            ('pkg/bad.py', 'source-candidate',
             'SMOKE = "tools/smoke/run_smoke.js"\ndef broken(:\n'),
            ('pkg/helper.py', 'test-candidate',
             'TARGET = "tools/smoke/run_smoke.js"\nclass HelperHarness: pass\n'),
        ]
        for path, cat, text in samples:
            raw = awareness._extract_py_raw(text)
            got = awareness._inspect_py_from_raw(path, raw, paths, cat)
            want = relationships.inspect(path, text, paths, cat)
            self.assertEqual(got, want, f'Mismatch on {path}')

    def test_checkout_view_cache_parity_and_no_untracked_pollution(self):
        files = {
            'pkg/a.py': 'from pkg import b\nSMOKE = "tests/a.test.js"\ndef CustomEngine(): return b.run()\n',
            'pkg/b.py': 'def run(): return 1\n',
            'js/app.js': 'window.EveDemo = function() {};\nwindow.addEventListener("eve:ready", () => {});\n',
            'tests/a.test.js': 'window.EveDemo();\n',
        }
        with tempfile.TemporaryDirectory() as tmp_plain:
            repo = _init_repo(tmp_plain, files)
            checkout_discovery.CheckoutView(repo, 'HEAD')
            # Synthetic repo without .gitignore or data/runtime must remain spotless.
            self.assertEqual(_git(repo, 'status', '--porcelain').strip(), '')

        with tempfile.TemporaryDirectory() as tmp_ignored:
            repo = _init_repo(tmp_ignored, files, gitignore='data/runtime/\n')
            with patch.object(os, 'environ', {**os.environ, 'DEX_NO_BLOB_CACHE': '1'}):
                v_cold = checkout_discovery.CheckoutView(repo, 'HEAD')
            with patch.object(os, 'environ', {**os.environ, 'DEX_NO_BLOB_CACHE': '0'}):
                v_seed = checkout_discovery.CheckoutView(repo, 'HEAD')
                self.assertTrue((repo / cache.CACHE_PATH).is_file())
                with patch.object(checkout_discovery, 'build_graph', side_effect=AssertionError('should hit cgraph cache')):
                    v_warm = checkout_discovery.CheckoutView(repo, 'HEAD')
            for other in (v_seed, v_warm):
                self.assertEqual(v_cold.graph['nodes'], other.graph['nodes'])
                self.assertEqual(v_cold.graph['edges'], other.graph['edges'])
                self.assertEqual(v_cold.graph['groups'], other.graph['groups'])
                self.assertEqual(v_cold.test_assets, other.test_assets)

    def test_browser_context_ignores_install_only_playwright_vars(self):
        base_env = {k: v for k, v in os.environ.items() if not k.startswith(('PW_', 'PLAYWRIGHT_', 'CHROME_', 'EDGE_', 'EVEOS_BROWSER'))}
        with patch.object(os, 'environ', {**base_env, 'PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD': '1', 'PLAYWRIGHT_DOWNLOAD_HOST': 'https://example.invalid'}):
            ctx_skip = check_reuse.browser_context()
        with patch.object(os, 'environ', dict(base_env)):
            ctx_clean = check_reuse.browser_context()
        self.assertEqual(ctx_skip, ctx_clean)
        with patch.object(os, 'environ', {**base_env, 'PLAYWRIGHT_BROWSERS_PATH': 'C:/custom-pw'}):
            ctx_runtime = check_reuse.browser_context()
        self.assertNotEqual(ctx_clean, ctx_runtime)

    def test_fragmentation_collapses_same_dir_dotted_splits_but_catches_distinct_owners(self):
        split_paths = [
            'js/modules/core/storage.js',
            'js/modules/core/storage.delta.js',
            'js/modules/core/storage.runtime.shared.js',
            'js/modules/core/storage.sync.js',
        ]
        snap1 = SimpleNamespace(by_path=dict.fromkeys(split_paths), classes={p: (None, 'source-candidate') for p in split_paths})
        view1 = SimpleNamespace(paths={p: i for i, p in enumerate(split_paths)},
                                rows=[dict(path=p, category='source-candidate') for p in split_paths],
                                incoming={i: [] for i in range(len(split_paths))})
        self.assertEqual(cell_clauses.fragmentation_leads(snap1, view1), [])

        competing = [
            'js/modules/features/demo/alpha_sync.js',
            'js/modules/features/demo/beta_sync.js',
            'js/modules/features/demo/gamma_sync.js',
        ]
        snap2 = SimpleNamespace(by_path=dict.fromkeys(competing), classes={p: (None, 'source-candidate') for p in competing})
        view2 = SimpleNamespace(paths={p: i for i, p in enumerate(competing)},
                                rows=[dict(path=p, category='source-candidate') for p in competing],
                                incoming={i: [] for i in range(len(competing))})
        leads = cell_clauses.fragmentation_leads(snap2, view2)
        self.assertEqual(len(leads), 1)
        self.assertEqual(leads[0]['competingCount'], 3)

    def test_admission_notes_staged_new_duplicates_without_blocking(self):
        shared = '\n'.join(f'const step_{i} = computeWidgetStep({i}, "payload_{i}");' for i in range(22)) + '\n'
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp, {'js/init.js': 'const ok = 1;\n'})
            (repo / 'tests').mkdir()
            (repo / 'tests/dup_a.test.cjs').write_text('const a = 1;\n' + shared, encoding='utf-8')
            (repo / 'tests/dup_b.test.cjs').write_text('const b = 2;\n' + shared, encoding='utf-8')
            _git(repo, 'add', 'tests/dup_a.test.cjs', 'tests/dup_b.test.cjs')
            problems, notes = admission.review(repo, lane_check=False, cross_system_check=False)
            self.assertEqual(problems, [])
            self.assertTrue(any('new-duplicate:' in n and 'dup_a.test.cjs' in n and 'dup_b.test.cjs' in n for n in notes), notes)
            with patch.object(os, 'environ', {**os.environ, 'DEX_ADMIT_NO_DUP': '1'}):
                _, muted = admission.review(repo, lane_check=False, cross_system_check=False)
            self.assertFalse(any('new-duplicate:' in n for n in muted))

    def test_brief_inspect_file_and_health_alerts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'js/modules/features/demo/panel.js'
            target.parent.mkdir(parents=True)
            target.write_text(
                'window.DemoPanel = {};\n'
                'function openPanel(id) {\n'
                '  const el = document.getElementById("demo-root");\n'
                '  el.querySelector(".demo-item");\n'
                '  window.addEventListener("demo:open", () => {});\n'
                '  localStorage.getItem("demo_prefs");\n'
                '  fetch("/api/demo/state");\n'
                '}\n'
                'module.exports = { openPanel };\n',
                encoding='utf-8',
            )
            card = brief.inspect_file(root, 'js/modules/features/demo/panel.js')
            self.assertEqual(card['area'], 'js/demo')
            self.assertIn('window.DemoPanel', card['exports'])
            self.assertIn('demo-root', card['domIds'])
            self.assertIn('.demo-item', card['selectors'])
            self.assertIn('demo:open', card['events'])
            self.assertIn('demo_prefs', card['storageKeys'])
            self.assertIn('/api/demo/state', card['fetchPaths'])

            meta = root / 'data/runtime/dex-cells/cells.json'
            meta.parent.mkdir(parents=True)
            meta.write_text(json.dumps({'summary': {
                'overlapEvidence': {'currentStates': {'CANDIDATE': 2, 'HISTORY_UNKNOWN': 1}, 'pendingHistoricalReviews': []},
                'docEvidence': {'staleReferences': 3},
            }}), encoding='utf-8')
            alerts = brief.health_alerts(root)
            self.assertIn('newDuplicateCandidates=2', alerts)
            self.assertIn('staleOverlapReviews=1', alerts)
            self.assertIn('staleDocRefs=3', alerts)

    def test_cycle_discovers_helper_consumers_and_recheck_skips_already_killed(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp, {
                'tests/helpers/mini_harness.cjs': 'module.exports = { ok: 1 };\n',
                'tests/alpha_contracts.test.cjs': 'const h = require("./helpers/mini_harness.cjs");\n',
                'tests/unrelated_contracts.test.cjs': 'const x = 1;\n',
            })
            (repo / 'tests/helpers/mini_harness.cjs').write_text('module.exports = { ok: 2 };\n', encoding='utf-8')
            found = cycle.discover_changed_tests(repo)
            self.assertEqual(found, ['tests/alpha_contracts.test.cjs'])

            probes = repo / 'data/runtime/dex-useful'
            probes.mkdir(parents=True)
            old_p = probes / '01-old.jsonl'
            old_p.write_text('\n'.join([
                json.dumps({'path': 'js/a/one.js', 'area': 'js/a', 'ordinal': 1, 'verdict': 'SURVIVED'}),
                json.dumps({'path': 'js/a/two.js', 'area': 'js/a', 'ordinal': 2, 'verdict': 'SURVIVED'}),
            ]) + '\n', encoding='utf-8')
            new_p = probes / '02-new.jsonl'
            new_p.write_text(json.dumps({'path': 'js/a/one.js', 'area': 'js/a', 'ordinal': 1, 'verdict': 'KILLED'}) + '\n', encoding='utf-8')
            # Rechecking old_p with probe_dir must automatically drop (one.js, 1) already killed in new_p.
            paths = usefulness_fast.recheck_target_paths([old_p], probe_dir=probes)
            self.assertEqual(paths, {'js/a/two.js'})

    def test_prune_stale_worktrees_cleans_detached_dex_useful_orphan(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _init_repo(tmp, {'a.py': 'x = 1\n'})
            orphan = Path(tempfile.mkdtemp(prefix='dex-useful-wt-'))
            usefulness_fast.fast_worktree_add(repo, orphan)
            self.assertTrue(orphan.is_dir())
            removed = usefulness_fast.prune_stale_worktrees(repo)
            self.assertEqual(len(removed), 1)
            self.assertFalse(orphan.exists())


if __name__ == '__main__':
    unittest.main()
