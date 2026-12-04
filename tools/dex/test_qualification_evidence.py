"""Negative controls for fresh gate provenance and exact raw capture replay."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

from cell_review import canonical, sha
from advisory_reviews import qualified_remediation
from qualification_evidence import acquisition, capture_rows, contract_observations, parse_report, replay_events, verify_origin
from runtime_statement_evidence import COLLECTOR, SCHEMA, verify_receipts


class QualificationEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ledger=dict(commit='1'*40,tree='2'*40,records=[dict(path='subject.py',id='row',oid='3'*40,state='active')])
        self.policy=dict(collector='python',sources=['subject.py'],gate='example',marker='EXAMPLE_PASS',
                         entry='fixture.py',scope='Bound fixture scope')
        self.manifest=canonical(dict(gates=[dict(id='example',script='smoke:example',legacyScript='smoke:example')]))
        self.capture=canonical(dict(schema='eveos.dex.qualification-capture.v1',fixture='sample',collector='python',
            environment={'python':'3.12'},cells=[dict(path='subject.py',sha256=sha(b'x=1\n'),events=[[1,0,1,1,'STORE_NAME']])]))

    def test_partial_qualification_requires_the_fresh_registered_command(self):
        passed=dict(gate='example',status='PASS',execution='executed',exitCode=0,qualificationNpmScript='smoke:example',
                    qualificationObservationMarkers=['EXAMPLE_PASS'],qualificationCaptures=[dict(fixture='sample',sha256=sha(self.capture))])
        report=dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',status='FAIL',
                    releaseEligible=False,inputSourceMaterial=dict(head='1'*40,tree='2'*40,workingChanges=[]),gates=[passed])
        doc=dict(fixture='qualification:sample',qualificationCaptureSha256=sha(self.capture))
        with patch('qualification_evidence.git',return_value=self.manifest):
            accepted=parse_report(Path('.'),self.ledger,canonical(report))
            self.assertEqual(verify_origin(doc,accepted,{'sample':self.policy}),'sample')
            for changes in ({'execution':'reused'},{'qualificationNpmScript':'smoke:other'},{'status':'FAIL'}):
                with self.subTest(changes=changes):
                    wrong=dict(report,gates=[dict(passed,**changes)])
                    with self.assertRaisesRegex(ValueError,'exact passing gate'):
                        verify_origin(doc,parse_report(Path('.'),self.ledger,canonical(wrong)),{'sample':self.policy})
            with self.assertRaisesRegex(ValueError,'stale'):
                parse_report(Path('.'),self.ledger,canonical(dict(report,inputSourceStable=False)))

    def test_runtime_binds_raw_events_even_when_measurement_is_not_selected(self):
        record=SimpleNamespace(path='subject.py',kind='blob',mode='100644',oid='3'*40)
        collector=SimpleNamespace(path=COLLECTOR,kind='blob',mode='100644',oid='4'*40)
        env,cells=capture_rows(self.capture,'sample',self.policy,sha(self.capture))
        raw_source=b'x=1\n'
        events=replay_events(cells['subject.py'],raw_source,'python')
        doc=dict(schema=SCHEMA,status='PASS',commit=self.ledger['commit'],tree=self.ledger['tree'],ledgerSha256='a'*64,
            fixture='qualification:sample',environment=env,dependencies={'subject.py':record.oid,COLLECTOR:collector.oid},
            qualificationReportSha256='b'*64,qualificationCaptureSha256=sha(self.capture),qualificationCaptureUtf8=self.capture.decode(),
            cells=[dict(id='row',path='subject.py',revision=record.oid,sourceSha256=sha(raw_source),events=events)])

        def verify(payload):
            raw=canonical(payload)
            return verify_receipts(Path('.'),[record,collector],self.ledger,'a'*64,{},[(sha(raw),raw)])

        with patch('qualification_evidence.catalog',return_value={'sample':self.policy}), \
                patch('qualification_evidence.registered_dependencies',return_value={record.path}), \
                patch('runtime_statement_evidence.git',return_value=raw_source):
            self.assertEqual(verify(doc),{})
            edited=deepcopy(doc)
            edited['cells'][0]['events']=[]
            with self.assertRaisesRegex(ValueError,'events differ'):
                verify(edited)
            changed_source=deepcopy(doc)
            changed_source['cells'][0]['sourceSha256']='0'*64
            with self.assertRaisesRegex(ValueError,'different revision'):
                verify(changed_source)
            with self.assertRaisesRegex(ValueError,'stale'):
                verify(dict(doc,tree='5'*40))
            substituted=dict(doc,qualificationCaptureUtf8=self.capture.decode().replace('STORE_NAME','LOAD_CONST'))
            with self.assertRaisesRegex(ValueError,'capture digest'):
                verify(substituted)

    def test_multiple_reports_do_not_duplicate_contract_units(self):
        hint={'example':{'EXAMPLE_PASS'}}
        bindings=[(Path('first'),'a'*64),(Path('second'),'b'*64)]
        entry=SimpleNamespace(path='subject.py',oid='3'*40)
        with patch('qualification_evidence.catalog',return_value={'sample':self.policy}), \
                patch('qualification_evidence.registered_dependencies',return_value={entry.path}), \
                patch('qualification_evidence.gate_results',side_effect=[(hint,{},'release',{}),(hint,{},'affected',{})]):
            records,reports=contract_observations(Path('.'),[entry],self.ledger,bindings)
        self.assertEqual(len(records[entry.path]),1)
        self.assertEqual(len(records[entry.path][0]['qualificationReports']),2)
        self.assertEqual(len(reports),2)

    def test_acquisition_accounts_for_shared_sites_and_full_gate_time(self):
        manifest=canonical(dict(gates=[dict(id='example',script='smoke:example'),
                                       dict(id='another',script='smoke:another'),
                                       dict(id='unbound',script='smoke:unbound')]))
        policies={'sample':self.policy,'peer':dict(self.policy,gate='another')}
        reports={'a':({'example':set(),'another':set()},{},'release',{'example':2,'another':1}),
                 'b':({'example':set()},{},'affected',{'example':3})}
        contract={'subject.py':[dict(gate='example',fixture='sample')]}
        source='qualification:sample'
        execution={'row':{'overlap':[dict(fixture=source),dict(fixture='qualification:peer')],
                          'sole':[dict(fixture=source),dict(fixture=source)]}}
        rows={'row':dict(path='subject.py',criticality='critical',
                         advisory=dict(populations={'registered-functional-use':{}}))}
        with patch('qualification_evidence.git',return_value=manifest):
            result=acquisition(Path('.'),self.ledger['commit'],policies,reports,contract,execution,rows)
        first, other, unbound=result
        self.assertEqual((first['gate'],first['seconds'],first['distinctStatements'],first['exclusiveStatements'],
                          first['contractPairs'],first['functionalUseCells'],first['exclusiveStatementsPerSecond']),
                         ('example',5,2,1,1,1,.2))
        self.assertEqual((other['distinctStatements'],other['exclusiveStatements']),(1,0))
        self.assertEqual((unbound['registeredFixtures'],unbound['passingRuns']),([],0))

    def test_remediation_gate_binds_the_changed_subject_and_fixture(self):
        view=SimpleNamespace(commit='1'*40,tree='2'*40)
        with TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            raw=canonical({'controlled':'gate input'})
            (root/'report.json').write_bytes(raw)
            repair=dict(path='subject.py',qualification=dict(fixture='sample',report=dict(path='report.json',sha256=sha(raw))))
            with patch('qualification_evidence.parse_report',return_value=({'example':{'EXAMPLE_PASS'}},{},'release',{})), \
                    patch('qualification_evidence.catalog',return_value={'sample':self.policy}):
                proof=qualified_remediation(Path('.'),view,root,repair,[{'path':'fixture.py'}])
                self.assertEqual(proof['gate'],'example')
                with self.assertRaisesRegex(ValueError,'must exercise'):
                    qualified_remediation(Path('.'),view,root,repair,[{'path':'wrong.py'}])
