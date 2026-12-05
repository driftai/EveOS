"""Renderer boundary controls for exact tracked Markdown link observations."""
import unittest

import test_dex
from snapshot import snapshot

from documentation_observations import BACKTICK, link_destinations, observations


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


class FragmentEvidenceTest(unittest.TestCase):
    def test_tracked_targets_keep_file_and_anchor_results_separate(self):
        fixture=test_dex.GenesisContract()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.write('docs/target.md',('''# Start
# Start
# Θ
<a name="stable-id"></a>

~~~
# Hidden
~~~
''').encode('utf8'))
        fixture.write('docs/unsupported.md',b'# Heading with `inline code`\n')
        fixture.write('docs/links.md',b'''# Current
[known](target.md#start-1)
[unicode](target.md#%CE%B8)
[named](target.md#stable-id)
[not rendered](target.md#hidden)
[missing file](absent.md#missing)
[unsupported heading](unsupported.md#heading-with-inline-code)
[bad encoded value](target.md#%FF)
[local](#current)
''')
        fixture.git('add','docs')
        fixture.git('commit','-qm','Fragment evidence controls')
        _,_,entries=snapshot(fixture.root)
        report,totals=observations(fixture.root,entries,{'docs/links.md'})
        links=report['docs/links.md']['links']
        self.assertEqual([(r['result'],r['fragmentStatus'],r.get('fragmentLine')) for r in links],
            [('PASS','PASS',2),('PASS','PASS',3),('PASS','PASS',4),('PASS','FAIL',None),
             ('FAIL','UNASSESSED',None),('PASS','UNASSESSED',None),('PASS','UNASSESSED',None),('PASS','PASS',1)])
        self.assertEqual([totals[k] for k in ('passedFragments','failedFragments','unresolvedFragments')],[4,1,3])
        expected=next(entry.oid for entry in entries if entry.path=='docs/target.md')
        self.assertEqual(links[0]['targetRevision'],expected)

        def reference(bodies):
            self.assertEqual(set(bodies),{'docs/links.md','docs/target.md','docs/unsupported.md'})
            return {'docs/unsupported.md':{'heading-with-inline-code'}},dict(engine='fixture')

        compared,totals=observations(fixture.root,entries,{'docs/links.md'},reference=reference)
        self.assertEqual([row['fragmentStatus'] for row in compared['docs/links.md']['links']],
                         [row['fragmentStatus'] for row in links])
        checked=compared['docs/links.md']['links'][5]
        self.assertEqual((checked['fragmentStatus'],checked['referenceFragmentStatus']),('UNASSESSED','PASS'))
        self.assertEqual(totals['referenceRenderer']['results'],{'UNASSESSED':7,'PASS':1})


if __name__=='__main__':
    unittest.main()
