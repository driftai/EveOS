"""Unit tests for the DEX Capability Continuity clause."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import capability_continuity
from freshness import Snapshot


def _git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _build_fixture(root, *, files, local_hooks='tools/hooks', author_name='EveOS Internal',
                   author_email='eveos-internal@example.invalid', parser=None):
    _git(root, 'init', '-q')
    _git(root, 'config', 'core.autocrlf', 'false')
    if local_hooks:
        _git(root, 'config', '--local', 'core.hooksPath', local_hooks)
    _git(root, 'config', '--local', 'user.name', author_name)
    _git(root, 'config', '--local', 'user.email', author_email)
    if parser:
        _git(root, 'config', '--local', 'eveos.dexFlowParser', str(parser))
    for rel, content in files.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding='utf-8')
    _git(root, 'add', '.')
    _git(root, '-c', 'core.hooksPath=.no-hooks', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')


def _healthy_files():
    return {
        'package.json': json.dumps({
            'scripts': {
                'hooks:install': 'node tools/setup/eveos_author_identity.mjs --apply',
                'fixture:run': 'python -B tools/fixtures/run.py run',
                'audit:smoke-registry': 'node tools/audit/smoke-registry-audit.js',
                'smoke:guard': 'node ok.js',
            }
        }),
        'tools/hooks/pre-commit': 'first_party_file_size_smoke.js\nfirst_party_file_growth_guard.js\neveos_repo_hygiene_guard.mjs\ntools/dex/dex.py admit\nEveOS Internal\n',
        'tools/hooks/pre-push': 'eveos_publication_scope.py\ngenesis --verify\nEveOS Internal\n',
        'tools/hooks/post-merge': 'tools/extensions/assemble.cjs\n',
        'tools/setup/eveos_author_identity.mjs': 'export const ok = true;\n',
        'tools/setup/eveos_bootstrap.mjs': 'eveos_author_identity.mjs --apply\n',
        'tools/setup/eveos_doctor.mjs': 'import { inspectAuthoring } from "./eveos_author_identity.mjs";\n',
        'tools/audit/smoke-registry-audit.js': 'const exts = [".js", ".mjs", ".cjs", ".py"];\n',
        'tools/fixtures/catalog.json': json.dumps({'fixtures': [{'id': 'storage.browser.sync'}]}),
        'tools/fixtures/run.py': 'print("ok")\n',
        'tools/qualification/eveos_engineering_safeguards.v1.json': json.dumps({
            'invariants': [{'id': 'inv-1', 'authoritativeTests': ['smoke:guard']}]
        }),
        'config/agents/capabilities/registry.json': json.dumps({
            'packs': [{'id': 'core', 'path': 'config/agents/capabilities/core.md'}]
        }),
        'config/agents/capabilities/core.md': '# Core\n',
        'EveOS.html': '<script src="js/modules/features/alpha/main.js"></script>\n',
        'js/modules/features/alpha/main.js': 'export const a = 1;\n',
    }


class CapabilityContinuityTests(unittest.TestCase):
    def test_healthy_checkout_reports_zero_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parser = root / 'acorn-stub.js'
            parser.write_text('// stub\n', encoding='utf-8')
            _build_fixture(root, files=_healthy_files(), parser=parser)
            snap = Snapshot(str(root), 'HEAD')
            summary = capability_continuity.summarize(root, snap, {'js/alpha': {'cells': 12, 'ran': 40.0}})
            self.assertEqual(summary['drifted'], 0, summary['issues'])
            self.assertEqual(summary['score'], 100.0)
            self.assertEqual(summary['unobservedCount'], 0)

    def test_detects_authoring_drift_unwired_audit_blind_smoke_and_broken_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = _healthy_files()
            files['tools/audit/orphan_guard.js'] = 'console.log("unwired");\n'
            files['tools/audit/smoke-registry-audit.js'] = 'const exts = [".js", ".py"];\n'
            files['config/agents/capabilities/registry.json'] = json.dumps({
                'packs': [{'id': 'core', 'path': 'config/agents/capabilities/missing.md', 'requires': ['ghost']}]
            })
            files['js/modules/features/unwired-mod/index.js'] = 'export const x = 1;\n'
            _build_fixture(root, files=files, local_hooks='', author_name='Drift', author_email='drift@example.com')
            snap = Snapshot(str(root), 'HEAD')
            summary = capability_continuity.summarize(root, snap, {'tools/WatchFusion': {'cells': 20, 'ran': 0.0}})
            ids = {item['id'] for item in summary['issues']}
            self.assertIn('clone:git-hooks-path', ids)
            self.assertIn('clone:authoring-eveos-internal', ids)
            self.assertIn('clone:dex-flow-parser', ids)
            self.assertIn('audit:smoke-registry-extensions', ids)
            self.assertIn('audit:unwired:orphan_guard', ids)
            self.assertIn('agents:capability-packs', ids)
            self.assertIn('features:manifest-wiring', ids)
            self.assertEqual(summary['unobservedCount'], 1)
            leads = capability_continuity.capability_loss_leads(root, snap)
            self.assertTrue(all(row['kind'] == 'capability-loss' for row in leads))
            self.assertEqual(len(leads), len(summary['issues']))

    def test_detects_dex_tooling_and_leaf_expansion_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = _healthy_files()
            files.update({
                'tools/dex/cli_extensions.py': "MODULES = ('brief',)\nFAST_MAP = {'brief': 'brief'}\n",
                'tools/qualification/eveos_publication_scope.py': '# missing expand_test_leaf\n',
                'tools/dex/usefulness_fast.py': 'def prune_footprints(root): pass\n',
                'tools/dex/observe_batch.py': 'def parse_commands(): pass\n',
            })
            _build_fixture(root, files=files)
            snap = Snapshot(str(root), 'HEAD')
            summary = capability_continuity.summarize(root, snap)
            ids = {item['id'] for item in summary['issues']}
            self.assertIn('dex:cli-extensions-wiring', ids)
            self.assertIn('qualification:per-file-leaf-expansion', ids)
            self.assertIn('dex:footprint-hygiene-and-batch', ids)

    def test_minimal_non_eveos_fixture_produces_no_false_positives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_fixture(root, files={'a.js': 'export const a = 1;\n'}, local_hooks='',
                           author_name='Fixture', author_email='fixture@example.invalid')
            snap = Snapshot(str(root), 'HEAD')
            summary = capability_continuity.summarize(root, snap)
            self.assertEqual(summary['drifted'], 0)
            self.assertEqual(summary['total'], 0)


if __name__ == '__main__':
    unittest.main()
