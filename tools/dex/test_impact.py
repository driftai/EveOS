import argparse
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import cli_extensions
import impact
from snapshot import git


class ImpactTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.repo = Path(work.name)
        git(self.repo, 'init', '-q')
        git(self.repo, 'config', 'user.name', 'Fixture')
        git(self.repo, 'config', 'user.email', 'fixture@example.invalid')
        (self.repo / 'js').mkdir()
        (self.repo / 'js/app.js').write_text("import { helper } from './helper.js';\nhelper();\n", encoding='utf-8')
        (self.repo / 'js/helper.js').write_text("export function helper(){ return 1; }\n", encoding='utf-8')
        self.base = self.commit()

    def commit(self):
        git(self.repo, 'add', '-A')
        git(self.repo, 'commit', '-qm', 'fixture')
        return git(self.repo, 'rev-parse', 'HEAD').decode('ascii').strip()

    def test_paths_and_gates_through_registered_cli(self):
        parser = argparse.ArgumentParser()
        extensions = cli_extensions.register(parser.add_subparsers(dest='command', required=True))
        args = parser.parse_args(['impact', '--repo', str(self.repo), '--paths', 'js/helper.js', 'new.js', '--json'])
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            extensions[args.command].cli(args)
        result = json.loads(stdout.getvalue())
        helper, = result['changedCells']
        app, = [row for row in result['affectedCells'] if row['relationshipKinds']]
        self.assertEqual((helper['path'], app['path']), ('js/helper.js', 'js/app.js'))
        edge = next(row for row in result['directRelationships'] if row['kind'] in app['relationshipKinds'])
        self.assertEqual((edge['changedId'], edge['consumerId']), (helper['id'], app['id']))
        self.assertIn(edge['kind'], app['relationshipKinds'])
        self.assertEqual(result['unresolvedPaths'], ['new.js'])
        self.assertEqual(result['qualification'], 'NOT_QUALIFIED')
        self.assertEqual(result['gates'][0]['label'], 'fast')
        self.assertEqual(result['directGates'], impact.select_gates(['js/helper.js', 'new.js'], result['base']))

    def test_rename_preserves_id_and_old_consumer(self):
        before = impact.report(self.repo, paths=['js/helper.js'])
        git(self.repo, 'mv', 'js/helper.js', 'js/renamed.js')
        head = self.commit()
        result = impact.report(self.repo, revision_range=f'{self.base}..{head}')
        row, = result['changedCells']
        self.assertEqual((row['id'], row['priorPath'], row['currentPath']),
                         (before['changedCells'][0]['id'], 'js/helper.js', 'js/renamed.js'))
        self.assertEqual(result['changedPaths'], ['js/helper.js', 'js/renamed.js'])
        self.assertEqual(result['affectedCells'][0]['path'], 'js/app.js')
        self.assertEqual(result['directRelationships'][0]['endpoints'], ['before'])

    def test_path_preview_at_historical_ref_does_not_use_current_source(self):
        git(self.repo, 'mv', 'js/helper.js', 'js/current.js')
        (self.repo / 'js/app.js').write_text("import { helper } from './current.js'; helper();", encoding='utf-8')
        current = self.commit()
        (self.repo / 'js/app.js').write_text('void 0;', encoding='utf-8')
        parser = argparse.ArgumentParser()
        impact.arguments(parser.add_subparsers(dest='command'))
        args = parser.parse_args(['impact', '--repo', str(self.repo), '--ref', self.base,
                                  '--paths', 'js/helper.js', '--json'])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            impact.cli(args)
        past = json.loads(out.getvalue())
        self.assertEqual((past['base'], past['head']), (self.base, self.base))
        self.assertEqual((past['baseTree'], past['headTree']), (git(
            self.repo, 'rev-parse', f'{self.base}^{{tree}}').decode().strip(),) * 2)
        self.assertEqual([row['path'] for row in past['affectedCells']], ['js/app.js'])
        self.assertEqual(past['gateRules'], 'CURRENT_TOOLING')
        now = impact.report(self.repo, paths=['js/helper.js'])
        self.assertEqual(now['head'], current)
        self.assertEqual(now['unresolvedPaths'], ['js/helper.js'])
        with self.assertRaisesRegex(ValueError, 'range already selects'):
            impact.report(self.repo, ref=self.base, revision_range=f'{self.base}..{current}')

    def test_delete_keeps_old_id_and_relationship(self):
        before = impact.report(self.repo, paths=['js/helper.js'])
        git(self.repo, 'rm', 'js/helper.js')
        head = self.commit()
        result = impact.report(self.repo, revision_range=f'{self.base}..{head}')
        row, = result['changedCells']
        self.assertEqual(row['id'], before['changedCells'][0]['id'])
        self.assertIsNone(row['currentPath'])
        self.assertEqual(result['affectedCells'][0]['path'], 'js/app.js')
        self.assertEqual(result['directRelationships'][0]['endpoints'], ['before'])

    def test_range_keeps_old_test_links_separate_when_a_source_disappears(self):
        fixture = 'tools/smoke/helper_smoke.js'
        test = self.repo / fixture
        test.parent.mkdir(parents=True)
        test.write_text("require('../../js/helper.js');\n", encoding='utf-8')
        (self.repo / 'package.json').write_text(json.dumps({'scripts': {
            'smoke:helper': f'node {fixture}'
        }}), encoding='utf-8')
        before = self.commit()
        git(self.repo, 'rm', 'js/helper.js', fixture, 'package.json')
        after = self.commit()
        result = impact.report(self.repo, revision_range=f'{before}..{after}')
        self.assertEqual(result['testDiscovery']['state'], 'UNKNOWN')
        prior = result['priorTestDiscovery']
        self.assertEqual(prior['revision'], before)
        self.assertEqual(prior['currentCoverage'], 'NOT_VERIFIED')
        row, = prior['tests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredScripts'], ['smoke:helper'])
        self.assertEqual(row['evidence'][0]['subjects'], ['js/helper.js'])
        self.assertNotIn('priorTestDiscovery', impact.report(self.repo, paths=['js/helper.js'], ref=before))

    def test_literal_test_registration_is_not_transitive_code_impact(self):
        smoke = 'tools/smoke/helper_smoke.js'
        selector = 'tools/qualification/selector.py'
        consumer = 'tools/qualification/consumer.py'
        files = {smoke: "require('../../js/helper.js');\n",
                 selector: f'SMOKE = {smoke!r}\n',
                 consumer: 'from selector import SMOKE\n',
                 'package.json': json.dumps({'scripts': {'smoke:helper': f'node {smoke}'}})}
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=['js/helper.js'])
        self.assertIn(smoke, result['gateInputPaths'])
        self.assertNotIn(selector, result['gateInputPaths'])
        self.assertNotIn(consumer, result['gateInputPaths'])
        self.assertTrue(any(row['path'] == selector and row['testPath'] == smoke
                            for row in result['testRunnerReferences']))
        row = next(t for t in result['testDiscovery']['tests'] if t['path'] == smoke)
        self.assertEqual(row['registeredScripts'], ['smoke:helper'])
        changed_selector = impact.report(self.repo, paths=[selector])
        self.assertIn(consumer, changed_selector['gateInputPaths'])
        before = changed_selector['head']
        (self.repo / selector).write_text("SMOKE = 'missing.js'\n", encoding='utf-8')
        after = self.commit()
        revised = impact.report(self.repo, revision_range=f'{before}..{after}')
        self.assertIn(smoke, {row['path'] for row in revised['affectedCells']})

    def test_audioflix_source_value_and_manifest_ignore_notes(self):
        from manifest_observations import ASSET_ASSEMBLY, CHUNK_ASSEMBLY, CHUNK_START

        feature = 'js/modules/features/audioflix/'
        processor = feature + 'audioflix.capture.processor.src.js'
        loader = feature + 'audioflix.provider.capture.js'
        part = 'js/config/manifest/scripts.parts/03-feature-modules.js'
        notes = 'tools/dex/lineage_decisions.json'
        files = {
            processor: 'window.EveAudioflixCaptureProcessorSrc = String.raw' + chr(96) + 'source' + chr(96) + ';\n',
            loader: 'const source = window.EveAudioflixCaptureProcessorSrc;\n',
            part: CHUNK_START + '[\n"' + loader + '?v=0123456789ab",\n]);\n',
            'js/config/manifest/scripts.js': '\n'.join(CHUNK_ASSEMBLY) + '\n',
            'js/config/manifest.js': '\n'.join(ASSET_ASSEMBLY) + '\n',
            notes: json.dumps({'schema': 'eveos.dex.lineage-decisions.v1', 'note': processor}),
            'tools/dex/noise.py': 'NOTES = "' + notes + '"\nPAGE = "./../../EveOS.html"\n',
            'docs/processor.md': '[Processor](../' + processor + ')\n',
            feature + 'not-loaded.js': 'const source = window.EveAudioflixCaptureProcessorSrc;\n',
        }
        files['EveOS.html'] = '\n'.join(f'<script src="{path}?v=0123456789ab"></script>'
                                         for path in (processor, part, 'js/config/manifest/scripts.js',
                                                      'js/config/manifest.js'))
        for name, body in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=[processor])
        by_path = {row['path']: row for row in result['affectedCells']}
        self.assertIn('browser-source-value-candidate', by_path[loader]['relationshipKinds'])
        self.assertIn('script-manifest-candidate', by_path[part]['relationshipKinds'])
        self.assertIn('html-script-candidate', by_path['EveOS.html']['relationshipKinds'])
        self.assertFalse({p for p in by_path if p.startswith(('tools/dex/', 'docs/'))})
        self.assertNotIn(feature + 'not-loaded.js', by_path)
        self.assertEqual(result['gateInputPaths'], [processor, loader])
        self.assertIn('audioflix-playback', [g['label'] for g in result['gates']])

    def test_browser_namespace_requires_a_unique_owner_and_shared_page(self):
        owner = 'js/favicon-utils.js'
        reader = 'js/favicon-cache.js'
        early = 'js/before.js'
        unused = 'js/not-loaded.js'
        source = 'const { getFallbackSrc } = window.EveFaviconUtils;\n'
        page = self.repo / 'EveOS.html'
        for path in (reader, early, unused):
            (self.repo / path).write_text(source, encoding='utf-8')
        (self.repo / owner).write_text(
            '(function () {\n    window.EveFaviconUtils = {\n        getFallbackSrc\n    };\n})();\n',
            encoding='utf-8')
        def register(paths):
            page.write_text('\n'.join(f'<script src="{path}?v=0123456789ab"></script>' for path in paths),
                            encoding='utf-8')
            self.commit()

        register((early, owner, reader))
        result = impact.report(self.repo, paths=[owner])
        affected = {row['path']: row for row in result['affectedCells']}
        self.assertIn('browser-namespace-value-candidate', affected[reader]['relationshipKinds'])
        self.assertNotIn(early, affected)
        self.assertNotIn(unused, affected)

        # A candidate global edge must not fan out through unrelated text mentions.
        (self.repo / 'js/unrelated.js').write_text("const note = './favicon-cache.js';\n", encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=[owner])
        self.assertNotIn('js/unrelated.js', result['gateInputPaths'])

        second = 'js/second-owner.js'
        (self.repo / second).write_text('window.EveFaviconUtils = {\n    otherFallback\n};\n', encoding='utf-8')
        register((owner, second, reader))
        result = impact.report(self.repo, paths=[owner])
        self.assertNotIn(reader, {row['path'] for row in result['affectedCells']})

    def test_standalone_audioflix_page_relative_script_load(self):
        from impact_relationships import PageScriptSources

        feature = 'js/modules/features/audioflix/'
        processor = feature + 'audioflix.capture.processor.src.js'
        page = 'tools/audioflix/spotify-engine.html'
        doc = ('<script src="../../' + processor + '?v=0123456789ab"></script>'
               '<template><script src="../../js/helper.js"></script></template>')
        for name, source in ((page, doc), (processor, 'window.audioCaptureFixture = true;')):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=[processor, 'js/helper.js'])
        pages = {row['path']:row for row in result['affectedCells']}
        self.assertIn('html-script-candidate', pages[page]['relationshipKinds'])
        changed = {row['path']:row['id'] for row in result['changedCells']}
        self.assertNotIn(changed['js/helper.js'],
                         {edge['changedId'] for edge in result['directRelationships']
                          if edge['kind'] == 'html-script-candidate'})
        self.assertFalse(any(valid for _, valid in PageScriptSources(page, '<base href="/other/">' + doc).sources))
        self.assertFalse(any(valid for _, valid in PageScriptSources(
            page, '<script src="../../../outside.js"></script>').sources))

    def test_selected_test_is_still_linked_to_its_selected_source(self):
        fixture = 'tools/smoke/helper_smoke.js'
        unrelated = 'tools/smoke/nearby_smoke.js'
        (self.repo / fixture).parent.mkdir(parents=True)
        (self.repo / fixture).write_text("require('../../js/helper.js');\n", encoding='utf-8')
        (self.repo / unrelated).write_text("require('../../js/app.js');\n", encoding='utf-8')
        (self.repo / 'package.json').write_text(json.dumps({'scripts': {
            'smoke:helper': f'node {fixture}'
        }}), encoding='utf-8')
        self.commit()
        subject = 'js/helper.js'
        for paths in ([subject], [subject, fixture, unrelated]):
            with self.subTest(paths=paths):
                result = impact.report(self.repo, paths=paths)['testDiscovery']
                self.assertEqual(result['currentCoverage'], 'NOT_VERIFIED')
                row, = result['tests']
                self.assertEqual(row['path'], fixture)
                self.assertEqual(row['registeredScripts'], ['smoke:helper'])
                self.assertEqual(row['evidence'][0]['subjects'], [subject])

    def test_registered_smoke_lists_static_node_path_assets_without_guessing(self):
        smoke = 'tools/smoke/sound_smoke.js'
        entry = self.repo / smoke
        entry.parent.mkdir(parents=True)
        entry.write_text("""const path = require('path');
const ROOT = path.resolve(__dirname, '..', '..');
const ASSETS = path.join(ROOT, 'js');
const missing = opaque();
const files = [
    path.join(ASSETS, 'helper.js'),
    path.join(missing, 'app.js'),
    path.join(ASSETS, 'app.js' + extension),
];
""", encoding='utf-8')
        (self.repo / 'package.json').write_text(json.dumps({'scripts': {
            'smoke:sound': f'node {smoke}'
        }}), encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=['js/helper.js', 'js/app.js'])
        row, = [r for r in result['testDiscovery']['tests'] if r['path'] == smoke]
        self.assertEqual(row['registeredScripts'], ['smoke:sound'])
        self.assertEqual(row['evidence'], [{'basis': 'STATIC_CANDIDATE', 'subjects': ['js/helper.js'],
                                             'relationship': 'test-node-path-candidate'}])
        self.assertNotIn(smoke, result['gateInputPaths'])

    def test_focused_browser_smoke_follows_one_exact_factory_consumer(self):
        owner, facade = 'js/owner.js', 'js/facade.js'
        fixture, runner = 'tools/smoke/contract_smoke.phase.js', 'tools/smoke/contract_smoke.js'
        files = {
            'EveOS.html': '<script src="js/owner.js"></script>\n<script src="js/facade.js"></script>\n',
            owner: 'window.EveFeature.createWorker = function () {};\n',
            facade: ('window.EveFeature.Modals.createFacade = function () {\n'
                     '    const run = window.EveFeature.createWorker();\n'
                     '    return run;\n};\n'),
            fixture: 'const fn = window.EveFeature.Modals.createFacade();\n',
            runner: "require('./contract_smoke.phase');\n",
            'tools/smoke/nearby_smoke.js': ('// window.EveFeature.Modals.createFacade();\n'
                                           'window.EveFeature.Other.createFacade();\n'),
            'package.json': json.dumps({'scripts': {'smoke:contract': f'node {runner}'}}),
        }
        for name, body in files.items():
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=[owner])
        row, = result['testDiscovery']['tests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredTestReferences'], [
            {'path': runner, 'registeredScripts': ['smoke:contract']}
        ])
        self.assertEqual(row['evidence'], [{
            'basis': 'STATIC_CANDIDATE', 'subjects': [owner],
            'relationship': 'test-browser-factory-call-candidate', 'via': [facade],
        }])
        self.assertNotIn(runner, result['gateInputPaths'])
        self.assertEqual(result['testDiscovery']['currentCoverage'], 'NOT_VERIFIED')
        (self.repo / owner).write_text(files[owner] + files[owner], encoding='utf-8')
        self.commit()
        self.assertEqual(impact.report(self.repo, paths=[owner])['testDiscovery']['tests'], [])

    def test_registered_runner_reference_is_not_direct_test_registration(self):
        fixture = 'tools/smoke/subject_smoke.js'
        runner = 'tools/smoke/group_runner.js'
        targets = {
            fixture: "require('../../js/helper.js');",
            runner: "const profile = ['tools/smoke/subject_smoke.js'];",
            'docs/runners.md': 'Run [the subject smoke](../tools/smoke/subject_smoke.js).',
            'js/notes.js': "const note = 'tools/smoke/subject_smoke.js';",
            'package.json': json.dumps({'scripts': {'smoke:group': f'node {runner}',
                                                   'audit:notes': 'node js/notes.js'}}),
        }
        for name, content in targets.items():
            file = self.repo / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(content, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=['js/helper.js'])['testDiscovery']
        row, = result['tests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredScripts'], [])
        self.assertEqual(row['registeredTestReferences'], [
            {'path': runner, 'registeredScripts': ['smoke:group']}
        ])
        self.assertEqual(row['documentedTestReferences'], ['docs/runners.md'])
        self.assertEqual(result['currentCoverage'], 'NOT_VERIFIED')

    def test_python_imported_smoke_helper_links_its_registered_runner(self):
        subject = 'tools/recover/verify.py'
        fixture = 'tools/smoke/helpers/recovery_check.py'
        runner = 'tools/smoke/recovery_smoke.py'
        files = {
            subject: 'print("verify")',
            fixture: "def check(root):\n    return root / 'tools/recover/verify.py'\n",
            runner: 'from helpers.recovery_check import check\n',
            'docs/notes.md': 'tools/smoke/helpers/recovery_check.py',
            'tools/unrelated.py': 'from smoke.helpers.recovery_check import check\n',
            'package.json': json.dumps({'scripts': {'smoke:recovery': f'python {runner}',
                                                    'audit:unrelated': 'python tools/unrelated.py'}}),
        }
        for name, content in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        self.commit()
        result = impact.report(self.repo, paths=[subject])['testDiscovery']
        self.assertEqual(result['currentCoverage'], 'NOT_VERIFIED')
        row, = result['tests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredTestReferences'], [
            {'path': runner, 'registeredScripts': ['smoke:recovery']}
        ])

    def test_impact_joins_scoped_review_and_registration_without_fanning_out(self):
        review_test = 'tools/smoke/contract_smoke.js'
        nearby_test = 'tools/smoke/nearby_smoke.js'
        helper = 'tools/smoke/contract_smoke.fixture.js'
        capture = 'tools/smoke/capture_smoke.js'
        files = {
            'EveOS.html': '<script src="js/helper.js"></script>',
            review_test: "require('./contract_smoke.fixture');",
            helper: "exports.page = 'EveOS.html';",
            nearby_test: "open('EveOS.html');",
            capture: "open('EveOS.html');",
            'tools/dex/qualification_capture.py': '# simulated registered wrapper',
            'package.json': json.dumps({'scripts': {
                'smoke:ui': f'node {review_test} && node {nearby_test}',
                'smoke:capture': f'python -B tools/dex/qualification_capture.py a-capture {capture}',
                'smoke:mismatch': f'python -B tools/dex/qualification_capture.py another-capture {capture}',
            }}),
            'tools/dex/qualification_observations.json': json.dumps({
                'schema': 'eveos.dex.qualification-observations.v1',
                'fixtures': {'a-capture': {'entry': capture, 'sources': ['js/helper.js'],
                                            'dependencies': ['js/app.js'], 'scope': 'sample execution',
                                            'collector': 'node'}}}),
        }
        for name, body in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding='utf-8')
        reviewed = self.commit()
        review_file = self.repo / 'tools/dex/duplicate_reviews.json'
        review_file.write_text(json.dumps({'schema': 'eveos.dex.duplicate-review-context.v1', 'reviews': [
            {'sources': ['js/helper.js', 'js/app.js'], 'tests': [review_test, helper],
             'reviewedAt': reviewed, 'disposition': 'intentional-redundancy',
             'contract': 'Test an independent recovery path.'}
        ]}), encoding='utf-8')
        self.commit()

        def discovered(path='js/helper.js'):
            result = impact.report(self.repo, paths=[path])
            self.assertNotIn('smoke:ui', [gate['label'] for gate in result['gates']])
            report = result['testDiscovery']
            self.assertEqual(report['currentCoverage'], 'NOT_VERIFIED')
            return {test['path']: test for test in report['tests']}

        rows = discovered()
        self.assertNotIn(nearby_test, rows)
        self.assertEqual(next(iter(rows)), review_test)
        self.assertEqual(rows[review_test]['registeredScripts'], ['smoke:ui'])
        self.assertEqual(rows[review_test]['evidence'][0]['reviewState'], 'REVIEWED_DISTINCT_CONTRACT')
        self.assertEqual(rows[helper]['registeredScripts'], [])
        self.assertEqual(rows[capture]['evidence'][0]['basis'], 'REGISTERED_FIXTURE_SCOPE')
        self.assertEqual(rows[capture]['registeredScripts'], ['smoke:capture'])
        self.assertNotIn(capture, discovered('js/app.js'))  # A dependency is not an observed source.
        self.assertEqual(impact.report(self.repo, paths=['new.js'])['testDiscovery']['state'], 'UNKNOWN')

        (self.repo / helper).write_text('exports.page = false;', encoding='utf-8')
        self.commit()
        self.assertEqual(discovered()[review_test]['evidence'][0]['reviewState'], 'REASSESS_CHANGED_INPUTS')


    def test_rejects_invalid_path_and_range(self):
        with self.assertRaisesRegex(ValueError, 'repository-relative'):
            impact.report(self.repo, paths=['../elsewhere'])
        with self.assertRaisesRegex(ValueError, 'two-endpoint'):
            impact.report(self.repo, revision_range='HEAD...HEAD')
