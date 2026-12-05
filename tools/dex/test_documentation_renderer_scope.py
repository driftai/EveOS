"""Renderer boundary controls for exact tracked Markdown link observations."""
import unittest

from documentation_observations import BACKTICK, link_destinations


class MarkdownRendererScopeTest(unittest.TestCase):
    def test_same_line_code_uses_matching_delimiters_without_creating_paths(self):
        tick = BACKTICK
        lines = [
            f'See [{tick}the command{tick}](docs/tool.md) or [guide](docs/guide.md).',
            f'{tick*2}code {tick} [hidden](wrong.md){tick*2} then [shown](docs/read.md)',
            f'[literal-path](docs/{tick}wrong{tick}.md)',
            f'[not a {tick}link](wrong.md{tick})',
            f'<!-- {tick} literal HTML comment opener',
            '[comment](wrong.md)',
            '-->',
            '[visible](docs/visible.md)',
        ]
        self.assertEqual(list(link_destinations(lines)),[
            (1,'docs/tool.md'),(1,'docs/guide.md'),(2,'docs/read.md'),(8,'docs/visible.md')])

        guarded = f'Text <span data="{tick}x>{tick}"> [ambiguous](wrong.md)'
        self.assertEqual(list(link_destinations([guarded])),[])
        code = f'{tick}[demo](<example y.md>){tick} then [visible](docs/visible.md)'
        self.assertEqual(list(link_destinations([code])),[(1,'docs/visible.md')])

    def test_inline_comment_contents_are_never_counted_as_sources(self):
        lines = [
            'A paragraph with an inline comment <!-- before a link',
            '[hidden comment link](wrong.md)',
            '-->',
            '',
            'An inline comment <!-- [hidden](wrong.md) --> closes here',
            '[tracked root](/docs/live.md) [network path](//example.invalid/fake.md)',
        ]
        self.assertEqual(list(link_destinations(lines)),[(6,'/docs/live.md')])

    def test_block_html_ends_at_blank_line_and_does_not_leak_fence_or_reference(self):
        lines = [
            ' <DETAILS class="example">',
            '[literal](hidden.md)',
            '~~~',
            '[named]: hidden.md',
            ' \t',
            '[real](visible.md) [undefined][named]',
            '',
            '</details>',
            '[still literal](hidden.md)',
            '',
            '<div-input>',
            '',
            '[ordinary](other.md)',
        ]
        self.assertEqual(list(link_destinations(lines)),[(6,'visible.md'),(13,'other.md')])

    def test_raw_html_closes_only_with_its_matching_tag(self):
        lines = [
            '<PRE>',
            '</script>',
            '',
            '<style>',
            '[inside the pre](hidden.md)',
            '</pRe>',
            '[real](visible.md)',
        ]
        self.assertEqual(list(link_destinations(lines)),[(7,'visible.md')])

    def test_unsupported_multiline_span_keeps_paragraph_unknown(self):
        lines = [
            'Text before '+BACKTICK+'literal',
            '[not a link](wrong.md)',
            'closing '+BACKTICK,
            '',
            '[actual link](docs/real.md)',
        ]
        self.assertEqual(list(link_destinations(lines)),[(5,'docs/real.md')])


if __name__=='__main__':
    unittest.main()
