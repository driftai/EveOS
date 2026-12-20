import argparse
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
