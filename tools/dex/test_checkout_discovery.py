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

    def test_domain_word_is_not_lost_from_exact_capability_name(self):
        result = self.lookup('find-capability', '--term', 'AudioFlix state recovery', '--limit', '1')
        self.assertEqual(result['results'][0]['path'], 'js/modules/features/audioflix/audioflix.state.recovery.js')

    def test_direct_and_indirect_reassessment_tracks_committed_edits(self):
        self.write('bridge.js', '// independent now\n')
        self.write('new.js', 'throw new Error();\n')
        args = ('advisory-cell', '--key', 'player.js')
        before = self.lookup(*args)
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
