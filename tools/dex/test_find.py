import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import cli_extensions
import find


def result(*rows):
    return dict(commit='a' * 40, terms=['debounce', 'resize'], results=[
        dict(path=path, responsibility=role, missingTerms=missing, matched={'symbol': ['x']},
             counts=dict(consumers=consumers, tests=tests)) for path, role, missing, consumers, tests in rows])


class Find(unittest.TestCase):
    def test_complete_matches_rank_first_and_suggest_reuse(self):
        summary = find.summarize(result(('weak.js', 'related-candidate', ['debounce', 'resize'], 0, 0),
                                        ('partial.js', 'owner-candidate', ['resize'], 2, 0),
                                        ('full.js', 'owner-candidate', [], 3, 1)), [], 5)
        self.assertEqual([row['path'] for row in summary['rows']], ['full.js', 'partial.js', 'weak.js'])
        self.assertEqual([row['hint'] for row in summary['rows']], ['reuse', 'extend', 'related'])
        self.assertEqual(summary['verdict'], 'REUSE')

    def test_definitions_alone_suggest_extend_and_nothing_suggests_create(self):
        empty = result(('weak.js', 'related-candidate', ['debounce', 'resize'], 0, 0))
        self.assertEqual(find.summarize(empty, [dict(path='a.js', line=3, text='function debounce()')], 5)['verdict'], 'EXTEND')
        self.assertEqual(find.summarize(empty, [], 5)['verdict'], 'CREATE')

    def test_definitions_find_named_functions_in_tracked_files(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
            (repo / 'a.js').write_text('const x = 1;\nfunction debounceResize(fn) { return fn; }\n')
            (repo / 'b.py').write_text('def handler():\n    pass\n')
            (repo / 'c.min.html').write_text('const debounceX = ' + 'x' * 400 + '\n')
            (repo / 'untracked.js').write_text('function debounce() {}\n')
            subprocess.run(['git', 'add', 'a.js', 'b.py', 'c.min.html'], cwd=repo, check=True)
            found = find.definitions(repo, ['debounce', 'handler', 'of'])
        self.assertEqual([(row['path'], row['line']) for row in found], [('a.js', 2)])

    def test_committed_definitions_use_names_and_survive_unicode_line_separators(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=repo).decode().strip()
            git('init', '-q')
            (repo / 'a.js').write_text('function read() { return "a\u2028b"; }\n', encoding='utf-8')
            (repo / 'b.js').write_text('function readOther() {}\nfunction readJson() {}\nfunction runtimeUrl() {}\n')
            git('add', '.')
            git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.org', 'commit', '-qm', 'base')
            (repo / 'b.js').write_text('function readDirty() {}\n')
            self.assertEqual(find.definitions(repo, ['url'], commit=git('rev-parse', 'HEAD'))[0]['line'], 3)
            found = find.definitions(repo, ['read', 'json'], commit=git('rev-parse', 'HEAD'))
        self.assertEqual([(row['path'], row['line']) for row in found], [('b.js', 2), ('a.js', 1)])
        self.assertIn('readJson', found[0]['text'])
        self.assertNotIn('return', found[1]['text'])

    def test_historical_find_reads_only_the_requested_commit(self):
        from snapshot import git

        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            git(repo, 'init', '-q')
            git(repo, 'config', 'core.autocrlf', 'false')

            def commit():
                git(repo, 'add', '.')
                git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.org',
                    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
                return git(repo, 'rev-parse', 'HEAD').decode().strip()

            (repo/'original.js').write_text('function debounceOriginal() {}\n', encoding='utf-8')
            old = commit()
            git(repo, 'mv', 'original.js', 'current.js')
            (repo/'current.js').write_text('function debounceCurrent() {}\n', encoding='utf-8')
            head = commit()
            (repo/'current.js').write_text('function debounceDirty() {}\n', encoding='utf-8')
            parser = argparse.ArgumentParser()
            find.arguments(parser.add_subparsers(dest='command'))

            def query(*flags):
                out = StringIO()
                args = parser.parse_args(['find', '--repo', str(repo), '--json', '--no-log', 'debounce', *flags])
                with redirect_stdout(out):
                    find.cli(args)
                return json.loads(out.getvalue())

            past = query('--ref', old)
            current = query()
            self.assertEqual(past['commit'], old)
            self.assertEqual(current['commit'], head)
            self.assertIn('debounceOriginal', past['definitions'][0]['text'])
            self.assertIn('debounceCurrent', current['definitions'][0]['text'])
            self.assertNotIn('current.js', [row['path'] for row in past['rows']])
            self.assertEqual(past['tree'], git(repo, 'rev-parse', f'{old}^{{tree}}').decode().strip())

    def test_context_hits_and_tests_do_not_outrank_real_implementation(self):
        data = result(('mention.js', 'related-candidate', [], 0, 0),
                      ('fixture.js', 'test', [], 0, 0),
                      ('actor.js', 'implementation-candidate', [], 0, 0))
        data['results'][0].update(matched={'context':['debounce', 'resize']})
        summary = find.summarize(data, [], 3)
        self.assertEqual(summary['rows'][0]['path'], 'actor.js')
        self.assertEqual([r['hint'] for r in summary['rows']], ['reuse', 'related', 'related'])

    def test_test_support_owner_does_not_claim_product_ownership(self):
        data = result(('tests/room-lab.js', 'owner-candidate', [], 12, 6),
                      ('viewer.js', 'implementation-candidate', [], 2, 1))
        data['results'][0].update(category='test-candidate',
            responsibilityEvidence=['multiple-written-test-imports-no-direct-registration'])
        summary = find.summarize(data, [], 2)
        self.assertEqual([r['path'] for r in summary['rows']], ['viewer.js', 'tests/room-lab.js'])
        self.assertEqual((summary['rows'][1]['role'], summary['rows'][1]['hint']),
                         ('test-support-candidate', 'related'))
        data['results'] = data['results'][:1]
        defs = [dict(path='tests/room-lab.js')]
        self.assertEqual(find.summarize(data, defs, 1)['verdict'], 'CREATE')
        data['intent'] = 'test'
        self.assertEqual(find.summarize(data, defs, 1)['verdict'], 'REUSE')

    def test_lexical_only_related_matches_do_not_recommend_reuse(self):
        data = result(('filename.js', 'related-candidate', [], 1, 0),
                      ('consumer.js', 'consumer-candidate', [], 1, 0),
                      ('signal.js', 'related-candidate', [], 0, 0),
                      ('strong.js', 'consumer-candidate', [], 1, 0),
                      ('owner.js', 'owner-candidate', [], 2, 1))
        for row, matched in zip(data['results'], (
                {'file': ['debounce', 'resize']},
                {'file': ['debounce'], 'symbol': ['other']},
                {'signal': ['debounce', 'resize']},
                {'operation': ['debounce'], 'file': ['resize']},
                {'symbol': ['debounce', 'resize']})):
            row.update(matched=matched, directCapabilityTerms=['debounce', 'resize'])
        summary = find.summarize(data, [], 5)
        self.assertEqual([row['path'] for row in summary['rows']],
                         [row['path'] for row in data['results']])
        self.assertEqual([row['hint'] for row in summary['rows']],
                         ['related', 'related', 'related', 'reuse', 'reuse'])
        self.assertEqual(summary['verdict'], 'REUSE')
        data['results'] = data['results'][:3]
        summary = find.summarize(data, [], 5)
        self.assertEqual(summary['verdict'], 'CREATE')
        self.assertIn('review related leads before creating', find.render('debounce resize', summary))

    def test_explicit_implementations_and_test_doc_intents_keep_hints(self):
        roles = ['owner-candidate', 'implementation-candidate', 'delegating-candidate']
        for role in roles:
            with self.subTest(role=role):
                summary = find.summarize(result(('cell.js', role, [], 0, 0)), [], 1)
                self.assertEqual(summary['rows'][0]['hint'], 'reuse')
        for intent in ('test', 'documentation'):
            data = result(('cell', intent, [], 0, 0))
            data['intent'] = intent
            self.assertEqual(find.summarize(data, [], 1)['rows'][0]['hint'], 'reuse')
    def test_explicit_subsystem_breaks_ties_but_keeps_stronger_external_matches(self):
        data = result(('external.js', 'owner-candidate', ['resize'], 9, 0),
                      ('local.js', 'owner-candidate', ['debounce'], 1, 0),
                      ('exact.js', 'owner-candidate', [], 2, 0))
        data['results'][1]['subsystemMatch'] = True
        summary = find.summarize(data, [], 3)
        self.assertEqual([r['path'] for r in summary['rows']], ['exact.js', 'local.js', 'external.js'])
        data['results'][1]['subsystemMatch'] = False
        self.assertEqual([r['path'] for r in find.summarize(data, [], 3)['rows']],
                         ['exact.js', 'external.js', 'local.js'])

    def test_explicit_smoke_requests_and_shared_helpers_are_not_demoted(self):
        from collections import defaultdict
        from types import SimpleNamespace
        from advisory_search import rank

        paths = ('tools/smoke/helpers/nexus-hosted-seed.cjs',
                 'tools/smoke/helpers/nexus-hosted-smoke.cjs',
                 'js/nexus.js', 'tools/smoke/other-hosted-smoke.cjs')
        rows = {path: dict(path=path, subsystem='tools/smoke' if path.startswith('tools/') else 'js',
                           category='test-candidate' if path.startswith('tools/') else 'source-candidate',
                           advisory={'symbols': [{'name': symbol}]}) for path, symbol in
                zip(paths, ('withNexusHostedSeed', 'nexusHostedSmoke', 'nexus', 'otherHostedSmoke'))}
        view = SimpleNamespace(rows=rows, contexts={}, memberships=defaultdict(set),
                               incoming=defaultdict(list, {paths[0]: [
                                   dict(source=paths[i], target=paths[0], kind='js-module-candidate')
                                   for i in (1, 3)]}),
                               outgoing=defaultdict(list), group_membership=defaultdict(list),
                               locate=lambda key: dict(path=key), result=lambda **fields: fields)

        from advisory_search import shared_test_support
        self.assertTrue(shared_test_support(view, paths[0]))
        helper = rank(view, 'Nexus hosted seed', rows, None, 10)
        self.assertEqual(find.summarize(helper, [], 3)['rows'][0]['path'], paths[0])
        self.assertEqual(find.summarize(helper, [], 3)['rows'][0]['hint'], 'reuse')
        smoke = rank(view, 'Nexus hosted smoke', rows, None, 10)
        self.assertEqual(smoke['intent'], 'test')
        self.assertEqual(find.summarize(smoke, [], 3)['rows'][0]['path'], paths[1])
        self.assertEqual(rows[paths[0]]['category'], 'test-candidate')

    def test_uses_and_outcomes_append_to_the_ignored_runtime_log(self):
        with tempfile.TemporaryDirectory() as temp:
            repo = Path(temp)
            find.log(repo, dict(kind='query', query='q'))
            find.log(repo, dict(kind='outcome', query='q', outcome='reuse', path='full.js'))
            rows = [json.loads(line) for line in (repo / find.LOG).read_text().splitlines()]
        self.assertEqual([row['kind'] for row in rows], ['query', 'outcome'])
        self.assertTrue(all(row['schema'] == find.SCHEMA and row['at'] for row in rows))

    def test_find_registers_through_extensions_without_editing_dex(self):
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest='command')
        extensions = cli_extensions.register(sub)
        self.assertIs(extensions['find'], find)
        args = parser.parse_args(['find', 'debounce a resize handler', '--limit', '3'])
        self.assertEqual((args.query, args.limit, args.record), ('debounce a resize handler', 3, None))
        outcome = parser.parse_args(['find', 'q', '--record', 'extend', '--path', 'full.js'])
        self.assertEqual((outcome.record, outcome.path), ('extend', 'full.js'))


if __name__ == '__main__':
    unittest.main()
