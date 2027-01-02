"""Wave 51 HIGH behavioral contracts for tools/dex/advisory_reviews.py and tools/dex/qualification_capture.py."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / 'tools' / 'dex'
if str(DEX_DIR) not in sys.path:
    sys.path.insert(0, str(DEX_DIR))

import advisory_reviews  # noqa: E402
from cell_review import canonical, sha  # noqa: E402
import qualification_capture as qcap  # noqa: E402


def _make_git_repo(base: Path) -> tuple[Path, str, str, dict[str, str]]:
    repo = base / 'repo'
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE).decode().strip()
    git('init', '-q')
    (repo / 'pkg').mkdir()
    (repo / 'pkg' / 'owner.py').write_text(
        'import json\n'
        'def encode_a(v):\n'
        '    return json.dumps(v, sort_keys=True, separators=(",", ":")).encode("utf-8")\n'
        'def target_fn(x):\n'
        '    return {"val": x}\n',
        encoding='utf-8',
    )
    (repo / 'pkg' / 'consumer.py').write_text(
        'import json\n'
        'from owner import target_fn\n'
        'def encode_b(v):\n'
        '    return json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")\n'
        'def caller_direct(x):\n'
        '    return target_fn(x)\n'
        'def caller_absent(x):\n'
        '    return x + 1\n',
        encoding='utf-8',
    )
    git('add', 'pkg/owner.py', 'pkg/consumer.py')
    git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.hooks', 'commit', '-qm', 'init')
    commit = git('rev-parse', 'HEAD')
    tree = git('rev-parse', 'HEAD^{tree}')
    revs = {
        'pkg/owner.py': git('rev-parse', 'HEAD:pkg/owner.py'),
        'pkg/consumer.py': git('rev-parse', 'HEAD:pkg/consumer.py'),
    }
    return repo, commit, tree, revs


class AdvisoryReviewsRepresentationAndDelegationTests(unittest.TestCase):
    def test_compare_representation_and_compare_delegation_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            repo, commit, tree, revs = _make_git_repo(base)
            ev_root = base / 'evidence'
            ev_root.mkdir()
            cells = [{'path': p, 'revision': oid} for p, oid in revs.items()]

            # compare_representation: distinct encoders across ascii vs unicode domain.
            rep_doc = {
                'schema': 'eveos.dex.json-representation-premise.v1',
                'commit': commit, 'tree': tree, 'revisions': revs,
                'consumer': 'pkg/consumer.py',
                'relationship': 'same-bytes-required',
                'domain': 'unicode-scalar-json',
                'anchors': [
                    {'path': 'pkg/owner.py', 'function': 'encode_a'},
                    {'path': 'pkg/consumer.py', 'function': 'encode_b'},
                ],
            }
            rep_file = ev_root / 'rep.json'
            rep_raw = canonical(rep_doc)
            rep_file.write_bytes(rep_raw)
            proofs = [{'path': 'rep.json', 'sha256': sha(rep_raw)}]
            res_rep = advisory_reviews.compare_representation(repo, ev_root, proofs, 'rep.json', cells, commit, tree)
            self.assertEqual(res_rep['domain'], 'unicode-scalar-json')
            self.assertFalse(res_rep['wholeClauseClosed'])

            # Duplicate anchors rejected.
            dup_doc = {**rep_doc, 'anchors': [rep_doc['anchors'][0], rep_doc['anchors'][0]]}
            dup_raw = canonical(dup_doc)
            (ev_root / 'dup.json').write_bytes(dup_raw)
            with self.assertRaisesRegex(ValueError, 'two distinct anchors'):
                advisory_reviews.compare_representation(repo, ev_root, [{'path': 'dup.json', 'sha256': sha(dup_raw)}],
                                                        'dup.json', cells, commit, tree)

            # compare_delegation: direct delegation found vs absent delegation + decoder/projection flags.
            del_doc = {
                'schema': 'eveos.dex.delegation-premise.v1',
                'commit': commit, 'tree': tree, 'revisions': revs,
                'owner': 'pkg/owner.py', 'consumer': 'pkg/consumer.py',
                'symbol': 'target_fn', 'caller': 'caller_direct',
                'compareDecoderPolicy': True, 'observeRowProjection': True,
            }
            del_raw = canonical(del_doc)
            (ev_root / 'del.json').write_bytes(del_raw)
            res_del = advisory_reviews.compare_delegation(repo, ev_root, [{'path': 'del.json', 'sha256': sha(del_raw)}],
                                                          'del.json', cells, commit, tree)
            self.assertEqual(res_del['result'], 'WRITTEN_DELEGATION')
            self.assertTrue(res_del['lines'])
            self.assertIn('decoderComparison', res_del)
            self.assertIn('writtenResultProjection', res_del)

            abs_doc = {
                'schema': 'eveos.dex.delegation-premise.v1',
                'commit': commit, 'tree': tree, 'revisions': revs,
                'owner': 'pkg/owner.py', 'consumer': 'pkg/consumer.py',
                'symbol': 'target_fn', 'caller': 'caller_absent',
            }
            abs_raw = canonical(abs_doc)
            (ev_root / 'abs.json').write_bytes(abs_raw)
            res_abs = advisory_reviews.compare_delegation(repo, ev_root, [{'path': 'abs.json', 'sha256': sha(abs_raw)}],
                                                          'abs.json', cells, commit, tree)
            self.assertEqual(res_abs['result'], 'UNKNOWN')
            self.assertIn('directCallAbsence', res_abs)


class QualificationCaptureTests(unittest.TestCase):
    def test_run_python_point_sources_point_locations_run_browser_and_main_routes(self):
        # point_sources filtering & missing target error.
        srcs = {'a.js': b'const a = 1;\n', 'b.js': b'const b = 2;\n'}
        self.assertEqual(qcap.point_sources(srcs, None), srcs)
        self.assertEqual(qcap.point_sources(srcs, 'a.js'), {'a.js': b'const a = 1;\n'})
        with self.assertRaises(ValueError):
            qcap.point_sources(srcs, 'missing.js')

        # run_python executes target script under Trace and captures events.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mod_file = base / 'target.py'
            mod_src = b'def add(x, y):\n    return x + y\n'
            mod_file.write_bytes(mod_src)
            entry = base / 'runner.py'
            entry.write_text('import target\nassert target.add(2, 3) == 5\n', encoding='utf-8')
            with mock.patch.object(qcap, 'ROOT', base):
                env_d, events = qcap.run_python(entry, {'target.py': mod_src}, {'compilerAnnotations': False})
            self.assertIn('python', env_d)
            self.assertTrue(events.get('target.py'))

        # point_locations on a real tracked JS file using EveOS's configured flow parser.
        target_js = 'server/server_monitor_files/monitor_loader.js'
        raw_js = (ROOT / target_js).read_bytes()
        locs = qcap.point_locations(ROOT, {target_js: raw_js})
        self.assertIn(target_js, locs)
        self.assertGreater(len(locs[target_js]), 5)

        # run_browser: success path + nonzero exit SystemExit.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            policy = {'entry': 'smoke.js', 'collector': 'browser', 'marker': 'BROWSER_OK', 'sources': ['app.js']}
            app_raw = b'const x = 1;\n'
            def _fake_browser_run(cmd, cwd, env, stdout, encoding, errors):
                cap_dir = Path(env['EVEOS_DEX_CAPTURE_DIR'])
                cap_doc = canonical(qcap.capture_document('demo', policy, {'app.js': app_raw}, {'browser': 'mock'}, {'app.js': [['BLOCK', 0, 12]]}))
                (cap_dir / 'demo.json').write_bytes(cap_doc)
                pin = sha(cap_doc)
                return mock.Mock(returncode=0, stdout=f'BROWSER_OK\nDEX_QUALIFICATION_CAPTURE demo {pin}\n')
            buf = io.StringIO()
            with mock.patch.object(qcap.subprocess, 'run', side_effect=_fake_browser_run), \
                    mock.patch('qualification_evidence.capture_rows', return_value=({'browser': 'mock'}, {'app.js': {'sha256': sha(app_raw), 'events': [['BLOCK', 0, 12]]}})), \
                    redirect_stdout(buf):
                b_env, b_ev = qcap.run_browser(repo, 'demo', policy, {'app.js': app_raw})
            self.assertEqual(b_env['browser'], 'mock')
            self.assertEqual(b_ev['app.js'], [['BLOCK', 0, 12]])

            with mock.patch.object(qcap.subprocess, 'run', return_value=mock.Mock(returncode=2, stdout='fail')):
                with self.assertRaises(SystemExit) as ctx:
                    qcap.run_browser(repo, 'demo', policy, {'app.js': app_raw})
                self.assertEqual(ctx.exception.code, 2)

        # main() CLI dispatch: --observe, extra node flags passthrough, browser without --observe rejected, external capture dir.
        catalog = json.loads((ROOT / qcap.CATALOG).read_bytes())['fixtures']
        node_name, node_pol = next((k, v) for k, v in catalog.items() if v.get('collector') == 'node')
        browser_name, browser_pol = next((k, v) for k, v in catalog.items() if v.get('collector') == 'browser')
        with mock.patch.object(os, "environ", os.environ | {'EVEOS_DEX_CAPTURE_DIR': ''}), \
                mock.patch.object(sys, 'argv', ['qcap.py', node_name, node_pol['entry'], '--observe']), \
                mock.patch.object(qcap, 'observe_local') as m_obs:
            qcap.main()
            m_obs.assert_called_once()
        with mock.patch.object(os, "environ", os.environ | {'EVEOS_DEX_CAPTURE_DIR': ''}), \
                mock.patch.object(sys, 'argv', ['qcap.py', browser_name, browser_pol['entry']]):
            with self.assertRaisesRegex(ValueError, '--observe'):
                qcap.main()
        with mock.patch.object(os, "environ", os.environ | {'EVEOS_DEX_CAPTURE_DIR': ''}), \
                mock.patch.object(sys, 'argv', ['qcap.py', node_name, node_pol['entry'], '--custom-flag']), \
                mock.patch.object(qcap.subprocess, 'run', return_value=mock.Mock(returncode=0)) as m_sub:
            with self.assertRaises(SystemExit) as ctx:
                qcap.main()
            self.assertEqual(ctx.exception.code, 0)
            self.assertIn('--custom-flag', m_sub.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
