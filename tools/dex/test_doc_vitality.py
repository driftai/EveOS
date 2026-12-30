import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import doc_vitality as D


class DocVitality(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)
        (self.root / '.gitignore').write_text('data/runtime/\n')
        self.paths = ['tools/app/main.py', 'tools/app/package.json', 'package.json', 'tools/dex/cli.py']
        self.text = {'package.json': json.dumps({'scripts': {'smoke:core': 'x'}}),
                     'tools/app/package.json': json.dumps({'scripts': {'serve': 'x'}}),
                     'tools/dex/cli.py': "sub.add_parser('cells')"}

    def read(self, doc, body, retired=()):
        self.text[doc] = body
        return D.measure_all(self.root, [doc], self.text, self.paths + [doc], retired).get(doc)

    def test_stale_references_lower_the_reading(self):
        got = self.read('docs/A.md', '`tools/app/main.py` `tools/app/gone.py` `npm run smoke:core` `dex.py cells`')
        self.assertEqual((got['refs'], got['stale'], got['percent']), (4, ['path:tools/app/gone.py'], 75.0))

    def test_subproject_paths_scripts_and_ignored_output_resolve(self):
        got = self.read('tools/app/README.md', '`main.py` `npm run serve` `data/runtime/out.json` `npm run smoke:core`')
        self.assertIsNone(got)  # runtime output is not checkable, leaving fewer than three references
        got = self.read('tools/app/README.md', '`main.py` `npm run serve` `npm run smoke:core` `data/runtime/x.json`')
        self.assertIsNone(got)
        got = self.read('tools/app/README.md', '`main.py` `npm run serve` `npm run smoke:core` `dex.py cells`')
        self.assertEqual(got['percent'], 100.0)

    def test_ignored_generated_paths_under_a_tracked_directory_do_not_count(self):
        self.paths += ['data/schema.json']
        got = self.read('docs/A.md', '`data/schema.json` `data/runtime/out.json` '
                        '`data/missing.json` `npm run smoke:core` `dex.py cells`')
        self.assertEqual((got['refs'], got['stale'], got['percent']),
                         (4, ['path:data/missing.json'], 75.0))

    def test_ignore_lookup_failure_does_not_manufacture_stale_references(self):
        with patch('doc_vitality.subprocess.run', return_value=subprocess.CompletedProcess([], 128, b'', b'error')):
            with self.assertRaisesRegex(ValueError, 'ignored documentation references'):
                self.read('docs/A.md', '`tools/app/main.py` `tools/app/missing.py` `npm run smoke:core`')

    def test_model_ids_and_urls_are_not_checkable_and_retired_paths_are_history(self):
        got = self.read('docs/B.md', '`Qwen/Qwen3-Coder` `https://x.dev/a/b` `tools/old.py` `tools/app/main.py` '
                        '`npm run smoke:core`', retired=['tools/old.py'])
        self.assertEqual((got['refs'], got['stale']), (3, []))

    def test_parent_relative_markdown_links_resolve_and_flag_stale_targets(self):
        got = self.read('docs/GUIDE.md', '[main](../tools/app/main.py) [cli](../tools/dex/cli.py) '
                        '[gone](../tools/app/gone.py) [escape](../../outside/secret.py)')
        self.assertEqual((got['refs'], got['stale'], got['percent']),
                         (3, ['path:../tools/app/gone.py'], 66.7))


if __name__ == '__main__':
    unittest.main()
