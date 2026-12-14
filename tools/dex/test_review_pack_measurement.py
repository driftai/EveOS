"""Statement review batching preserves immutable source and analyzer boundaries."""
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ledger import seed
from review_pack_measurement import ANALYZER_FILES, measure_review_scopes
from snapshot import batch_blobs, snapshot


class StatementBatchTest(unittest.TestCase):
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
