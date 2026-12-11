"""Focused offline admission-preview contracts, using real isolated Git indexes."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import uuid
from unittest.mock import patch
from collections import defaultdict
from workbench import bundle, indexed, sha, RECEIPTS
from index_admission import index_delta, plan_delta, preview_current
from identity import NAMESPACE

A='00000000-0000-4000-8000-000000000001'
B='00000000-0000-4000-8000-000000000002'
OID='a'*40


class BrowserOutcomeTests(unittest.TestCase):
    def test_assessed_and_running_evaluator_are_separately_bound(self):
        from browser_execution_evidence import POLICY, fixture_intake_identity
        from cohort_populations import POLICY as POPULATIONS, ROUTE_POLICY
        from snapshot import git
        source=Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory)
            for args in [('init','--template='),('config','user.name','Fixture'),
                         ('config','user.email','fixture@example.invalid'),('config','commit.gpgsign','false')]:
                git(repo,*args)
            for path in (POLICY,POPULATIONS,ROUTE_POLICY,'tools/dex/scorecard.py'):
                dst=repo/path
                dst.parent.mkdir(parents=True,exist_ok=True)
                dst.write_bytes((source/path).read_bytes())
            git(repo,'add','.')
            git(repo,'commit','-qm','Exact evaluator snapshot')
            self.assertEqual(fixture_intake_identity(repo,'HEAD')['scope'],'SNAPSHOT_EXACT_INTERPRETATION')
            adapter=repo/POLICY
            adapter.write_bytes(b'# Different assessed evaluator\n'+adapter.read_bytes())
            git(repo,'commit','-qam','Different assessed adapter')
            outcome=fixture_intake_identity(repo,'HEAD')
            self.assertEqual(outcome['scope'],'CROSS_REVISION_INTERPRETATION_ONLY')
            self.assertTrue(outcome['evaluators'][ROUTE_POLICY]['matchesAssessedSnapshot'])
            self.assertFalse(outcome['evaluators'][POLICY]['matchesAssessedSnapshot'])
            self.assertEqual(outcome['evaluators'][POLICY]['runningSha256'],
                             sha((source/POLICY).read_bytes().replace(b'\r\n',b'\n')))
            self.assertEqual(outcome['evaluators'][POLICY]['assessedObject']['oid'],
                             git(repo,'rev-parse','HEAD:'+POLICY).decode().strip())

    def test_phase_names_preserve_repeated_cases_without_cross_phase_credit(self):
        from browser_execution_evidence import named_outcomes
        from cell_review import canonical
        def outcome(*names):
            return dict(status='QUALIFIED',rows=[{'name':name,'pass':True} for name in names])
        report=dict(lane='store',pageErrors=[],**outcome('save'),
                    reload=outcome('pending'),secondTab=outcome('pending'))
        parsed=named_outcomes(canonical(report),'store',['save'],3)
        self.assertEqual(parsed['phases'],dict(main=['save'],reload=['pending'],secondTab=['pending']))
        for invalid in (dict(report,lane='other'),dict(report,rows=outcome('wrong')['rows']),
                        dict(report,secondTab=outcome('pending','pending')),
                        dict(report,reload=dict(status='QUALIFIED',rows=[{'name':'pending','pass':False}]))):
            with self.assertRaises(ValueError):
                named_outcomes(canonical(invalid),'store',['save'],3)
        native=dict(lane='selection-native',pageErrors=[],**outcome('warm'),reload=outcome('restart'))
        self.assertEqual(named_outcomes(canonical(native),'selection-native',['warm','restart'],2)['phases'],
                         dict(main=['warm'],reload=['restart']))



def model():
    nodes=[dict(id=i,path=p,oid=OID,mode='100644',category='source-candidate',subsystem='root',coverage='candidate-analysis',flags=[]) for i,p in [(A,'a.py'),(B,'b.py')]]
    group=dict(kind='name-overlap-candidate',key=sha(b'sharedcapability'),ids=[A])
    graph=dict(schema='eveos.dex.awareness.v1',tree='original',analyzerIdentity='same',nodes=nodes,
               edges=[dict(source=B,target=A,kind='python-import-candidate')],groups=[group])
    return SimpleNamespace(graph=graph)


def delta(status='M',path='a.py',mode='100644'):
    return {path:dict(status=status,oldMode='000000' if status=='A' else '100644',newMode='000000' if status=='D' else mode,
                      oldOid='0'*40 if status=='A' else OID,newOid='0'*40 if status=='D' else 'b'*40)}


def simulate(d, data=b'def sharedcapability():\n    return 1\n'):
    return plan_delta(model(),d,lambda _:data,lambda _:len(data))


class Contracts(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('dex.py')), *args],
                              capture_output=True, text=True, timeout=30)
    def test_cli_registered_commands(self):
        for name, options in {'inventory':['--repo','--out'], 'query':['--registry'],
                              'status':['--repo','--diagnostics'], 'cell':['--key'],
                              'search':['--term','--limit'], 'plan-index':['--repo','--diagnostics']}.items():
            with self.subTest(command=name):
                r=self.cli(name,'--help'); self.assertEqual(r.returncode,0,r.stderr)
                for option in options: self.assertIn(option,r.stdout)
    def test_cli_required_options(self):
        for name in ('status','cell','search','plan-index'):
            with self.subTest(command=name):
                r=self.cli(name); self.assertEqual(r.returncode,2,r.stderr)
                self.assertIn('--repo',r.stderr); self.assertIn('--diagnostics',r.stderr)
                self.assertNotIn('invalid choice',r.stderr)
    def test_cli_dispatch_missing_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            for name, extra in [('status',[]),('cell',['--key',A]),('search',['--term','cache']),('plan-index',[])]:
                with self.subTest(command=name):
                    r=self.cli(name,'--repo',d,'--diagnostics',d,*extra)
                    self.assertEqual(r.returncode,1,r.stderr)
                    self.assertIn('Missing receipt:',r.stderr)
    def test_cli_plan_index_enforces_input_route(self):
        with tempfile.TemporaryDirectory() as d:
            base=('plan-index','--repo',d)
            for auxiliary in [('--ledger',d),('--scorecard-sha256','0'*64)]:
                with self.subTest(auxiliary=auxiliary[0]):
                    r=self.cli(*base,'--diagnostics',d,*auxiliary)
                    self.assertEqual(r.returncode,2,r.stderr)
                    self.assertIn('Historical staged preview does not accept',r.stderr)
                    r=self.cli(*base,'--scorecard',d,*auxiliary)
                    self.assertEqual(r.returncode,2,r.stderr)
                    self.assertIn('Current staged preview requires',r.stderr)

    def test_cli_legacy_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'repo'; root.mkdir(); out=Path(d)/'inventory'
            def git(*a):
                return subprocess.check_output(['git','-C',str(root),'-c','core.autocrlf=false',
                                                '-c','commit.gpgsign=false',*a],stderr=subprocess.STDOUT)
            git('init','--template=');git('config','user.name','DEX Fixture');git('config','user.email','fixture@example.invalid')
            (root/'a.py').write_bytes(b'print(1)\n');git('add','a.py');git('commit','-m','fixture')
            r=self.cli('inventory','--repo',str(root),'--out',str(out));self.assertEqual(r.returncode,0,r.stderr)
            r=self.cli('query','--registry',str(out/'registry.sqlite3'),'--term','a.py');self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual([x['path'] for x in json.loads(r.stdout)],['a.py'])
    def test_no_change(self):
        p=simulate({});self.assertEqual(p['affectedCandidateCount'],0);self.assertEqual(p['qualification'],'NOT_QUALIFIED')
    def test_revision_preserves_id(self):
        p=simulate(delta());self.assertEqual(p['events'][0]['id'],A);self.assertIn(B,{r['id'] for r in p['affectedCandidates']})
    def test_birth_discovers_overlap_without_import(self):
        p=simulate(delta('A','new.py'));self.assertIn(A,{r['id'] for r in p['affectedCandidates']});self.assertNotIn(p['events'][0]['id'],(A,B))
    def test_birth_is_deterministic_draft(self):
        d=delta('A','new.py');self.assertEqual(simulate(d),simulate(d));self.assertEqual(simulate(d)['identityIssuance'],'DRAFT_NOT_ISSUED')
    def test_retirement_not_issued(self):
        p=simulate(delta('D'));self.assertEqual(p['events'][0]['kind'],'retirement-proposal');self.assertEqual(p['candidateCells'],1)
    def test_ambiguous_move(self):
        p=simulate({**delta('D'),**delta('A','new.py')});self.assertTrue(any('lineage' in b for b in p['additionalBlockers']))
    def test_marker_conflict(self):
        p=simulate(delta('A','new.py'),('# @dex-id: '+A+'\n').encode());self.assertTrue(any('identity' in b for b in p['additionalBlockers']))
    def test_sensitive_metadata(self):
        p=plan_delta(model(),delta('A','private.key'),lambda _:self.fail('read secret'),lambda _:30);self.assertEqual(p['bytesRead'],0)
    def test_invalid_base_object(self):
        d=delta();d['a.py']['oldOid']='c'*40
        with self.assertRaises(ValueError):simulate(d)
    def test_mode_change(self):
        p=simulate(delta('T',mode='120000'));self.assertTrue(any('mode change' in b for b in p['additionalBlockers']))
    def test_duplicate_rows(self):
        with self.assertRaises(ValueError):indexed([{'id':A},{'id':A}])
    def test_bad_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/RECEIPTS['ledger'][0]).write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):bundle(p,'ledger','ledger')
    def test_exact_index_not_worktree_or_intent_to_add(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            def run(*a):return subprocess.check_output(['git','-C',d,'-c','core.autocrlf=false','-c','commit.gpgsign=false',*a],stderr=subprocess.STDOUT)
            run('init');run('config','user.name','DEX Fixture');run('config','user.email','fixture@example.invalid')
            (p/'a.py').write_bytes(b'a=1\n');run('add','a.py');run('commit','-m','fixture');base=run('rev-parse','HEAD').decode().strip()
            (p/'a.py').write_bytes(b'a=2\n');run('add','a.py');oid=run('rev-parse',':a.py').decode().strip()
            (p/'a.py').write_bytes(b'a=3\n');(p/'new.py').write_bytes(b'b=1\n');run('add','-N','new.py')
            r=index_delta(p,base);self.assertEqual(set(r),{'a.py'});self.assertEqual(r['a.py']['newOid'],oid)
            self.assertEqual(run('show',':a.py'),b'a=2\n')

    def test_staged_birth_rechecks_only_newly_resolved_historical_literal_consumer(self):
        from awareness import build_graph
        from index_admission import preview_index
        from ledger import seed
        from snapshot import snapshot
        from test_dex import GenesisContract

        fixture=GenesisContract()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        consumer,control,destination=('literal/consumer.js','literal/control.js','literal/workers/adapter.cjs')
        fixture.write(consumer,b'require("./workers/adapter");\n')
        fixture.write(control,b'require("./other/future");\n')
        fixture.git('add',consumer,control)
        fixture.git('commit','-qm','Unresolved literal consumers')
        base,tree,entries=snapshot(fixture.root)
        ids={e.path:str(uuid.uuid5(uuid.NAMESPACE_URL,e.path)) for e in entries}
        graph=build_graph(fixture.root,base,seed(base,tree,entries,ids),None)
        old={n['path']:n for n in graph['nodes']}
        self.assertTrue(all('unresolved-relative-reference' in old[p]['flags'] for p in (consumer,control)))
        self.assertFalse(any(e['source']==ids[consumer] for e in graph['edges']))
        fixture.write(destination,b'module.exports = value => value;\n')
        fixture.git('add',destination)
        fixture.write(consumer,b'// Unstaged change cannot substitute for the exact Git input.\n')

        view=SimpleNamespace(graph=graph)
        result=preview_index(fixture.root,view,base,tree)
        candidates={r['path']:r for r in result['affectedCandidates']}
        self.assertEqual(set(candidates),{consumer,destination})
        self.assertIn('dependent:js-module-candidate',candidates[consumer]['reasons'])
        self.assertEqual(result['stagedChanges'],1)
        self.assertEqual(result['historicalLiteralBirthRecheck'],dict(eligible=2,rechecked=2,incomplete=False))
        self.assertEqual(result['identityIssuance'],'DRAFT_NOT_ISSUED')
        self.assertEqual(result['qualification'],'NOT_QUALIFIED')
        with patch('index_admission.HISTORICAL_LITERAL_SOURCE_LIMIT',0):
            capped=preview_index(fixture.root,view,base,tree)
        self.assertEqual(capped['historicalLiteralBirthRecheck'],dict(eligible=2,rechecked=0,incomplete=True))
        self.assertEqual({r['path'] for r in capped['affectedCandidates']},{destination})

    def test_staged_preview_checks_scorecard_rows_against_exact_ledger(self):
        from advisory_query import View
        from awareness import build_graph
        from cell_review import canonical
        from interconnectivity import build as build_contexts
        from ledger import seed
        from snapshot import git,snapshot
        with tempfile.TemporaryDirectory() as d:
            home=Path(d).resolve();repo=home/'case';repo.mkdir()
            for args in [('init','--template='),('config','user.name','Fixture'),
                         ('config','user.email','fixture@example.invalid'),('config','commit.gpgsign','false')]:
                git(repo,*args)
            file=repo/'unit.py';file.write_bytes(b'value = 1\n')
            git(repo,'add','unit.py');git(repo,'commit','-qm','Baseline')
            commit,tree,entries=snapshot(repo)
            draft=seed(commit,tree,entries,{'unit.py':A})
            ledger=home/'ledger.json';ledger.write_bytes(canonical(draft))
            graph=build_graph(repo,commit,draft,None)
            baseline=dict(id=A,path='unit.py',revision=entries[0].oid,mode=entries[0].mode)
            score=home/'score';score.mkdir()
            def scorecard(row, graph_raw=None, **overrides):
                outputs={'graph.json':graph_raw if graph_raw is not None else canonical(graph),'contexts.json':canonical(build_contexts(graph)),
                         'advisory-candidates.json':canonical({'groups':[]}),
                         'cell-scorecard.jsonl':row if isinstance(row,bytes) else canonical(row)}
                outputs.update(overrides)
                for name,raw in outputs.items():(score/name).write_bytes(raw)
                summary=canonical(dict(commit=commit,tree=tree,ledgerSha256=sha(ledger.read_bytes()),
                    activeCells=1,advisory=dict(schema='eveos.dex.advisory.v1'),
                    artifactHashes={name:sha(raw) for name,raw in outputs.items()}))
                (score/'summary.json').write_bytes(summary)
                return sha(summary)
            file.write_bytes(b'value = 2\n');git(repo,'add','unit.py')
            original=git(repo,'diff','--cached','--raw','--no-abbrev')
            report=preview_current(repo,score,scorecard(baseline),ledger)
            self.assertEqual(report['events'],[dict(path='unit.py',id=A,kind='revision-proposal')])
            for field,value in [('revision','f'*40),('mode','100755'),('path','peer.py'),('id',B)]:
                with self.subTest(field=field), self.assertRaisesRegex(ValueError,
                        'foreign cell' if field=='id' else 'scorecard rows'):
                    preview_current(repo,score,scorecard({**baseline,field:value}),ledger)
            exact=canonical(baseline)
            duplicate_key=exact.replace(b'{',b'{"revision":"stale",',1)
            for name,raw in [('repeat',exact+exact),
                             ('shadow',canonical({**baseline,'revision':'f'*40})+exact),
                             ('duplicate-field',duplicate_key)]:
                with self.subTest(ambiguity=name), self.assertRaisesRegex(ValueError,'scorecard census|Duplicate'):
                    preview_current(repo,score,scorecard(raw),ledger)
            shadow_graph=canonical(graph).replace(b'{',b'{"nodes":[],',1)
            with self.assertRaisesRegex(ValueError,'Duplicate'):
                preview_current(repo,score,scorecard(baseline,shadow_graph),ledger)
            duplicate_node=canonical(dict(graph,nodes=graph['nodes']*2))
            with self.subTest(artifact='graph.json'), self.assertRaisesRegex(ValueError,'Duplicate graph identity'):
                View(repo,'HEAD',score,scorecard(baseline,duplicate_node))
            for artifact,key,payload in [('contexts.json',b'contexts',build_contexts(graph)),
                                         ('advisory-candidates.json',b'groups',{'groups':[]})]:
                ambiguous=canonical(payload).replace(b'{',b'{"'+key+b'":[],',1)
                with self.subTest(artifact=artifact), self.assertRaisesRegex(ValueError,'Duplicate'):
                    View(repo,'HEAD',score,scorecard(baseline,**{artifact:ambiguous}))
            context=build_contexts(graph)
            foreign_member=dict(context,memberships=[dict(context['memberships'][0],cell='foreign-cell')])
            for bad,issue in ((dict(context,commit='f'*40),'context snapshot differs'),
                              (dict(context,tree='f'*40),'context snapshot differs'),
                              (foreign_member,'context membership references a foreign cell')):
                with self.subTest(issue=issue), self.assertRaisesRegex(ValueError,issue):
                    View(repo,'HEAD',score,scorecard(baseline,**{'contexts.json':canonical(bad)}))
            self.assertEqual(git(repo,'diff','--cached','--raw','--no-abbrev'),original)

    def test_staged_preview_uses_current_pinned_advisory_view(self):
        from advisory import METHODS
        from cell_review import canonical
        from ledger import seed
        from scorecard import SIZE_POLICY, run
        from snapshot import git, snapshot
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            repo=root/'fixture'
            repo.mkdir()
            for command in [('init','--template='),('config','user.name','Fixture'),
                            ('config','user.email','fixture@example.invalid'),('config','commit.gpgsign','false')]:
                git(repo,*command)
            source=Path(__file__).resolve().parents[2]
            from browser_execution_evidence import POLICY as BROWSER_READER
            from cohort_populations import POLICY as POPULATIONS, ROUTE_POLICY
            for name in (SIZE_POLICY,BROWSER_READER,POPULATIONS,ROUTE_POLICY,'tools/dex/scorecard.py',
                         *('tools/dex/'+name for name in METHODS)):
                path=repo/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes((source/name).read_bytes())
            implementation = b'def total(values):\n    result = 0\n    for value in values:\n        if value > 0:\n            result += value * 2\n        else:\n            result -= value\n    return result\n'
            (repo/'peer_a.py').write_bytes(implementation)
            (repo/'peer_b.py').write_bytes(b'# offset\n'+implementation)
            (repo/'contrast.py').write_bytes(implementation.replace(b'* 2',b'* 3'))
            (repo/'optional_worker.py').write_bytes(b'def run():\n    return "configured worker"\n')
            (repo/'dispatcher.py').write_bytes(
                b'import importlib\nimport os\n\ndef dispatch():\n'
                b'    return importlib.import_module(os.environ["ACTIVE_WORKER"]).run()\n')
            cell=repo/'example.py'
            cell.write_bytes(b'x=1\n')
            (repo/'guide.md').write_bytes(b'[source](example.py)\n')
            writer,consumer,unrelated='signal-writers/writer.js','signal-readers/consumer.js','unrelated.js'
            support='signal-support/helper.js'
            for path in (writer,consumer,support):
                (repo/path).parent.mkdir()
            (repo/writer).write_bytes(b'window.completed = true;\n')
            (repo/consumer).write_bytes(b'import "../signal-support/helper.js"; if (window.completed === true) resume();\n')
            (repo/support).write_bytes(b'export const support = 1;\n')
            (repo/unrelated).write_bytes(b'const hint = "window.completed === true";\n')
            (repo/'route-old.js').write_bytes(b"Old.open = function (x) { if (window.New && typeof New.open === 'function') "
                                                 b"return New.open(x); return []; };")
            (repo/'route-new.js').write_bytes(b'New.open = x => calculate(x);')
            catalog=canonical(dict(fixtures=[
                dict(id='owned-browser',adapter='browser',lane='sample',expected=2),
                dict(id='owned-crash',adapter='crash',expected=1)]))
            (repo/'tools/fixtures').mkdir(exist_ok=True)
            (repo/'tools/fixtures/catalog.json').write_bytes(catalog)
            contracts=repo/'tools/fixtures/storage/browser-contracts.json'
            contracts.parent.mkdir(exist_ok=True)
            contracts.write_bytes(canonical({'sample':['one','two']}))
            git(repo,'add','.')
            git(repo,'commit','-qm','Pinned exact inventory')
            commit,tree,entries=snapshot(repo)
            ids={row.path:str(uuid.uuid4()) for row in entries}
            ledger=root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit,tree,entries,ids)))
            scorecard=root/'card'
            fixture=root/'fixture-receipt.json'
            detail=root/'owned-browser'/'sample-browser.json'
            detail.parent.mkdir()
            report_bytes=canonical(dict(lane='sample',status='QUALIFIED',pageErrors=[],rows=[
                {'name':'one','pass':True},{'name':'two','pass':True}]))
            detail.write_bytes(report_bytes)
            binding=dict(sha256='1'*64,closure='DIRECT_INPUTS_ONLY',entries=[dict(path='example.py')])
            captured=canonical(dict(schema=1,status='PASS',sourceUnchanged=True,source=dict(commit=commit,tree=tree),
                catalogSha256=sha(catalog),results={
                    'owned-browser':dict(status='PASS',observations=2,directInputs=binding,
                                         browserReportSha256=sha(report_bytes),environment={
                        key:'synthetic runtime' for key in ('python','platform','node','playwright','chromium')}),
                    'owned-crash':dict(status='PASS',observations=1)}))
            fixture.write_bytes(captured)
            sys.path.insert(0,str(source/'tools/fixtures/storage'))
            try:
                with patch('eveos_storage_fixture_inputs.bind_browser_inputs',return_value=binding):
                    report=run(repo,commit,ledger,scorecard,advisory=True,parser=Path(os.environ['DEX_TEST_PARSER']),
                               fixture_binding=(fixture,sha(captured)))
                    detail.write_bytes(b'changed named outcomes')
                    from scorecard import fixture_observations
                    with self.assertRaisesRegex(ValueError,'Browser detail report pin mismatch'):
                        fixture_observations(repo,dict(commit=commit,tree=tree),(fixture,sha(captured)))
                    detail.unlink()
                    rows,_=fixture_observations(repo,dict(commit=commit,tree=tree),(fixture,sha(captured)))
                    self.assertEqual(rows['example.py'][0]['browserDetail'],'DETAIL_NOT_AVAILABLE')
            finally:
                sys.path.pop(0)
            self.assertEqual(report['producerFixtureEvidence']['fixturePassCount'],1)
            fixture_row=report['producerFixtureEvidence']['fixtures'][0]
            self.assertEqual(fixture_row['browserReportSha256'],sha(report_bytes))
            self.assertEqual(fixture_row['namedBrowserOutcomes'],dict(phases={'main':['one','two']},scope='REPORTED_CASES_ONLY'))
            identity=report['producerFixtureEvidence']['interpretation']
            self.assertEqual(identity['scope'],'SNAPSHOT_EXACT_INTERPRETATION')
            self.assertTrue(identity['evaluators'][BROWSER_READER]['matchesAssessedSnapshot'])
            self.assertEqual(report['documentationFileLinks']['passedLinks'],1)
            groups=json.loads((scorecard/'advisory-candidates.json').read_bytes())['groups']
            signal,=[group for group in groups if group['kind']=='boolean-signal-contract']
            self.assertEqual(set(signal['members']),{ids[writer],ids[consumer]})
            candidates=[group for group in groups if group['kind']=='exact-definition'
                        and ids['peer_a.py'] in group['members']]
            self.assertEqual([(group['members'],group['status']) for group in candidates],
                             [([ids['peer_a.py'],ids['peer_b.py']],'INVESTIGATE')])
            self.assertEqual(report['advisory']['instrument']['sourceHashes']['structural_measurement.py'],
                             sha((source/'tools/dex/structural_measurement.py').read_bytes().replace(b'\r\n',b'\n')))
            rows=[json.loads(row) for row in (scorecard/'cell-scorecard.jsonl').read_bytes().splitlines()]
            dynamic=next(row for row in rows if row['path']=='optional_worker.py')
            self.assertEqual(dynamic['relationshipObservations']['incomingFunctionalCandidates'],0)
            self.assertEqual(dynamic['advisory']['populations']['registered-functional-use'],{'unknown':1})
            self.assertEqual(dynamic['clauses']['dead-file'],dict(wholeClause='UNKNOWN',denominator=None,score=None))
            pin=sha((scorecard/'summary.json').read_bytes())
            cell.write_bytes(b'x=2\n')
            git(repo,'add','example.py')
            cell.write_bytes(b'x=3\n')
            report=preview_current(repo,scorecard,pin,ledger)
            self.assertEqual((report['base'],report['baseTree'],report['stagedChanges']),(commit,tree,1))
            self.assertEqual(report['events'],[dict(path='example.py',id=ids['example.py'],kind='revision-proposal')])
            graph=json.loads((scorecard/'graph.json').read_bytes())
            self.assertFalse(any({edge['source'],edge['target']}=={ids[writer],ids[consumer]}
                                 for edge in graph['edges']))
            self.assertNotIn(consumer,{row['path'] for row in report['affectedCandidates']})
            self.assertEqual(report.get('historicalPeerReviewSubsystems'),[])
            (repo/writer).write_bytes(b'window.completed = false;\n')
            git(repo,'add',writer)
            (repo/writer).write_bytes(b'// unstaged bytes are not the proposal\n')
            index_before=git(repo,'diff','--cached','--raw','--no-abbrev')
            preview=self.cli('plan-index','--repo',str(repo),'--scorecard',str(scorecard),
                             '--scorecard-sha256',pin,'--ledger',str(ledger))
            self.assertEqual(preview.returncode,0,preview.stderr)
            fresh=json.loads(preview.stdout)
            candidates={row['path']:row for row in fresh['affectedCandidates']}
            self.assertIn('historical-advisory-peer:boolean-signal-contract',candidates[consumer]['reasons'])
            self.assertNotIn(unrelated,candidates)
            self.assertEqual((fresh['qualification'],fresh['identityIssuance'],fresh['completeness'],fresh['evidenceStatus']),
                             ('NOT_QUALIFIED','DRAFT_NOT_ISSUED','UNPROVEN','HISTORICAL_BASELINE_ONLY'))
            self.assertEqual(git(repo,'diff','--cached','--raw','--no-abbrev'),index_before)
            self.assertEqual(fresh['historicalPeerReviewSubsystems'],['signal-readers'])
            self.assertIn('signal-writers',fresh['reviewSubsystems'])
            self.assertNotIn('signal-readers',fresh['reviewSubsystems'])

            (repo/support).write_bytes(b'export const support = 2;\n')
            git(repo,'add',support)
            dual=preview_current(repo,scorecard,pin,ledger)
            peer,=[row for row in dual['affectedCandidates'] if row['path']==consumer]
            self.assertIn('dependent:js-module-candidate',peer['reasons'])
            self.assertIn('historical-advisory-peer:boolean-signal-contract',peer['reasons'])
            self.assertEqual(dual['historicalPeerReviewSubsystems'],['signal-readers'])
            (repo/'route-new.js').write_bytes(b'New.open = x => revised(x);')
            git(repo,'add','route-new.js')
            routed=preview_current(repo,scorecard,pin,ledger)
            old_route,=[row for row in routed['affectedCandidates'] if row['path']=='route-old.js']
            self.assertIn('historical-advisory-peer:guarded-owner-route',old_route['reasons'])
            self.assertEqual(routed['evidenceStatus'],'HISTORICAL_BASELINE_ONLY')
            self.assertNotIn('signal-readers',dual['reviewSubsystems'])
            with self.assertRaisesRegex(ValueError,'summary digest differs'):
                preview_current(repo,scorecard,'0'*64,ledger)
            git(repo,'commit','-qm','New baseline')
            with self.assertRaisesRegex(ValueError,'stale for this ref'):
                preview_current(repo,scorecard,pin,ledger)


if __name__=='__main__':unittest.main(verbosity=2)
