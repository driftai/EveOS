"""Exercise native cohort written-effect binding without running the target test."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import patch

from cell_review import canonical, sha
from cohort_admission import add_arguments, cli
from cohort_packet import POLICY, PURPOSES, ROLE_PLAN
from cohort_populations import POLICY as POPULATION_POLICY, SEMANTIC
from ledger import seed
from snapshot import git, snapshot

ENTRY = 'tools/dex/test_documentation_renderer_scope.py'
MECHANISM = 'tools/dex/cohort_packet.py'
CELL = '08b136d2-bc31-56b6-bcaf-bd58221456aa'
CASE = 'MarkdownRendererScopeTest.test_wide_exact_documentation_dependencies_invalidate_without_carried_review'
FIRST = 'evidence-budget-refuses-65th-input'
SECOND = 'wide-scope-does-not-drop-late-exact-dependency'
RESOLVERS = ('tools/dex/advisory_source.py', 'tools/dex/unittest_observations.py', 'tools/dex/relationships.py')
OWNER = 'tools/dex/named_case_evidence.py'
PRODUCER = 'tools/dex/producer_methods.py'


class WrittenEffectBindingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='dex-owned-effect-')
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo = self.base/'repo'
        self.repo.mkdir()
        self.run_git('init','-q')
        self.run_git('config','user.email','fixture@example.invalid')
        self.run_git('config','user.name','Fixture')
        self.run_git('config','core.autocrlf','false')
        self.run_git('config','commit.gpgsign','false')
        source = Path(__file__).resolve().parents[2]
        for name in (*POLICY, POPULATION_POLICY, OWNER, PRODUCER, ENTRY, *RESOLVERS):
            # The installed candidate evaluators must be the actual fixture policy.
            # Pinned unchanged inputs come from Git to avoid checkout newline conversion.
            raw = ((source/name).read_bytes() if name in (POPULATION_POLICY, OWNER, PRODUCER)
                   else git(source,'show','HEAD:'+name))
            self.write(name, raw)
        self.write('other.py', b'# Different tracked cell.\n')
        self.run_git('add','.')
        self.run_git('commit','-qm','Exact written-effect fixture')
        self.refresh()
        self.counter = 0

    def run_git(self, *args):
        subprocess.run(['git','-C',str(self.repo),*args],check=True,
                       stdout=subprocess.PIPE,stderr=subprocess.PIPE)

    def write(self, name, data):
        path = self.repo/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)

    def refresh(self, cell=CELL):
        commit,tree,entries = snapshot(self.repo)
        self.exact = {e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        ids = {e.path:(cell if e.path==ENTRY else str(uuid4())) for e in entries}
        self.ledger = self.base/'ledger.json'
        self.ledger.write_bytes(canonical(seed(commit,tree,entries,ids)))

    def plan(self, structured=True):
        clauses={kind:dict(applicability='undetermined',method='unestablished-population',
            evidence=[ENTRY],denominator='Out of scope.',counterevidence='No conclusion.') for kind in PURPOSES}
        subjects = {}
        for unit,line,contract in (
                (FIRST,48,'Refuse the 65th exact tracked evidence input after accepting the first 64.'),
                (SECOND,54,'Retain the last of 64 exact dependencies in the invalidation comparison and surface the changed anchor.')):
            subject = dict(path=MECHANISM,contract=contract)
            if structured:
                subject['assertionBinding'] = dict(cell=CELL,testPath=ENTRY,test=CASE,line=line,
                    text=(self.repo/ENTRY).read_text(encoding='utf-8').splitlines()[line-1].strip(),
                    testObject=self.exact[ENTRY],sourcePath=MECHANISM,sourceObject=self.exact[MECHANISM])
            subjects[unit] = subject
        subjects['remaining-governed-effects']=dict(path=ENTRY,contract='Remaining effect population is unestablished.')
        observed={} if structured else {unit:dict(result='PASS',reason='Legacy producer-bounded rationale only.') for unit in (FIRST,SECOND)}
        clauses['test-vitality']=dict(applicability='eligible',method=SEMANTIC,evidence=[ENTRY,MECHANISM],
            denominator='Two bounded effects and unresolved remainder.',counterevidence='No complete effect or sensitivity denominator.',
            subjects=subjects,observations=observed)
        return dict(schema=ROLE_PLAN,cohort='owned-effect-fixture',producer='fixture-producer',
            cells=[dict(path=ENTRY,role='Written renderer regression entry',criticality='unreviewed',clauses=clauses)])

    def command(self, name, *args):
        parser=argparse.ArgumentParser()
        add_arguments(parser.add_subparsers(dest='command',required=True))
        cli(parser.parse_args([name,'--repo',str(self.repo),'--ledger',str(self.ledger),*map(str,args)]))

    def prepare(self, plan):
        self.counter+=1
        source=self.base/f'plan-{self.counter}.json'
        source.write_bytes(canonical(plan))
        directory=self.base/f'packet-{self.counter}'
        self.command('prepare-cohort','--plan',source,'--out',directory)
        return directory,json.loads((directory/'packet.json').read_bytes())

    @staticmethod
    def clause(plan):
        return plan['cells'][0]['clauses']['test-vitality']

    def test_owned_mapping_and_exact_cli_readback(self):
        plan=self.plan()
        directory,packet=self.prepare(plan)
        report=self.base/'verified.json'
        self.command('verify-cohort','--packet',directory,'--packet-sha256',sha((directory/'packet.json').read_bytes()),'--out',report)
        self.assertEqual(report.read_bytes(),(directory/'packet.json').read_bytes())
        clause=self.clause(packet)
        self.assertEqual(clause['disposition'],'UNRESOLVED')
        self.assertEqual({row['result'] for row in clause['observations'].values()},{'UNKNOWN'})
        scope=json.loads((directory/'scope.json').read_bytes())['scopes'][0]
        self.assertEqual(scope['populationEvidenceSha256'],sha(canonical(clause['measurement'])))
        for unit,kind,line,end in ((FIRST,'assertRaisesRegex(ValueError, \'exact tracked regular files\')',48,49),
                                   (SECOND,'assertEqual',54,54)):
            proof=clause['measurement'][unit]['writtenEffect']
            self.assertEqual((proof['assertion']['assertion'],proof['assertion']['line'],proof['assertion']['endLine']),(kind,line,end))
            self.assertEqual(proof['cell'],CELL)
            self.assertEqual(proof['writtenBinding'],'BOUND_EXACT_WRITTEN_ASSERTION')
            self.assertEqual((proof['execution'],proof['sensitivity'],proof['wholeClauseCarried']),('NOT_ESTABLISHED','NOT_ESTABLISHED',False))
            self.assertEqual(proof['bindingSha256'],sha(canonical({k:v for k,v in proof.items() if k!='bindingSha256'})))
            self.assertTrue({ENTRY,MECHANISM,OWNER,POPULATION_POLICY,*RESOLVERS}<=scope['dependencies'].keys())
        # A producer may supply a perfectly real assertion that belongs to the other effect.
        wrong=deepcopy(plan)
        subjects=self.clause(wrong)['subjects']
        subjects[FIRST]['assertionBinding'],subjects[SECOND]['assertionBinding']=subjects[SECOND]['assertionBinding'],subjects[FIRST]['assertionBinding']
        with self.assertRaisesRegex(ValueError,'owned mapping'):
            self.prepare(wrong)
        for field,value in (('test','FragmentEvidenceTest.test_tracked_targets_keep_file_and_anchor_results_separate'),
                            ('cell',str(uuid4())),('testPath','other.py'),('sourcePath','other.py'),
                            ('testObject',self.exact['other.py']),('sourceObject',self.exact['other.py']),('text','self.assertTrue(True)')):
            wrong=deepcopy(plan)
            self.clause(wrong)['subjects'][FIRST]['assertionBinding'][field]=value
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'owned mapping'):
                self.prepare(wrong)
        wrong=deepcopy(plan)
        self.clause(wrong)['subjects'][FIRST]['contract']=self.clause(wrong)['subjects'][SECOND]['contract']
        with self.assertRaisesRegex(ValueError,'owned mapping'):
            self.prepare(wrong)
        wrong=deepcopy(plan)
        self.clause(wrong)['subjects']['unknown-effect']=self.clause(wrong)['subjects'].pop(FIRST)
        with self.assertRaisesRegex(ValueError,'no owned mapping'):
            self.prepare(wrong)
        wrong=deepcopy(plan)
        self.clause(wrong)['observations'][FIRST]=dict(result='PASS',reason='Unverified producer sensitivity assertion.')
        with self.assertRaisesRegex(ValueError,'exact native evaluator'):
            self.prepare(wrong)
        wrong=deepcopy(plan)
        self.clause(wrong)['method']='unestablished-population'
        with self.assertRaisesRegex(ValueError,'eligible semantic Test Vitality'):
            self.prepare(wrong)
        # Receipt readback must recompute the population, not accept amended measurement bytes.
        changed=deepcopy(packet)
        self.clause(changed)['measurement'][FIRST]['writtenEffect']['sensitivity']='DETECTED'
        (directory/'packet.json').write_bytes(canonical(changed))
        with self.assertRaisesRegex(ValueError,'Cohort source, evidence or assessment differs'):
            self.command('verify-cohort','--packet',directory,'--packet-sha256',sha(canonical(changed)),'--out',self.base/'bad.json')
        (directory/'packet.json').write_bytes(canonical(packet))
        self.command('verify-cohort','--packet',directory,'--packet-sha256',sha(canonical(packet)),'--out',self.base/'restored.json')

    def test_a1_written_mapping_accepts_only_complete_reviewed_pin_set(self):
        from itertools import product
        from named_case_evidence import (_WRITTEN_EFFECT_PINS, _WRITTEN_EFFECT_A1_PINS,
                                         _WRITTEN_EFFECT_A5_PINS, _WRITTEN_EFFECT_A6_PINS,
                                         _WRITTEN_EFFECT_TESTCASE_PINS, _QUALIFIED_BASE_PINS, owned_written_effect_subjects)
        historical = {ENTRY:'f96b0ae810812f3a13469d95852b63f3cb884f63',
                      MECHANISM:'48b5e3e96235f7fb0e8bc67ec2d487bf1db782fc',
                      RESOLVERS[0]:'92269cff1450b2bb0540955103bdf62c4661808d',
                      RESOLVERS[1]:'b5bc1e973887c9fba30032abf6961175669b599c',
                      RESOLVERS[2]:'6a11eafb6cee925e8c5e4d9be93b4b303cfaeff3'}
        a1 = dict(historical, **{ENTRY:'07f7468f73947be82e1819862d098dfdbe8cf641',
                                 RESOLVERS[0]:'384b9f574e155fd3424d7ee8e00e9b8eff01bad2'})
        a5 = dict(a1, **{MECHANISM:'5c98f6410ab0a7fb696dfef211424bb19ba7d0de'})
        a6 = dict(a5, **{RESOLVERS[0]:'8e44726118a73d39a5a30c91eb3c4585725a6ddc'})
        testcase = dict(a6, **{RESOLVERS[2]:'9b83c1b12be90bae08fcc0b306afe75e4e9d73d2'})
        qualified = dict(a6, **{RESOLVERS[2]:'982ad2cc3bee77b9936de90f7cec8c4a9c222bcf'})
        reviewed = (historical,a1,a5,a6,testcase,qualified)
        self.assertEqual((_WRITTEN_EFFECT_PINS,_WRITTEN_EFFECT_A1_PINS,_WRITTEN_EFFECT_A5_PINS,
                          _WRITTEN_EFFECT_A6_PINS,_WRITTEN_EFFECT_TESTCASE_PINS,_QUALIFIED_BASE_PINS),reviewed)
        def inventory(pins):
            return {**self.exact,**{p:dict(mode='100644',oid=oid) for p,oid in pins.items()}}
        def subjects(exact):
            return owned_written_effect_subjects(exact,ENTRY,CELL,'test-vitality')
        # Exhaust the distinct target/resolver/mechanism combinations, not individual blob allowlists.
        changing = (ENTRY,RESOLVERS[0],MECHANISM,RESOLVERS[2])
        for choices in product(*(sorted({p[key] for p in reviewed}) for key in changing)):
            pins = dict(historical, **dict(zip(changing,choices)))
            with self.subTest(generation=choices):
                self.assertEqual(set(subjects(inventory(pins))),{FIRST,SECOND} if pins in reviewed else set())
        for pins in reviewed:
            exact = inventory(pins)
            accepted = subjects(exact)
            self.assertEqual(set(accepted),{FIRST,SECOND})
            for unit in accepted.values():
                self.assertEqual(unit['assertionBinding']['sourceObject'],exact[MECHANISM])
                self.assertEqual(unit['assertionBinding']['testObject'],exact[ENTRY])
            for path in pins:
                for altered in (dict(mode='100755',oid=pins[path]),dict(mode='100644',oid='0'*40),None):
                    changed = dict(exact)
                    if altered is None:
                        del changed[path]
                    else:
                        changed[path] = altered
                    with self.subTest(path=path,altered=altered,generation=pins[MECHANISM]):
                        self.assertEqual(subjects(changed),{})
                    changed[path] = exact[path]
                    self.assertEqual(subjects(changed),accepted)
            rejected = dict(exact, **{RESOLVERS[2]:dict(mode='100644',oid='ed0e8d7222eef7467ae38f01bd183dccebc8c0cc')})
            self.assertEqual(subjects(rejected),{})
            for path in (OWNER,POPULATION_POLICY):
                changed = dict(exact,**{path:dict(exact[path],mode='100755')})
                self.assertEqual(subjects(changed),{})
                del changed[path]
                self.assertEqual(subjects(changed),{})
                changed[path] = exact[path]
                self.assertEqual(subjects(changed),accepted)
    def test_legacy_subjects_and_stale_identity_remain_separate(self):
        _,packet=self.prepare(self.plan(False))
        clause=self.clause(packet)
        self.assertEqual(clause['measurement'],clause['subjects'])
        self.assertEqual(clause['observations'][FIRST]['result'],'PASS')
        self.assertEqual(clause['disposition'],'UNRESOLVED')
        good=self.plan()
        self.refresh(str(uuid4()))
        with self.assertRaisesRegex(ValueError,'no owned mapping'):
            self.prepare(good)
        self.refresh()
        original=(self.repo/ENTRY).read_bytes()
        self.write(ENTRY,original+b'\n# Stale entry.\n')
        self.run_git('commit','-qam','Changed fixture entry')
        self.refresh()
        with self.assertRaisesRegex(ValueError,'reviewed objects'):
            self.prepare(good)
        self.write(ENTRY,original)
        self.run_git('commit','-qam','Restore fixture entry')
        self.refresh()
        _,restored=self.prepare(good)
        self.assertEqual(self.clause(restored)['observations'][FIRST]['result'],'UNKNOWN')

    def producer_plan(self, cell=CELL, *, target=ENTRY, revision=None):
        # Use the ordinary planner and real source snapshot. Isolate unrelated discovery
        # and other clause inputs; the actual Test Vitality partial/merge path runs.
        from cohort_packet import CohortSource
        from producer_methods import ProducerMethods
        source=CohortSource(self.repo,'HEAD',self.ledger)
        row=dict(id=cell,path=target,revision=revision or source.exact[target]['oid'],
                 category='test-candidate',subsystem='DEX',criticality='unreviewed',advisory={})
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.source=source
        methods.view=SimpleNamespace(rows={cell:row},group_membership={cell:[]})
        methods.declarations={}; methods.blob_sizes={}
        other=self.plan(False)['cells'][0]['clauses']
        actual=methods.clause
        def clause(row,kind,**options):
            return actual(row,kind,**options) if kind=='test-vitality' else deepcopy(other[kind])
        written={'separate-existing-subject':(target,'An unrelated written test subject.',
                   dict(result='UNKNOWN',reason='Independent effect remains unmeasured.'))}
        with patch.object(methods,'clause',side_effect=clause), patch(
                'named_case_evidence.test_vitality_inputs',return_value=(written,(),())):
            return methods.plan('ordinary-written-effect','fixture-producer',[cell])

    def test_ordinary_producer_emits_only_exact_owned_effects(self):
        legacy=self.plan(False)
        legacy_bytes=canonical(legacy)
        old_dir,old=self.prepare(legacy)
        plan=self.producer_plan()
        clause=self.clause(plan)
        self.assertEqual(clause['applicability'],'eligible')
        expected=self.clause(self.plan())['subjects']
        self.assertEqual({k:v for k,v in clause['subjects'].items() if 'assertionBinding' in v},
                         {k:expected[k] for k in (FIRST,SECOND)})
        self.assertNotIn(FIRST,clause['observations'])
        self.assertNotIn(SECOND,clause['observations'])
        self.assertEqual(clause['observations']['separate-existing-subject']['result'],'UNKNOWN')
        self.assertEqual(clause['observations']['whole-clause-closure']['result'],'UNKNOWN')
        directory,packet=self.prepare(plan)
        self.assertEqual(self.clause(packet)['disposition'],'UNRESOLVED')
        for key in (FIRST,SECOND):
            result=self.clause(packet)
            self.assertEqual(result['observations'][key]['result'],'UNKNOWN')
            binding=result['measurement'][key]['writtenEffect']
            self.assertEqual((binding['execution'],binding['sensitivity'],binding['wholeClauseCarried']),
                             ('NOT_ESTABLISHED','NOT_ESTABLISHED',False))
        def readback(directory,packet,name):
            out=self.base/name
            self.command('verify-cohort','--packet',directory,'--packet-sha256',sha(canonical(packet)),'--out',out)
            self.assertEqual(out.read_bytes(),canonical(packet))
        readback(directory,packet,'ordinary-verified.json')
        readback(old_dir,old,'legacy-verified.json')
        self.assertEqual((old_dir/'plan.json').read_bytes(),legacy_bytes)
        self.assertEqual(self.clause(old)['measurement'],self.clause(old)['subjects'])
        def abstains(candidate):
            tv=self.clause(candidate)
            self.assertEqual(tv['applicability'],'undetermined')
            self.assertFalse({FIRST,SECOND}&tv.get('subjects',{}).keys())
        abstains(self.producer_plan(str(uuid4())))
        abstains(self.producer_plan(target='other.py'))
        abstains(self.producer_plan(revision='0'*40))
        for path in (ENTRY,MECHANISM,RESOLVERS[0],RESOLVERS[1],RESOLVERS[2]):
            raw=(self.repo/path).read_bytes()
            self.write(path,raw+b'\n# Stale pinned object.\n')
            self.run_git('commit','-qam','Stale exact input')
            self.refresh()
            with self.subTest(path=path):
                abstains(self.producer_plan())
            self.write(path,raw)
            self.run_git('commit','-qam','Restore exact input')
            self.refresh()
            self.assertEqual(canonical(self.producer_plan()),canonical(plan))



if __name__=='__main__':
    unittest.main()
