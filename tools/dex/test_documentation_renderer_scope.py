"""Renderer boundary controls for exact tracked Markdown link observations."""
import unittest

import test_dex
from snapshot import git, snapshot

from documentation_observations import BACKTICK, command_references, link_destinations, observations
from pathlib import Path


class MarkdownRendererScopeTest(unittest.TestCase):

    def test_wide_exact_documentation_dependencies_invalidate_without_carried_review(self):
        from cell_review import canonical
        from cohort_packet import POLICY, PURPOSES, ROLE_PLAN, change_report, packet_for
        from cohort_populations import POLICY as POPULATION_POLICY, SEMANTIC
        from ledger import seed
        from uuid import uuid4

        fixture = test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        source = Path(__file__).resolve().parents[2]
        for name in (*POLICY, POPULATION_POLICY):
            fixture.write(name, (source/name).read_bytes())
        paths = [f"docs/inputs/anchor-{i:02d}.md" for i in range(65)]
        for name in paths:
            fixture.write(name, b"# Exact dependence\n")
        fixture.git("add", "tools", "docs")
        fixture.git("commit", "-qm", "Wide exact evidence")
        commit, tree, entries = snapshot(fixture.root)
        ledger_path = fixture.base/"wide-ledger.json"
        ledger_path.write_bytes(canonical(seed(commit, tree, entries, {e.path:str(uuid4()) for e in entries})))
        guide = "docs/README.md"
        coverage = dict(applicability="eligible", method=SEMANTIC, evidence=paths[:64],
                        denominator="One documentation behavior with multiple exact inputs.",
                        counterevidence="An independently relevant input may change.",
                        subjects={"documented-contract":dict(path=guide, contract="Check the exact documented behavior.")})
        clauses = {k:dict(applicability="undetermined", method="unestablished-population",
                          evidence=[guide], denominator="Out of scope.", counterevidence="No conclusion.") for k in PURPOSES}
        clauses["documentation-vitality"] = coverage
        plan = dict(schema=ROLE_PLAN, cohort="wide-evidence", producer="fixture-producer",
                    cells=[dict(path=guide, role="Synthetic operator guide", criticality="unreviewed", clauses=clauses)])
        packet, scope = packet_for(fixture.root, commit, ledger_path, plan)
        self.assertTrue(set(paths[:64]) <= scope["scopes"][0]["dependencies"].keys())
        for invalid in (paths, [*paths[:63], paths[0]], [*paths[:63], "missing.md"]):
            coverage["evidence"] = invalid
            with self.assertRaisesRegex(ValueError, "exact tracked regular files"):
                packet_for(fixture.root, commit, ledger_path, plan)
        fixture.write(paths[63], b"# Changed exact input\n")
        fixture.git("commit", "-qam", "Revise a wide evidence input")
        report = change_report(fixture.root, "HEAD", packet, scope)
        row, = report["rows"]
        self.assertEqual(row["changedDependencies"], [paths[63]])
        self.assertEqual((row["semanticAssessment"], report["assessmentsReused"]), ("STALE_CLOSURE_UNPROVEN", 0))

    def test_documentation_exclusion_continuity_holds_for_new_code_consumers(self):
        from cell_review import canonical, sha
        from cohort_packet import change_report

        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path='docs/README.md'
        base,_,entries=snapshot(fixture.root)
        objects={item.path:dict(oid=item.oid,mode=item.mode) for item in entries}
        row=dict(id='example',kind='dead-code',applicability='not-applicable',
                 reason='documentation-excluded-from-executable-scope',dependencies={path:objects[path]})
        packet=dict(commit=base,cells=[dict(id='example',path=path)])
        scope=dict(scopes=[row])

        def commit(name,data):
            fixture.write(name,data)
            fixture.git('add',name)
            fixture.git('commit','-qm','Applicability control')
            result=change_report(fixture.root,'HEAD',packet,scope)
            self.assertEqual(result['assessmentsReused'],0)
            return result['rows'][0]['applicabilityContinuity']

        stable=commit('docs/other.md',b'# Usage\n\n[Guide](README.md)')
        self.assertEqual(stable['state'],'UNCHANGED_EXCLUSION_PREMISES')
        self.assertEqual(stable['originalScopeFingerprint'],sha(canonical(row)))
        self.assertEqual(stable['currentApplicability'],'NON_EXECUTABLE_WITHIN_TRACKED_LITERAL_SCOPE')
        self.assertEqual(stable['recheckedPremises'],[path])
        self.assertFalse(stable['wholeAssessmentCarried'])
        consumer='tools/assemble.py'
        active=commit(consumer,b"compile_markdown('../docs/README.md')")
        self.assertEqual(active['state'],'REVIEW_REQUIRED')
        self.assertEqual(active['currentApplicability'],'REVIEW_REQUIRED')
        self.assertEqual(set(active['trackedLiteralConsumersAfter']),{consumer})
        changed=commit(path,b'# Different source')
        self.assertEqual(changed['reason'],'Markdown source or mode changed.')

    def test_changed_guide_rechecks_only_the_exact_discovery_observation(self):
        from cohort_packet import change_report

        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        guide,path='docs/index.md','docs/README.md'
        evaluators=('tools/dex/documentation_observations.py','tools/dex/markdown_fragments.py')
        for evaluator in evaluators:
            fixture.write(evaluator,(Path(__file__).resolve().parents[2]/evaluator).read_bytes())
        fixture.write(guide,b'# Index\n\n[Guide](README.md)\n')
        fixture.git('add',guide,*evaluators)
        fixture.git('commit','-qm','Tracked discovery')
        base,_,entries=snapshot(fixture.root)
        objects={entry.path:dict(oid=entry.oid,mode=entry.mode) for entry in entries}
        unit='documentation-entry-1'
        clause=dict(subjects={unit:dict(path=guide)},observations={unit:dict(result='PASS')})
        row=dict(id='doc',kind='categorization',applicability='eligible',dependencies={p:objects[p] for p in (guide,path,*evaluators)})
        packet=dict(commit=base,cells=[dict(id='doc',path=path,clauses={'categorization':clause})])

        def revise(name,body):
            fixture.write(name,body)
            fixture.git('add',name)
            fixture.git('commit','-qm','Discovery control')
            report=change_report(fixture.root,'HEAD',packet,dict(scopes=[row]))
            self.assertEqual(report['assessmentsReused'],0)
            return report['rows'][0]

        stable=revise(guide,b'# Index\n\nNew text.\n\n[Guide](README.md)\n')
        self.assertEqual(stable['changedDependencies'],[guide])
        self.assertEqual(stable['semanticAssessment'],'STALE_CLOSURE_UNPROVEN')
        proof=stable['trackedMarkdownLinkContinuity'][0]
        self.assertEqual((proof['state'],proof['currentLines']),('LINK_RECONFIRMED',[5]))
        self.assertFalse(proof['wholeAssessmentCarried'])
        unpinned=dict(row,dependencies={p:objects[p] for p in (guide,path)})
        report=change_report(fixture.root,'HEAD',packet,dict(scopes=[unpinned]))
        self.assertEqual(report['rows'][0]['trackedMarkdownLinkContinuity'][0]['state'],'RECHECK_REQUIRED')
        missing=revise(guide,b'# Index\n\n~~~text\n[Example](README.md)\n~~~\n')
        self.assertEqual(missing['trackedMarkdownLinkContinuity'][0]['state'],'RECHECK_REQUIRED')
        changed=revise(path,b'# Changed target\n')
        self.assertNotIn('trackedMarkdownLinkContinuity',changed)

        evaluator=evaluators[1]
        # Restore the exact original target and alter both a guide and its parser dependency.
        fixture.write(path,git(fixture.root,'cat-file','blob',objects[path]['oid']))
        fixture.write(guide,b'# Revised index\n\n[Guide](README.md)\n')
        fixture.git('add',path,guide)
        changed_method=revise(evaluator,b'# Changed fragment evaluator\n')
        proof=changed_method['trackedMarkdownLinkContinuity'][0]
        self.assertEqual(proof['state'],'RECHECK_REQUIRED')
        self.assertEqual(proof['changedOrUnverifiedEvaluators'],[evaluator])
        self.assertEqual(proof['currentLines'],[])
        self.assertFalse(proof['wholeAssessmentCarried'])

    def test_data_exclusion_requires_exact_declaration_and_consumers(self):
        from cell_review_policy import ROUTE_DATA_EXCLUSION, ROUTE_DATA_PATH, ROUTE_DATA_PINS, excludes_executable_scope

        exact={p:dict(mode='100644',oid=oid) for p,oid in ROUTE_DATA_PINS.items()}
        def supported(path=ROUTE_DATA_PATH, objects=exact):
            return excludes_executable_scope(path,'100644',ROUTE_DATA_EXCLUSION,objects)

        self.assertTrue(supported())
        self.assertFalse(supported('another.json'))
        for path in exact:
            self.assertFalse(supported(objects={k:v for k,v in exact.items() if k!=path}))
            self.assertFalse(supported(objects=dict(exact,**{path:dict(mode='100644',oid='0'*40)})))

    def test_route_applicability_uses_correlated_exact_versions(self):
        from cell_review_policy import ROUTE_DATA_EXCLUSION, ROUTE_DATA_PATH, ROUTE_DATA_PINS, excludes_executable_scope
        from invalidation import registered_route_continuity

        resolver='tools/fixtures/storage/eveos_storage_fixture_inputs.py'
        server='tools/fixtures/storage/server.py'
        old={p:dict(mode='100644',oid=oid) for p,oid in ROUTE_DATA_PINS.items()}
        new={**old, ROUTE_DATA_PATH:dict(mode='100644',oid='d7bee60b9800eec7c7077a5252f1869055cb1f8c'),
             resolver:dict(mode='100644',oid='35a9c5ec23439da2c46e338203dec7b20291fa56')}
        def applicable(objects,path=ROUTE_DATA_PATH):
            return excludes_executable_scope(path,'100644',ROUTE_DATA_EXCLUSION,objects)
        self.assertTrue(applicable(old))
        self.assertTrue(applicable(new))
        for path in (ROUTE_DATA_PATH,resolver):
            self.assertFalse(applicable({**old,path:new[path]}))
        self.assertFalse(applicable({**new,server:dict(mode='100644',oid='0'*40)}))
        self.assertFalse(applicable(new,'js/modules/features/data-transfer/data-transfer.shared.restore.js'))
        policy={'tools/dex/cell_review_policy.py':dict(mode='100644',oid='a'*40)}
        continuity=registered_route_continuity(ROUTE_DATA_PATH,{**old,**policy},{**new,**policy})
        self.assertEqual((continuity['state'],continuity['wholeAssessmentCarried']),('REVIEW_REQUIRED',False))

    def test_route_continuity_checks_only_the_reviewed_premises_not_whole_closure(self):
        from cell_review_policy import ROUTE_DATA_PATH, ROUTE_DATA_PINS
        from invalidation import registered_route_continuity

        rule='tools/dex/cell_review_policy.py'
        prior={p:dict(mode='100644',oid=oid) for p,oid in ROUTE_DATA_PINS.items()}
        prior[rule]=dict(mode='100644',oid='a'*40)
        retained=registered_route_continuity(ROUTE_DATA_PATH,prior,dict(prior,unrelated={}))
        self.assertEqual(retained['state'],'UNCHANGED_EXCLUSION_PREMISES')
        self.assertFalse(retained['wholeAssessmentCarried'])
        for path in prior:
            with self.subTest(path=path):
                target={key:obj for key,obj in prior.items() if key!=path}
                result=registered_route_continuity(ROUTE_DATA_PATH,prior,target)
                self.assertEqual(result['state'],'REVIEW_REQUIRED')
                self.assertEqual(result['changedPremises'],[path])
                self.assertFalse(result['wholeAssessmentCarried'])

    def test_cli_references_preserve_unknown_options_and_ignore_inert_examples(self):
        tick=BACKTICK
        path='tools/fixture.py'
        lines=[f'Use {tick}python -B {path} --valid --stale{tick}.',
               '<!-- '+f'{tick}python {path} --ignored{tick}'+' -->','',
               f'{tick}python {path} --valid && unrelated{tick}']
        result=command_references(lines,{path:{'mode':'100644'}},
                                  lambda _: "import argparse\np=argparse.ArgumentParser()\np.add_argument('-v','--valid')\np.parse_args()")
        self.assertEqual(result,[dict(path=path,line=1,options=['--stale','--valid'],
                                      observed=['--valid'],absent=['--stale'],unconfirmed=[])])

    def test_cli_option_evidence_respects_literal_argv_boundaries(self):
        path='tools/fixture.py'
        source=("import argparse\np=argparse.ArgumentParser()\n"
                "p.add_argument('--label')\np.add_argument('rest',nargs='*')\np.parse_args()")
        examples = [
            ('--label "review --draft file"', ['--label'], [], []), ('--label="review --draft file"', ['--label'], [], []),
            ('--label="--draft"', ['--label'], [], []),
            ('"--draft"', [], ['--draft'], []),
            ('--label "--draft"', ['--label'], ['--draft'], []),
            ('--label keep -- --draft', ['--label'], [], []),
            ('"--" --draft', [], [], []),
            ('--label keep --draft', ['--label'], ['--draft'], []), ('--lab keep', [], [], ['--lab']),
            ('--label "unfinished --draft', [], [], ['--draft','--label']), ('--label $VALUE --draft', [], [], ['--draft','--label']),
        ]
        for args, observed, absent, unknown in examples:
            with self.subTest(args=args):
                rows=command_references([f'python {path} {args}'],{path:{'mode':'100644'}},lambda _: source)
                if not (observed or absent or unknown):
                    self.assertEqual(rows,[])
                    continue
                row,=rows
                self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),(observed,absent,unknown))

    def test_cli_references_read_shell_examples_without_treating_all_fences_as_commands(self):
        path='tools/fixture.py'
        lines=['~~~powershell',f'python -B {path} --valid','~~~','~~~text',
               f'python {path} --unrelated','~~~']
        hits=command_references(lines,{path:{'mode':'100644'}},lambda _: "parser.add_argument('--valid')")
        self.assertEqual(hits,[dict(path=path,line=2,options=['--valid'],observed=[],absent=[],unconfirmed=['--valid'])])

    def test_cli_option_ownership_is_bound_to_the_parser_that_consumes_the_command(self):
        path='tools/fixture.py'
        prefixes="import argparse\np=argparse.ArgumentParser()\nother=argparse.ArgumentParser()\n"
        sources=[
            (prefixes+"other.add_argument('--flag')\np.parse_args()", [], ['--flag'], []),
            (prefixes+"p.add_argument('--flag')\np.parse_args()", ['--flag'], [], []),
            (prefixes+"install(p)\np.parse_args()", [], [], ['--flag']),
            (prefixes+"p=other\nother.add_argument('--flag')\np.parse_args()", [], [], ['--flag']),
        ]
        for source,observed,absent,unknown in sources:
            with self.subTest(source=source):
                row,=command_references([f'python {path} --flag'],{path:{'mode':'100644'}},lambda _: source)
                self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),(observed,absent,unknown))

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
        code = f'{tick}<!-- [demo](<example y.md>){tick} then [visible](docs/visible.md)'
        self.assertEqual(list(link_destinations([code])),[(1,'docs/visible.md')])
        code = code.replace('<!-- ', '')
        self.assertEqual(list(link_destinations([code])),[(1,'docs/visible.md')])

    def test_inline_comment_contents_are_never_counted_as_sources(self):
        for prefix in ('A paragraph', f'Inline {BACKTICK}code{BACKTICK}', f'{BACKTICK}<!--{BACKTICK} literal'):
            with self.subTest(prefix=prefix):
                lines = [f'{prefix} <!-- {BACKTICK} before a link', '[hidden comment link](wrong.md)', '~~~sh',
                         'npm run verify', '~~~', '-->', '', 'Inline <!-- [hidden](wrong.md) --> closes here',
                         '[tracked root](/docs/live.md) [network path](//example.invalid/fake.md)']
                self.assertEqual(list(link_destinations(lines)),[(9,'/docs/live.md')])
                self.assertEqual(command_references(lines,{},lambda _: '',document='README.md'),[])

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
    def test_scorecard_keeps_native_and_reference_counts_separate(self):
        import json
        import sys
        from unittest.mock import patch
        import uuid
        from cell_review import canonical
        from ledger import seed
        from scorecard import SIZE_POLICY, run

        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.write('docs/usage.md',b'# Usage\n\n[Jump](#usage)\n')
        fixture.write(SIZE_POLICY,(Path(__file__).resolve().parents[2]/SIZE_POLICY).read_bytes())
        fixture.git('add','docs/usage.md',SIZE_POLICY)
        fixture.git('commit','-qm','Reference scorecard control')
        commit,tree,entries=snapshot(fixture.root)
        ledger=fixture.base/'ledger.json'
        ledger.write_bytes(canonical(seed(commit,tree,entries,{row.path:str(uuid.uuid4()) for row in entries})))
        output=fixture.base/'report'

        def renderer(bodies):
            self.assertEqual(bodies['docs/usage.md'],'# Usage\n\n[Jump](#usage)')
            return {'docs/usage.md':{'usage'}},{'docs/usage.md':['#usage']},dict(engine='fixture')

        with patch('markdown_renderer.bind_reference',return_value=renderer) as binding:
            report=run(fixture.root,commit,ledger,output,markdown_reference_pwsh=sys.executable)
            binding.assert_called_once()
        self.assertEqual(report['completeCells'],0)
        rows=[json.loads(line) for line in (output/'cell-scorecard.jsonl').read_bytes().splitlines()]
        row=next(row for row in rows if row['path']=='docs/usage.md')
        evidence=row['clauses']['documentation-vitality']['reproducibleObservation']
        self.assertEqual((evidence['fragments'],evidence['referenceFragments']),({'PASS':1},{'PASS':1}))
        self.assertEqual(evidence['renderedFileLinks'],{'PASS':1})

    def test_reference_anchors_include_browsable_ids_and_exclude_inert_markup(self):
        from markdown_renderer import RenderedAnchors, checked_reference

        html = ('<h2 id="heading">Heading</h2><span id="custom">Text</span><a name="old"></a>'
                '<template id="wrapper"><a id="inert"></a><template><p id="nested"></p></template></template>'
                '<textarea id="editor"><a id="raw" href="missing.md"></a></textarea>'
                '<noscript><a id="noscript" href="also-missing.md"></a></noscript><a href="valid.md"></a>'
                '<pre>&lt;span id="literal"&gt;</pre><!--<i id="comment"></i>--><p id="after"></p>')
        parsed = RenderedAnchors(html)
        rendered = {'target.md': parsed.names}
        self.assertEqual(parsed.links,['valid.md'])
        self.assertEqual(rendered['target.md'],{'heading','custom','old','wrapper','editor','after'})
        self.assertEqual([checked_reference(fragment,'target.md',rendered) for fragment in
                          ('%63ustom','inert','%Q0')],['PASS','FAIL','UNASSESSED'])

    def test_tracked_targets_keep_file_and_anchor_results_separate(self):
        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.write('docs/target.md',('''# Start
# Start
# Θ
<a name="stable-id"></a>

~~~
# Hidden
~~~
''').encode('utf8'))
        fixture.write('docs/unsupported.md',b'# Heading with `inline code`\n')
        fixture.write('docs/spaced target.md',b'# Encoded destination\n')
        fixture.write('docs/links.md',b'''# Current
[known](target.md#start-1)
[unicode](target.md#%CE%B8)
[named](target.md#stable-id)
[not rendered](target.md#hidden)
[missing file](absent.md#missing)
[unsupported heading](unsupported.md#heading-with-inline-code)
[bad encoded value](target.md#%FF)
[local](#current)
[encoded][spaced]
[unmeasured separator](fake%2Ftarget.md)

[spaced]: spaced%20target.md#encoded-destination
''')
        fixture.git('add','docs')
        fixture.git('commit','-qm','Fragment evidence controls')
        _,_,entries=snapshot(fixture.root)
        report,totals=observations(fixture.root,entries,{'docs/links.md'})
        links=report['docs/links.md']['links']
        self.assertEqual([(r['result'],r['fragmentStatus'],r.get('fragmentLine')) for r in links],
            [('PASS','PASS',2),('PASS','PASS',3),('PASS','PASS',4),('PASS','FAIL',None),
             ('FAIL','UNASSESSED',None),('PASS','UNASSESSED',None),('PASS','UNASSESSED',None),('PASS','PASS',1),
             ('PASS','PASS',1)])
        self.assertEqual([totals[k] for k in ('passedFragments','failedFragments','unresolvedFragments')],[5,1,3])
        expected=next(entry.oid for entry in entries if entry.path=='docs/target.md')
        self.assertEqual(links[0]['targetRevision'],expected)
        self.assertEqual(links[-1]['destination'],'docs/spaced target.md')

        def reference(bodies):
            self.assertTrue({'docs/links.md','docs/target.md','docs/unsupported.md','docs/spaced target.md'}<=bodies.keys())
            hrefs=['unsupported.md#heading-with-inline-code','missing.md','spaced%20target.md',
                   'other%2Ftarget.md','../..%2Fignore.md','https://example.invalid/remote.md']
            return {'docs/unsupported.md':{'heading-with-inline-code'}},{'docs/links.md':hrefs},dict(engine='fixture')

        compared,totals=observations(fixture.root,entries,{'docs/links.md'},reference=reference)
        self.assertEqual([row['fragmentStatus'] for row in compared['docs/links.md']['links']],
                         [row['fragmentStatus'] for row in links])
        checked=compared['docs/links.md']['links'][5]
        self.assertEqual((checked['fragmentStatus'],checked['referenceFragmentStatus']),('UNASSESSED','PASS'))
        self.assertEqual(totals['referenceRenderer']['results'],{'UNASSESSED':8,'PASS':1})
        rendered=compared['docs/links.md']['referenceLinks']
        self.assertEqual([(link['destination'],link['result']) for link in rendered],
                         [('docs/unsupported.md','PASS'),('docs/missing.md','FAIL'),('docs/spaced target.md','PASS')])
        self.assertEqual(rendered[0]['fragmentStatus'],'PASS')


if __name__=='__main__':
    unittest.main()
