"""Exercise the public DEX lookup command with no scorecard, ledger or installed JS tools."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import dex
from snapshot import git


class CheckoutDiscovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        git(self.repo, 'init', '-q')
        git(self.repo, 'config', 'core.autocrlf', 'false')
        self.write('js/modules/features/recovery/index.js', '// domain hint only')
        self.write('js/modules/features/audioflix/audioflix.state.recovery.js', '// recovery owner')
        self.write('js/modules/features/audioflix/audioflix.state.js', 'function setState() {}')
        self.write('tests/state.test.js', "require('../js/modules/features/audioflix/audioflix.state.js');")
        self.write('player.js', 'window.Player.restorePlaybackQueue = function () {};\n')
        self.write('duplicate.js', (self.repo/'player.js').read_text())
        self.write('bridge.js', "import './player.js';\n")
        self.write('tests/bridge.test.js', "require('../bridge.js');\n")
        self.write('tests/player.test.js', "require('../player.js');\n")
        self.write('secret.js', 'function uniquePrivateImplementation() {}\n')
        self.write('codec.py', 'def read_music_manifest(): pass\n')
        self.write('package.json', json.dumps({'scripts': {
            'test:player': 'node tests/player.test.js', 'test:bridge': 'node tests/bridge.test.js'}}))
        self.first = self.commit()

    def write(self, name, text):
        path = self.repo/name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text.encode())

    def commit(self):
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        return git(self.repo, 'rev-parse', 'HEAD').decode().strip()

    def lookup(self, command, *args):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['dex.py', command, '--repo', str(self.repo), *args]), redirect_stdout(output):
            dex.main()
        return json.loads(output.getvalue())

    def test_imported_plural_python_suite_is_an_affected_test(self):
        suite = 'tools/qualification/timing_tests.py'
        self.write(suite, 'import unittest\nclass Timings(unittest.TestCase):\n'
                          '    def test_clock(self): self.assertEqual(1, 1)\n')
        self.write('tools/qualification/test_runner.py', 'from timing_tests import Timings\n')
        self.write('tools/qualification/contests.py', 'def load(): pass\n')
        self.write('tools/qualification/timing_tests_helper.py', 'def check(): pass\n')
        self.write('tools/qualification/timing_tests.js', 'function check() {}\n')
        self.commit()
        cell = self.lookup('advisory-cell', '--key', suite)
        self.assertEqual(cell['cell']['category'], 'test-candidate')
        self.assertEqual(cell['registeredScripts'], [])
        result = self.lookup('compare-advisory', '--prior-ref', self.first)
        affected = {r['path']: r['relation'] for r in result['affectedTests']['items']}
        self.assertEqual(affected, {suite: 'changed-input',
                                    'tools/qualification/test_runner.py': 'changed-input'})
        self.assertFalse(result['evidenceCarried'])
        self.assertEqual(result['qualification'], 'NOT_ASSESSED')

    def test_advisory_exposes_bounded_policy_and_link_measures_not_clause_scores(self):
        native = Path(dex.__file__).resolve().parents[2] / 'tools/smoke/first_party_file_size_smoke.js'
        self.write('tools/smoke/first_party_file_size_smoke.js', native.read_text(encoding='utf-8'))
        self.write('docs/example.md', '[existing](../player.js) and [missing](missing.js)\n')
        self.commit()
        source = self.lookup('advisory-cell', '--key', 'player.js', '--analyzer-evidence')['analyzerEvidence']
        size = source['boundedMeasures']['first-party-line-policy']
        self.assertEqual(size['boundsPercent'], [100, 100])
        self.assertEqual(size['wholeClause'], 'UNKNOWN')
        self.assertIsNone(source['duplicateReviewCoverage'])
        doc = self.lookup('advisory-cell', '--key', 'docs/example.md', '--analyzer-evidence')['analyzerEvidence']
        links = doc['boundedMeasures']['tracked-markdown-destinations']
        self.assertEqual((links['eligible'], links['beneficial'], links['adverse']), (2, 1, 1))
        self.assertEqual(links['boundsPercent'], [50, 50])
        self.assertEqual(links['wholeClause'], 'UNKNOWN')

    def test_peer_review_coverage_is_conservative_when_peers_are_omitted(self):
        from analyzer_evidence import peer_review_coverage
        row = dict(peerCount=3, peers=[dict(review=dict(state='REVIEWED_DISTINCT_CONTRACT')),
                                     dict(review=dict(state='REASSESS_CHANGED_INPUTS'))])
        coverage = peer_review_coverage(row)
        self.assertEqual((coverage['retainedReviewedVisible'], coverage['lowerBoundPercent']), (1, 33.33))
        self.assertEqual(coverage['wholeClause'], 'UNKNOWN')

    def test_advisory_cell_exposes_importing_registered_test(self):
        subject = 'tools/recover/verify.py'
        fixture = 'tools/smoke/helpers/recovery_check.py'
        runner = 'tools/smoke/recovery_smoke.py'
        self.write(subject, 'print("verify")')
        self.write(fixture, "def check(root):\n    return root / 'tools/recover/verify.py'\n")
        self.write(runner, 'from helpers.recovery_check import check\n')
        self.write('package.json', json.dumps({'scripts': {'smoke:recovery': f'python {runner}'}}))
        self.commit()
        view = self.lookup('advisory-cell', '--key', subject)
        row, = view['candidateTests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredScripts'], [])
        self.assertEqual(row['registeredTestReferences'], [
            {'path': runner, 'registeredScripts': ['smoke:recovery']}
        ])
        self.assertEqual(view['qualification'], 'NOT_ASSESSED')
        self.write('tools/smoke/a_unregistered.py', "target = 'tools/recover/verify.py'\n")
        self.commit()
        limited = self.lookup('advisory-cell', '--key', subject, '--limit', '1')
        self.assertEqual(limited['candidateTests'][0]['path'], fixture)

    def test_ranked_reuse_and_redundancy(self):
        report = self.lookup('find-capability', '--term', 'restore playback queue')
        self.assertEqual(report['commit'], self.first)
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')
        self.assertFalse(report['checkout']['uncommittedChanges'])
        item = report['results'][0]
        self.assertEqual(item['path'], 'player.js')
        self.assertEqual(item['matched']['symbol'], ['playback', 'queue', 'restore'])
        self.assertNotIn('id', item)
        self.assertEqual(item['candidateTests'][0]['registeredScripts'], ['test:player'])
        self.assertIn('exact-blob-candidate', item['redundancyCandidates'][0]['reasons'])
        self.assertEqual(self.lookup('find-capability', '--term', 'music manifest')['results'][0]['path'], 'codec.py')
        self.assertFalse(self.lookup('find-capability', '--term', 'uniquePrivateImplementation')['results'])

    def test_advisory_cell_shares_static_test_asset_links_without_propagation(self):
        consumer = 'tools/smoke/player_asset_smoke.js'
        self.write(consumer, """const path = require('node:path');
const ROOT = path.resolve(__dirname, '..', '..');
const files = [
    path.join(ROOT, 'player.js'),
];
""")
        self.write('package.json', json.dumps({'scripts': {'smoke:player': f'node {consumer}'}}))
        self.commit()
        report = self.lookup('advisory-cell', '--key', 'player.js')
        candidates = {row['path']: row for row in report['candidateTests']}
        self.assertEqual(candidates[consumer]['relationships'], ['test-node-path-candidate'])
        self.assertEqual(candidates[consumer]['registeredScripts'], ['smoke:player'])
        self.assertNotIn(consumer, {row['path'] for row in report['consumers']})
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')

    def test_short_candidate_list_prioritizes_registered_test_without_hiding_count(self):
        self.write('tests/a_player_reference.test.js', "require('../player.js');")
        self.write('tests/zz_player_focus.test.js', "require('../player.js');")
        self.write('package.json', json.dumps({'scripts': {
            'test:focused': 'node tests/zz_player_focus.test.js'}}))
        self.commit()
        report = self.lookup('advisory-cell', '--key', 'player.js', '--limit', '1')
        row, = report['candidateTests']
        self.assertEqual(row['path'], 'tests/zz_player_focus.test.js')
        self.assertEqual(row['registeredScripts'], ['test:focused'])
        self.assertEqual(report['counts']['tests'], 3)
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')

    def test_browser_smoke_reads_unique_runtime_global_without_owning_it(self):
        owner = 'category-actions.js'
        smoke = 'smoke/category-delete.js'
        decoy = 'tests/category-double.js'
        self.write(owner, 'window.deleteCategory = async function () {};')
        self.write(smoke, 'await page.evaluate(async () => window.deleteCategory("Alpha"));')
        self.write(decoy, 'window.deleteCategory = function () {};')
        self.write('package.json', json.dumps({'scripts': {'smoke:scope': 'node ' + smoke}}))
        prior = self.commit()
        report = self.lookup('advisory-cell', '--key', owner)
        links = {r['path']: r for r in report['candidateTests']}
        self.assertEqual(set(links), {smoke})
        self.assertEqual(links[smoke]['relationships'], ['global-function-call-candidate'])
        self.assertEqual(links[smoke]['registeredScripts'], ['smoke:scope'])
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')
        self.write(owner, 'window.deleteCategory = async function () { return true; };')
        self.commit()
        result = self.lookup('compare-advisory', '--prior-ref', prior)
        self.assertEqual([(r['path'], r['relation']) for r in result['affectedTests']['items']],
                         [(smoke, 'direct-reference')])
        self.assertFalse(result['evidenceCarried'])
        self.assertEqual(result['qualification'], 'NOT_ASSESSED')
        self.write('other-runtime.js', 'window.deleteCategory = function () {};')
        self.commit()
        self.assertEqual(self.lookup('advisory-cell', '--key', owner)['candidateTests'], [])

    def test_domain_word_is_not_lost_from_exact_capability_name(self):
        result = self.lookup('find-capability', '--term', 'AudioFlix state recovery', '--limit', '1')
        self.assertEqual(result['results'][0]['path'], 'js/modules/features/audioflix/audioflix.state.recovery.js')

    def test_direct_and_indirect_reassessment_tracks_committed_edits(self):
        self.write('tools/qualification/selector.py', "SMOKE = 'tests/player.test.js'\n")
        self.write('tools/qualification/consumer.py', 'from selector import SMOKE\n')
        self.commit()
        self.write('bridge.js', '// independent now\n')
        self.write('new.js', 'throw new Error();\n')
        args = ('advisory-cell', '--key', 'player.js', '--limit', '50')
        before = self.lookup(*args)
        self.assertFalse(any(r['path'].startswith('tools/qualification/')
                             for r in before['recheck']['candidates']))
        self.assertTrue(before['checkout']['uncommittedChanges'])
        self.assertFalse(before['checkout']['includesLocalEdits'])
        self.assertEqual(before['counts']['tests'], 1)
        self.assertEqual({r['path'] for r in before['recheck']['tests']},
                         {'tests/player.test.js', 'tests/bridge.test.js'})
        self.assertEqual(before['recheck']['qualification'], 'NOT_QUALIFIED')
        head = self.commit()
        after = self.lookup(*args)
        self.assertEqual(after['commit'], head)
        self.assertEqual(after['recheck']['testCount'], 1)
        self.assertFalse(self.lookup(*args, '--ref', self.first)['checkout']['sameCommit'])

    def test_compare_ranks_transitive_recheck_before_unverified_support(self):
        self.write('a-other.js', 'function unrelatedHelper() {}\n')
        self.write('z-wrapper.js', "import './bridge.js';\n")
        self.write('tests/bridge.test.js', "require('../bridge.js'); require('../a-other.js');\n")
        prior = self.commit()
        self.write('player.js', 'window.Player.restorePlaybackQueue = function () { return 1; };\n')
        self.commit()
        args = ('compare-advisory', '--prior-ref', prior)
        full = self.lookup(*args, '--limit', '40')
        rows = full['recheck']['items']
        paths = [row['path'] for row in rows]
        pivot = paths.index('z-wrapper.js')
        self.assertLess(pivot, paths.index('a-other.js'))
        self.assertEqual(rows[paths.index('a-other.js')]['reasons'],
                         ['supporting-evidence-impact-unverified'])
        bounded = self.lookup(*args, '--limit', str(pivot + 1))
        self.assertEqual(bounded['recheck']['items'], rows[:pivot + 1])
        self.assertEqual(bounded['recheck']['count'], len(rows))
        self.assertEqual(bounded['recheck']['omitted'], len(rows) - pivot - 1)
        self.assertEqual(bounded['recheck']['supportingEvidenceUnverifiedOnlyCount'], 1)
        self.assertFalse(bounded['evidenceCarried'])
        self.assertEqual(bounded['qualification'], 'NOT_ASSESSED')

    def test_compare_labels_only_exact_loader_stamp_changes(self):
        chunk = 'js/config/manifest/scripts.parts/03-feature-modules.js'
        changed = 'js/config/manifest/scripts.parts/04-semantic-change.js'
        arbitrary = 'misc.js'
        page = '<script src="js/player.js?v=112233445566"></script>\n'
        lines = '    "js/player.js?v=112233445566",\n'
        self.write('EveOS.html', page)
        self.write(chunk, lines)
        self.write(changed, lines)
        self.write(arbitrary, lines)
        prior = self.commit()
        stamp = lambda text: text.replace('112233445566', 'aabbccddeeff')
        self.write('EveOS.html', stamp(page))
        self.write(chunk, stamp(lines))
        self.write(changed, stamp(lines).replace('player.js','other.js'))
        self.write(arbitrary, stamp(lines))
        head = self.commit()
        report = self.lookup('compare-advisory', '--ref', head, '--prior-ref', prior)
        rows = {row['path']: row for row in report['sourceChanges']['items']}
        self.assertEqual({path for path, row in rows.items()
                          if row.get('changeDetail') == 'asset-version-token-only'}, {'EveOS.html', chunk})
        self.assertEqual({path for path in rows}, {'EveOS.html', chunk, changed, arbitrary})
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')
        self.assertFalse(report['evidenceCarried'])

    def test_watchfusion_bundle_projection_is_separate_and_ordered(self):
        from hashlib import sha256
        from asset_discovery import _WATCHFUSION_BUNDLE_OWNER as owner, _WATCHFUSION_CONFIG as config

        public = 'tools/WatchFusion/public/client/'
        first, second = public+'core.js', public+'bootstrap.js'
        start, end = '  const clientFiles = [\n', '  ];\n'
        a, b = "    'client/core.js',\n", "    'client/bootstrap.js',\n"
        self.write(owner, start+a+b+end)
        self.write(config, '// fixture root')
        self.write(first, '// first')
        self.write(second, '// second')
        prior = self.commit()
        oid = git(self.repo, 'rev-parse', prior+':'+config).decode().strip()
        shell = sha256((start+'<<reviewed-public-client-list>>\n'+end).encode()).hexdigest()
        live = ('--ref', prior, '--key', owner, '--limit', '1')
        before = self.lookup('advisory-cell', *live)
        with patch('asset_discovery._WATCHFUSION_ROOT_BINDING',oid), patch('asset_discovery._WATCHFUSION_BUNDLE_SHELL',shell):
            after = self.lookup('advisory-cell', *live)
            advisory = after.pop('watchFusionBundle')
            self.assertEqual(advisory['items'], [dict(path=first,ordinal=1)])
            self.assertEqual((advisory['declaredInputCount'],advisory['omitted']), (2,1))
            self.assertEqual(advisory['execution'], 'NOT_ESTABLISHED')
            self.assertEqual(after, before)
            self.write(second, '// changed second')
            self.commit()
            change = self.lookup('compare-advisory', '--prior-ref',prior)
            bundle = change['watchFusionBundle']
            self.assertEqual(bundle['items'], [dict(path=second,ordinal=2,pathChanged=True)])
            self.assertEqual(bundle['selection'], 'CHANGED_CURRENT_INPUT_PATHS')
            self.assertEqual(bundle['changedDeclaredInputPathCount'], 1)
            self.assertEqual(change['qualification'],'NOT_ASSESSED')
            self.assertFalse(change['evidenceCarried'])

            # An owner edit can reorder inputs without changing their file bytes.
            # The full current declaration must not imply every listed path changed.
            self.write(owner, start+b+a+end)
            self.commit()
            change = self.lookup('compare-advisory', '--prior-ref',prior,'--limit','1')
            bundle = change['watchFusionBundle']
            self.assertEqual(bundle['selection'], 'FULL_CURRENT_DECLARATION')
            self.assertEqual(bundle['items'], [dict(path=second,ordinal=1,pathChanged=True)])
            self.assertEqual((bundle['declaredInputCount'],bundle['changedDeclaredInputPathCount'],
                              bundle['omitted']), (2,1,1))
            change = self.lookup('compare-advisory', '--prior-ref',prior)
            self.assertEqual(change['watchFusionBundle']['items'][1],dict(path=first,ordinal=2,pathChanged=False))

    def test_benchmark_and_search_share_bounded_mentions_without_ownership(self):
        self.write('transport.js', "const action = 'opensearch'; const resource = 'articles';")
        self.commit()
        query = 'OpenSearch articles'
        result = self.lookup('find-capability', '--term', query)
        item = result['results'][0]
        self.assertEqual(item['path'], 'transport.js')
        self.assertEqual(item['sourceMentions'], ['article', 'opensearch'])
        self.assertEqual(item['directCapabilityTerms'], [])
        self.assertNotEqual(item['responsibility'], 'owner-candidate')
        corpus = self.repo/'judgments.json'
        cases = [dict(id='wire', query=query, relevant=['transport.js']),
                 dict(id='queue', query='restore playback queue', relevant=['player.js'])]
        corpus.write_text(json.dumps(dict(schema='eveos.dex.advisory-relevance.v1', cases=cases)), encoding='utf-8')
        report = self.lookup('benchmark-advisory', '--queries', str(corpus), '--limit', '1')
        self.assertEqual(report['benchmark']['recallAtK'], 1)
        self.assertEqual(report['benchmark']['results'][0]['retrieved'], ['transport.js'])
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')
        cases[0]['relevant'] = ['deleted.js']
        corpus.write_text(json.dumps(dict(schema='eveos.dex.advisory-relevance.v1', cases=cases)), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.lookup('benchmark-advisory', '--queries', str(corpus))

    def test_compare_unlinked_dependency_and_removed_test(self):
        self.write('bridge.js', '// no longer a consumer\n')
        (self.repo/'tests/player.test.js').unlink()
        self.write('tests/new.test.js', "require('../player.js');\n")
        head = self.commit()
        result = self.lookup('compare-advisory', '--prior-ref', self.first)
        self.assertEqual((result['priorCommit'], result['commit']), (self.first, head))
        self.assertFalse(result['evidenceCarried'])
        self.assertEqual(result['qualification'], 'NOT_ASSESSED')
        self.assertEqual({r['path'] for r in result['affectedTests']['items']},
                         {'tests/bridge.test.js', 'tests/new.test.js'})
        self.assertEqual([r['path'] for r in result['formerTests']['items']], ['tests/player.test.js'])
        self.assertEqual({r['path']:r['change'] for r in result['sourceChanges']['items']},
                         {'bridge.js':'modified','tests/new.test.js':'added','tests/player.test.js':'removed'})
        self.assertIn('player.js', [r['path'] for r in result['recheck']['items']])
        self.assertNotIn('tests/state.test.js', json.dumps(result))
        self.assertNotIn('"id":', json.dumps(result))
        short = self.lookup('compare-advisory', '--prior-ref', self.first, '--limit', '1')
        self.assertEqual(short['affectedTests']['omitted'], 1)
        self.assertEqual(len(short['affectedTests']['items']), 1)

    def test_compare_separates_indirect_and_removed_links(self):
        self.write('player.js', 'function replacement() {}')
        self.commit()
        result = self.lookup('compare-advisory', '--prior-ref', self.first)
        self.assertEqual([(r['path'], r['relation']) for r in result['affectedTests']['items']],
                         [('tests/player.test.js','direct-reference')])
        self.assertEqual([r['path'] for r in result['reviewOnlyTests']['items']], ['tests/bridge.test.js'])
        self.assertEqual(result['formerTests']['count'], 0)

    def test_compare_only_changed_registration_and_its_targets(self):
        self.write('package.json', json.dumps({'scripts': {
            'test:player':'node tests/player.test.js privateArgument', 'test:bridge':'node tests/bridge.test.js'}}))
        self.commit()
        result = self.lookup('compare-advisory', '--prior-ref', self.first)
        self.assertEqual([r['path'] for r in result['registrationChanges']['items']], ['tests/player.test.js'])
        self.assertEqual([r['path'] for r in result['affectedTests']['items']], ['tests/player.test.js'])
        self.assertNotIn('privateArgument', json.dumps(result))
        self.assertIn('supporting-evidence-changed',
                      next(r['reasons'] for r in result['recheck']['items'] if r['path']=='player.js'))

    def test_compare_never_ignores_explicit_evidence_or_moving_prior(self):
        self.write('unrelated.txt', 'new')
        current = self.commit()
        args = ('compare-advisory', '--prior-ref', self.first)
        for flag in (('--prior-sha256', '0'*64), ('--prior-scorecard','missing'),
                     ('--staged-preview','file','0'*64), ('--prior-fixture-receipt','file','0'*64)):
            with self.assertRaisesRegex(ValueError, 'scorecard'):
                self.lookup(*args, *flag)
        with self.assertRaisesRegex(ValueError, 'ancestor'):
            self.lookup('compare-advisory', '--ref', self.first, '--prior-ref', current)
        with self.assertRaisesRegex(ValueError, 'Prior reference changed'):
            import checkout_discovery
            resolve = checkout_discovery.commit_coordinates
            def moved(repo, ref='HEAD'):
                return (current, '') if ref==self.first else resolve(repo, ref)
            with patch('checkout_discovery.commit_coordinates', side_effect=moved):
                self.lookup(*args)

    def test_nested_command_change_rechecks_only_the_disconnected_target(self):
        scripts={'test:player':'node tests/player.test.js', 'test:bridge':'node tests/bridge.test.js',
                 'test:bundle':'npm run --silent test:player && npm run test:bridge',
                 'test:all':'npm.cmd run test:bundle', 'unsafe':'cd here && npm run test:bundle',
                 'loop':'npm run loop && npm run test:all'}
        self.write('package.json',json.dumps({'scripts':scripts}))
        prior=self.commit()
        result=self.lookup('find-capability','--term','test:all')
        targets=result['scriptTargets']
        self.assertEqual((targets['directCount'], targets['nestedCount']), (0,2))
        self.assertEqual(targets['execution'],'NOT_ESTABLISHED')
        self.assertEqual({item['path'] for item in targets['items']},{'tests/player.test.js','tests/bridge.test.js'})
        player=self.lookup('advisory-cell','--key','tests/player.test.js')
        self.assertEqual(player['registeredScripts'],['test:player'])
        self.assertEqual(player['enclosingScripts'],['loop','test:all','test:bundle'])
        scripts['test:bundle']='npm run test:bridge'
        self.write('package.json',json.dumps({'scripts':scripts}))
        self.commit()
        delta=self.lookup('compare-advisory','--prior-ref',prior)
        self.assertEqual([r['path'] for r in delta['registrationChanges']['items']],['tests/player.test.js'])
        lost=delta['registrationChanges']['items'][0]
        self.assertEqual(lost['priorEnclosingScripts'],player['enclosingScripts'])
        self.assertEqual(lost['enclosingScripts'],[])
        self.assertEqual(lost['priorScripts'],lost['registeredScripts'])
        self.assertEqual([r['path'] for r in delta['affectedTests']['items']],['tests/player.test.js'])

    def test_npm_options_are_not_script_operands(self):
        from checkout_discovery import script_parents
        commands={'valid':'npm run --silent smoke:real',
                  'missing':'npm run --silent',
                  'flag':'npm run --silent --other',
                  'trailing':'npm run smoke:real -- --silent',
                  '--silent':'node tests/player.test.js',
                  '--other':'node tests/bridge.test.js',
                  'smoke:real':'node tests/player.test.js'}
        self.assertEqual(dict(script_parents(commands)),{'smoke:real':{'valid'}})

    def test_explicit_evidence_never_downgrades(self):
        args = ('advisory-cell', '--key', 'player.js')
        with self.assertRaisesRegex(ValueError, 'pin requires'):
            self.lookup(*args, '--scorecard-sha256', '0'*64)
        with self.assertRaisesRegex(ValueError, 'require --scorecard'):
            self.lookup(*args, '--qualification-run', 'report', '0'*64)
        with self.assertRaises((ValueError, OSError)):
            self.lookup(*args, '--scorecard', str(self.repo/'missing'))
        with self.assertRaisesRegex(ValueError, 'Reference changed'):
            with patch('checkout_discovery.commit_coordinates', side_effect=[(self.first, ''), ('other', '')]):
                self.lookup(*args)
