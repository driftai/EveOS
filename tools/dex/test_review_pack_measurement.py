"""Statement review batching preserves immutable source and analyzer boundaries."""
from dataclasses import replace
import os
import json
import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch

from ledger import seed
from review_pack_measurement import ANALYZER_FILES, StatementUnits, measure_review_scopes
from snapshot import batch_blobs, snapshot


class StatementBatchTest(unittest.TestCase):
    def test_review_sensor_rejects_equal_count_substitution_before_publishing(self):
        from types import SimpleNamespace
        parser = Path(os.environ['DEX_TEST_PARSER'])
        def prepare():
            reader = StatementUnits(parser)
            for path, source in (
                ('one.js', 'function one() { throw new Error("caf\u00e9"); report(); }'),
                ('two.js', 'function two() { report(); throw new Error("caf\u00e9"); }'),
            ):
                reader.add(SimpleNamespace(path=path, size=len(source.encode('utf-8')),
                                           mode='100644', kind='blob'), source.encode('utf-8'))
            return reader
        healthy = prepare().finish()
        self.assertEqual(healthy['one.js']['sites'], healthy['two.js']['sites'])
        self.assertNotEqual(healthy['one.js']['provenUnreachableSites'],
                            healthy['two.js']['provenUnreachableSites'])
        run = subprocess.run
        for reorder in (lambda rows: [rows[1], rows[0]],
                        lambda rows: [rows[0], rows[0]],
                        lambda rows: [{**rows[0], 'requestSha256': '0' * 64}, rows[1]]):
            reader = prepare()
            def substitute(*args, **kwargs):
                reply = run(*args, **kwargs)
                rows = [json.loads(line) for line in reply.stdout.splitlines()]
                reply.stdout = b''.join(json.dumps(row).encode('utf-8') + b'\n' for row in reorder(rows))
                return reply
            with patch('review_pack_measurement.subprocess.run', side_effect=substitute):
                with self.assertRaisesRegex(ValueError, 'Statement sensor output binding mismatch'):
                    reader.finish()
            self.assertEqual(reader.results, {})
        self.assertEqual(prepare().finish(), healthy)

    def test_streaming_consumers_reject_stale_replies_on_default_routes(self):
        from tempfile import TemporaryDirectory
        from advisory_source import SourceInventory
        from flow_evidence import measure as direct_flow
        from js_measurement import measure as definitions
        from test_flow_evidence import fixture
        parser=Path(os.environ['DEX_TEST_PARSER'])
        real_popen=subprocess.Popen
        substituted=[]
        class StaleReply:
            first=None
            def __init__(self, stream):
                self.stream=stream
            def readline(self):
                line=self.stream.readline()
                if line and self.first is not None:
                    substituted.append(line!=self.first)
                    return self.first
                self.first=line
                return line
            def close(self):
                self.stream.close()
        def stale(sensor):
            def start(command,*args,**kwargs):
                proc=real_popen(command,*args,**kwargs)
                if len(command)>1 and Path(command[1]).name==sensor:
                    proc.stdout=StaleReply(proc.stdout)
                return proc
            return patch.object(subprocess,'Popen',side_effect=start)
        with TemporaryDirectory() as directory:
            root=Path(directory)
            prior,progress,clause,rows,entries=fixture(root,second_js=True)
            ast_rows=[dict(row,evidenceFingerprint=prior['evidenceFingerprint'],
                           exactObjectState='MEASURED',redundancyScore=None,freshnessScore=None,outdatedScore=None)
                      for row in rows]
            for sensor, expected, run in (
                ('flow_sensor.cjs','Direct flow sensor response binding mismatch',
                 lambda:direct_flow(root,prior,progress,clause,rows,parser)),
                ('js_ast_sensor.cjs','JavaScript measurement response binding mismatch',
                 lambda:definitions(root,ast_rows,prior,parser)),
            ):
                with self.subTest(sensor=sensor):
                    healthy=run()
                    substituted.clear()
                    with stale(sensor),self.assertRaisesRegex(ValueError,expected):
                        run()
                    self.assertEqual(substituted,[True])
                    self.assertEqual(run(),healthy)
            eligible=[entry for entry in entries if entry.path in ('b.js','next.js')]
            def observe(owner,entry):
                owner.observe(entry.path,entry,{},(root/entry.path).read_text(encoding='utf-8'),())
            with SourceInventory(parser) as owner:
                for entry in eligible:
                    observe(owner,entry)
                healthy=owner.cells.copy()
            substituted.clear()
            with stale('js_ast_sensor.cjs'),SourceInventory(parser) as owner:
                first,second=eligible
                observe(owner,first)
                with self.assertRaisesRegex(ValueError,'Advisory source response binding mismatch'):
                    observe(owner,second)
                self.assertEqual(owner.cells,{first.path:healthy[first.path]})
            self.assertEqual(substituted,[True])
            with SourceInventory(parser) as owner:
                for entry in eligible:
                    observe(owner,entry)
                self.assertEqual(owner.cells,healthy)

    def test_duplicate_object_reads_preserve_eligible_paths_and_refuse_wrong_analyzer(self):
        from test_dex import GenesisContract
        fixture = GenesisContract('test_complete_snapshot')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name in ANALYZER_FILES:
            fixture.write('tools/dex/'+name, Path(__file__).with_name(name).read_bytes())
        for name in ('owner.py','same.py','token.py'):
            fixture.write(name, b'def owner():\n    raise ValueError()\n    report()\n')
        fixture.write('owner.js', b'function owner() { throw new Error(); report(); }\n')
        fixture.git('add','.')
        fixture.git('commit','-qm','Identical allowed and policy-excluded inputs')
        commit,tree,entries = snapshot(fixture.root)
        from uuid import NAMESPACE_URL, uuid5
        ids={entry.path:str(uuid5(NAMESPACE_URL,entry.path)) for entry in entries}
        ledger=seed(commit,tree,entries,ids)
        scope={'scopes':[dict(id=ids[path],basis={}) for path in ('owner.py','same.py','token.py','owner.js','large.js')]}
        parser=Path(os.environ['DEX_TEST_PARSER'])
        groups=[]
        def observe(root, entries, limit, transform):
            entries=tuple(entries)
            groups.append(tuple(entry.path for entry in entries))
            return batch_blobs(root,entries,limit,transform)
        with patch('review_pack_measurement.batch_blobs',side_effect=observe):
            results=measure_review_scopes(fixture.root,entries,ledger,scope,parser)
        self.assertEqual(len(groups),2)
        self.assertEqual(len(groups[1]),2)
        self.assertIn('owner.js',groups[1])
        self.assertEqual(len(set(groups[1]).intersection(('owner.py','same.py'))),1)
        self.assertEqual(results[ids['owner.py']],results[ids['same.py']])
        self.assertEqual(results[ids['owner.py']]['measurement']['provenUnreachableSites'],1)
        self.assertEqual(results[ids['token.py']]['measurement']['limitation'],'sensitive-name-metadata-only')
        self.assertEqual(results[ids['large.js']]['measurement']['limitation'],'size-budget-metadata-only')
        self.assertEqual(results[ids['owner.js']]['measurement']['language'],'javascript')
        self.assertEqual(results[ids['owner.js']]['measurement']['provenUnreachableSites'],1)
        foreign=next(entry for entry in entries if entry.path=='same.py')
        wrong=[replace(entry,oid=foreign.oid,size=foreign.size) if entry.path.endswith('/flow_sensor.cjs')
               else entry for entry in entries]
        with self.assertRaisesRegex(ValueError,'does not match reviewed tree: flow_sensor.cjs'):
            measure_review_scopes(fixture.root,wrong,ledger,scope,parser)

    def test_batched_installed_evaluators_validate_every_alias(self):
        from dataclasses import replace
        from pathlib import Path
        from unittest.mock import patch
        from snapshot import batch_blobs, bind_evaluator_blobs, snapshot
        from cohort_populations import PopulationEvaluatorUnavailable, bind_evaluator, require_evaluator

        def require_evaluators(repo,entries,names):
            return bind_evaluator_blobs(repo,entries,names,bind=bind_evaluator,
                                        required_error=PopulationEvaluatorUnavailable)
        from test_dex import GenesisContract

        fixture = GenesisContract('test_complete_snapshot')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        source,other = ('tools/dex/structural_measurement.py','tools/dex/scorecard.py')
        installed=Path(__file__).resolve().parents[2]
        for path in (source,other):
            fixture.write(path,(installed/path).read_bytes().replace(b'\r\n',b'\n'))
        fixture.git('add',source,other)
        fixture.git('commit','-qm','Pinned evaluator inputs')
        _,_,entries=snapshot(fixture.root)
        exact={entry.path:dict(mode=entry.mode,oid=entry.oid) for entry in entries}
        self.assertEqual(require_evaluator(fixture.root,exact,source),installed/source)
        from advisory import METHODS
        self.assertIn('cohort_populations.py',METHODS)
        with patch('snapshot.batch_blobs',wraps=batch_blobs) as reads:
            self.assertEqual(require_evaluators(fixture.root,entries,(source,other)),(installed/source,installed/other))
        self.assertEqual(reads.call_count,1)
        one=next(e for e in entries if e.path==source)
        alias=[replace(e,oid=one.oid,size=one.size) if e.path==other else e for e in entries]
        with self.assertRaisesRegex(PopulationEvaluatorUnavailable,'differs.*scorecard.py'):
            require_evaluators(fixture.root,alias,(source,other))
        changed=[replace(e,mode='100755') if e.path==other else e for e in entries]
        with self.assertRaisesRegex(PopulationEvaluatorUnavailable,'missing.*scorecard.py'):
            require_evaluators(fixture.root,changed,(source,other))

    def test_scorecard_reuses_one_exact_ledger_for_disjoint_producer_packets(self):
        from unittest.mock import Mock
        from uuid import uuid4
        from cell_review import canonical, sha
        from cohort_packet import PLAN, POLICY, PURPOSES, prepare
        from scorecard import SIZE_POLICY, exact_ledger, run
        from test_dex import GenesisContract

        fixture = GenesisContract('test_complete_snapshot')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root = Path(__file__).resolve().parents[2]
        for path in (*POLICY, SIZE_POLICY):
            fixture.write(path, (root/path).read_bytes())
        fixture.git('add', 'tools')
        fixture.git('commit', '-qm', 'Pin exact scorecard and packet evaluators')
        head,tree,entries = snapshot(fixture.root)
        ledger = fixture.base/'ledger.json'
        ledger.write_bytes(canonical(seed(head,tree,entries,{e.path:str(uuid4()) for e in entries})))
        packets = []
        for name in ('a','b'):
            path = f'tools/demo/{name}.js'
            clauses = {kind:dict(applicability='eligible',units=list(units),evidence=[path],
                denominator='Exact synthetic written subjects.',counterevidence='No independently reviewed result.',
                observations={unit:dict(result='UNKNOWN',reason='No current result.') for unit in units})
                for kind,units in PURPOSES.items()}
            plan,out = (fixture.base/f'{name}.json',fixture.base/name)
            plan.write_bytes(canonical(dict(schema=PLAN,producer='fixture-producer',cohort=f'cohort-{name}',
                cells=[dict(path=path,criticality='normal',role='Synthetic bounded source cell.',clauses=clauses)])))
            prepare(fixture.root,head,ledger,plan,out,None)
            packets.append((out,sha((out/'packet.json').read_bytes())))
        read = Mock(wraps=exact_ledger)
        with patch('scorecard.exact_ledger',read), patch('cohort_packet.exact_ledger',read):
            result = run(fixture.root,'HEAD',ledger,fixture.base/'scorecard',cohort_bindings=packets)
        self.assertEqual(result['producerCohorts']['cells'],2)
        self.assertEqual(result['producerCohorts']['clauses']['test-vitality']['UNRESOLVED'],2)
        self.assertEqual(result['completeCells'],0)
        self.assertEqual(read.call_count,1)
        ledger.write_bytes(ledger.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'Cohort source, evidence or assessment differs'):
            run(fixture.root,head,ledger,fixture.base/'stale',cohort_bindings=packets)
