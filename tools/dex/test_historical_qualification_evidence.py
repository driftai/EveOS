"""Native fixture reuse checks across a verified historical dependency scope."""
import unittest

from cell_review import canonical, sha
import test_qualification_log_evidence as fixtures


class HistoricalFixtureEvidenceTests(unittest.TestCase):
    setUp = fixtures.FixtureLogEvidenceTests.setUp

    def test_historical_fixture_reopens_native_report_and_checks_every_input_edge(self):
        from qualification_evidence import ADAPTER,CATALOG,RUNNER
        from historical_qualification_evidence import historical_fixture_references, qualification_generations
        from cohort_packet import RELEASE_MANIFEST
        from snapshot import git,snapshot
        from bulk_methods import project
        def commit(message):
            git(self.repo,'add','-A','--','.',':(exclude)data')
            git(self.repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','-qm',message)
            return snapshot(self.repo)
        git(self.repo,'init','-q')
        policy=dict(self.policy['sample'],dependencies=['dependency.txt'])
        for path,raw in {CATALOG:canonical(dict(schema='eveos.dex.qualification-observations.v1',
                    fixtures={'sample':policy})),RELEASE_MANIFEST:self.manifest,ADAPTER:b'adapter',
                    RUNNER:b'runner','tools/dex/qualification_capture.py':b'capture',
                    'tools/dex/runtime_js_runner.cjs':b'node','tools/dex/runtime_python_trace.py':b'python','package.json':b'{}','subject.py':b'subject',
                    'fixture.py':b'fixture','dependency.txt':b'dependency'}.items():
            dest=self.repo/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
        original,tree,_=commit('origin')
        raw=canonical(dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',
                   status='PASS',releaseEligible=False,inputSourceMaterial=dict(head=original,tree=tree,
                   status=[],workingChanges={}),gates=[self.gate]))
        self.report.write_bytes(raw)
        (self.repo/'unrelated.txt').write_text('unrelated')
        head,current_tree,entries=commit('unrelated')
        subject=next(e for e in entries if e.path=='subject.py')
        cell=dict(id='sample-cell',state='active',path=subject.path,mode=subject.mode,oid=subject.oid,born=original)
        ledger=dict(commit=head,tree=current_tree,records=[cell])
        _,historical=qualification_generations(self.repo,ledger,[(self.report,sha(raw))])
        rows,summary=historical_fixture_references(self.repo,entries,ledger,historical)
        prior,=rows['subject.py']
        self.assertEqual((prior['originalCommit'],prior['reportSha256'],summary[0]['reusedFixturePairs']),
                         (original,sha(raw),1))
        row=dict(id=cell['id'],path=subject.path,revision=subject.oid,category='unclassified',
                 advisory=dict(populations={},historicalFixtureContracts=[prior]))
        clause,state,measured,_,_=project(row,{},commit=head,historical_pins={sha(raw):(original,tree)})[0]
        self.assertEqual((clause,state,measured),('test-vitality','CANDIDATE',0))
        with self.assertRaisesRegex(ValueError,'exact bindings'):
            project(row,{},commit=head,historical_pins={sha(raw):(head,tree)})
        wrong=dict(ledger,records=[dict(cell,born=head)])
        self.assertFalse(historical_fixture_references(self.repo,entries,wrong,historical)[0])
        log=self.log.read_bytes()
        self.log.write_bytes(b'foreign log')
        self.assertFalse(historical_fixture_references(self.repo,entries,ledger,historical)[0])
        self.log.write_bytes(log)
        with self.assertRaisesRegex(ValueError,'digest'):
            qualification_generations(self.repo,ledger,[(self.report,'0'*64)])
        dependency=self.repo/'dependency.txt'
        dependency.write_bytes(b'changed')
        commit('changed dependency')
        dependency.write_bytes(b'dependency')
        later,later_tree,entries=commit('restored dependency')
        self.assertFalse(historical_fixture_references(self.repo,entries,
            dict(ledger,commit=later,tree=later_tree),historical)[0])
