"""The existing offline Markdown renderer exchanges exact UTF-8 bytes."""
import os
from pathlib import Path
from shutil import which
import subprocess
import unittest

from markdown_renderer import checked_reference, render_documents

PWSH = which('pwsh')


class MarkdownRendererTransport(unittest.TestCase):
    @unittest.skipUnless(PWSH, 'PowerShell reference renderer unavailable')
    def test_non_ascii_heading_link_and_target_survive_pipe_roundtrip(self):
        self._assert_roundtrip()

    def _assert_roundtrip(self):
        adapter = Path(__file__).with_name('markdown_renderer.ps1')
        title = 'Caf\u00e9 \u0398'
        fragment = 'caf\u00e9-\u03b8'
        docs, engine = render_documents(PWSH, adapter, {
            'source.md': f'# {title}\n\n[Link](target.md#{fragment})\n',
            'target.md': f'# {title}\n',
        })
        href, = docs['source.md'].links
        destination, declared = href.split('#', 1)
        self.assertEqual(destination, 'target.md')
        self.assertEqual(checked_reference(declared, destination, {destination: docs[destination].names}), 'PASS')
        self.assertIn(fragment, docs['target.md'].names)
        self.assertEqual((engine['engine'], engine['profile']), ('Markdig', 'GitHub'))


    @unittest.skipUnless(PWSH, 'PowerShell reference renderer unavailable')
    def test_invalid_utf8_is_refused_then_valid_roundtrip_restored(self):
        adapter = Path(__file__).with_name('markdown_renderer.ps1')
        env = {key:value for key,value in os.environ.items()
               if key.upper() not in ('PSMODULEPATH','DOTNET_STARTUP_HOOKS')}
        # Valid JSON framing with malformed UTF-8 inside the string, not malformed JSON.
        for raw in (b'{"0":"# Caf\xff"}', b'{"0":"# Caf\xc3"}'):
            with self.subTest(raw=raw):
                result = subprocess.run([PWSH,'-NoLogo','-NoProfile','-NonInteractive','-File',str(adapter)],
                                        input=raw,capture_output=True,timeout=90,env=env)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(result.stdout,b'')
                self.assertTrue(result.stderr)
                self._assert_roundtrip()


if __name__ == '__main__':
    if not PWSH:
        raise SystemExit('Markdown renderer transport requires PowerShell pwsh.')
    unittest.main()
