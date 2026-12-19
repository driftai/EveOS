"""A12 finite reader generations: written facts only, never runtime qualification."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import catalog_observations as c
from cell_review_policy import _ROUTE_DATA_PIN_SETS, registered_route_premises
from snapshot import git


def observation(result, reason):
    return dict(result=result, reason=reason)


def exact(pins):
    return {path:dict(mode='100644',oid=oid) for path,oid in pins.items()}


class FixtureCatalogGenerations(unittest.TestCase):
    repo=Path(__file__).resolve().parents[2]
    catalog=c._FIXTURE_PATH
    old=dict(c._CATALOG_EXECUTION[catalog][3])
    new=dict(c._A12_FIXTURE_READERS)
    revision=c._CATALOG_EXECUTION[catalog][0]
    guide='tools/fixtures/README.md'
    old_guide='74f09e83f389fa14c352c21dc97bd7b9286be810'
    new_guide='2b73048e58da935551bb72e8ea87998c90ceadc8'
    new_test='967d436ebd77457d56ee591c3ef68c38d20dedb7'
    policies=dict(zip(c._FIXTURE_ASSERTION_POLICIES,('b5bc1e973887c9fba30032abf6961175669b599c',
                                                      '6a11eafb6cee925e8c5e4d9be93b4b303cfaeff3')))

    def blob(self,oid):
        raw=git(self.repo,'cat-file','blob',oid)
        self.assertEqual(hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest(),oid)
        return raw

    def setUp(self):
        self.body=self.blob(self.revision)
        self.profiles=json.loads(self.body)['profiles']
        # Hash the policy with the same Git conversion as the tracked object.
        self.policy=git(self.repo,'hash-object','--path='+c.POLICY,c.POLICY).decode().strip()
        self.assertEqual(self.blob(self.policy).replace(b'\r\n',b'\n'),
                         (self.repo/c.POLICY).read_bytes().replace(b'\r\n',b'\n'))
        self.pins={self.catalog:self.revision,c.POLICY:self.policy}
        for _,inputs,_ in c._FIXTURE_IDENTITY.values(): self.pins.update(inputs)
        def verify(name):
            self.blob(self.source.exact[name]['oid'])
        self.source=SimpleNamespace(arguments=(self.repo,),exact={},verify_policy=verify)

    def generation(self,readers,guide):
        self.source.exact=exact({**self.pins,**readers,self.guide:guide})
        return self.source.exact

    def read(self):
        docs={self.catalog:self.body.decode().splitlines(),
              next(iter(self.old)):self.blob(self.source.exact[next(iter(self.old))]['oid']).decode().splitlines()}
        rule=c.catalog_rule(self.catalog,('tools/fixtures/run.py',1,('families','fixtures','profiles'),'fixture role'),
                            docs,self.source.exact)
        return (rule,c.catalog_subjects(self.catalog,'dead-code',self.source,observation),
                c.field_subjects(self.catalog,self.source,observation),
                c.fixture_identity_subjects(self.catalog,self.source,observation),
                c.fixture_retention_subjects(self.catalog,self.source,observation))

    def test_a12_complete_pair_preserves_roles_and_refuses_cross_generations(self):
        old=self.generation(self.old,self.old_guide); before=self.read()
        current=self.generation(self.new,self.new_guide); after=self.read()
        self.assertEqual(before,after)
        self.assertTrue(after[0]); self.assertTrue(all(rows for rows,_ in after[1:]))
        self.assertEqual(after[1][0]['remaining-executable-applicability'][2]['result'],'UNKNOWN')
        self.assertEqual(after[2][0]['catalog-unmeasured-contract'][2]['result'],'UNKNOWN')
        self.assertEqual(after[3][0]['fixture-sensitivity-unmeasured'][2]['result'],'UNKNOWN')
        for path in self.new:
            for bad in (dict(mode='100644',oid=self.old[path]),dict(mode='100644',oid='f'*40),
                        dict(mode='100755',oid=self.new[path]),None):
                with self.subTest(path=path,bad=bad), patch.dict(current):
                    if bad is None: current.pop(path)
                    else: current[path]=bad
                    self.assertFalse(c.fixture_reader_pins(current))
                    self.assertEqual(c.catalog_subjects(self.catalog,'dead-code',self.source,observation),({},()))
                    self.assertEqual(c.field_subjects(self.catalog,self.source,observation),({},()))
                    self.assertEqual(c.fixture_identity_subjects(self.catalog,self.source,observation),({},()))
                    self.assertEqual(c.fixture_retention_subjects(self.catalog,self.source,observation),({},()))
                    self.assertIsNone(c.catalog_rule(self.catalog,('tools/fixtures/run.py',1,('families','fixtures','profiles'),'fixture role'),
                        {self.catalog:self.body.decode().splitlines(),'tools/fixtures/run.py':['catalog.json']},current))
        with patch.dict(current,{self.guide:exact({self.guide:self.old_guide})[self.guide]}):
            self.assertEqual(c.fixture_retention_subjects(self.catalog,self.source,observation),({},()))
        with patch.dict(current,{self.catalog:dict(mode='100644',oid='f'*40)}):
            self.assertFalse(c.fixture_reader_pins(current))
        self.assertEqual(self.read(),after)
        self.source.exact=old
        self.assertEqual(self.read(),before)

    def test_dependency_field_requires_one_complete_adopted_reader_generation(self):
        from itertools import product
        runner='tools/qualification/eveos_timed_qualification_execution.py'
        adapter='tools/dex/qualification_evidence.py'
        log='tools/dex/qualification_log_evidence.py'
        keys=(runner,adapter,log)
        approved={
            ('ba2366f6853a63149965b94d3c7fd4fc9e8a7c63','dcca2376f7c99b29993f7da7342fccccb925e648','6791ce3e6c4e92ca2b198c1f6b5b394910c6602a'),
            ('a8a84305aa9d54a096befc44098956930773773a','dcca2376f7c99b29993f7da7342fccccb925e648','ae7668022735901da52690ae160674efcc101026')}
        approved.add(tuple(c._VISIBLE_ROLE_READERS[k] for k in keys))
        retained={c._EVIDENCE:'13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0',c.POLICY:self.policy}
        def observe():
            return c.field_subjects(c._EVIDENCE,self.source,observation)
        for pins in product(*(sorted({g[i] for g in approved}|{c._ROLE_READERS[k]}) for i,k in enumerate(keys))):
            if pins==tuple(c._ROLE_READERS[k] for k in keys): continue  # Legacy adapter has its own contract.
            current=exact({**retained,**dict(zip(keys,pins))})
            self.source.exact=current
            with self.subTest(pins=pins):
                if pins not in approved:
                    self.assertEqual(observe(),({},()))
                    continue
                rows,inputs=observe()
                self.assertEqual(set(inputs),set(current))
                self.assertEqual(rows['catalog-field-bind-evidence-inputs'][2]['result'],'PASS')
                self.assertEqual(rows['catalog-unmeasured-contract'][2]['result'],'UNKNOWN')
                for key in (*keys,c._EVIDENCE):
                    for bad in (None,dict(current[key],mode='100755'),dict(current[key],oid='f'*40)):
                        with patch.dict(current):
                            if bad is None: current.pop(key)
                            else: current[key]=bad
                            self.assertEqual(observe(),({},()))
                self.assertEqual(observe(),(rows,inputs))

    def test_a12_written_assertions_bind_exact_test_and_evaluators(self):
        current=self.generation(self.new,self.new_guide)
        current.update(exact({c._FIXTURE_ASSERTION_TEST:self.new_test,**self.policies}))
        written=c.fixture_written_subjects(self.source,observation,self.profiles)
        self.assertEqual(set(written),{
            'fixture-written-ordered-overlap-CatalogTests.test_dedup',
            'fixture-written-ordered-profile-CatalogTests.test_context_profile'})
        self.assertTrue(all('Execution and sensitivity remain unverified.' in row[2]['reason'] for row in written.values()))
        for name in (c._FIXTURE_ASSERTION_TEST,*self.policies):
            for bad in (dict(mode='100644',oid='f'*40),dict(mode='100755',oid=current[name]['oid']),None):
                with self.subTest(name=name,bad=bad),patch.dict(current):
                    if bad is None: current.pop(name)
                    else: current[name]=bad
                    self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
        with patch.dict(current,{c._FIXTURE_ASSERTION_TEST:dict(mode='100644',oid=c._FIXTURE_ASSERTION_REVISION)}):
            self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
        self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),written)
        for revision in ('9b83c1b12be90bae08fcc0b306afe75e4e9d73d2', '982ad2cc3bee77b9936de90f7cec8c4a9c222bcf'):
            successor=dict(self.policies, **{c._FIXTURE_ASSERTION_POLICIES[1]:revision})
            current.update(exact(successor))
            self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),written)
            for name in (c._FIXTURE_ASSERTION_TEST,*successor):
                for bad in (dict(mode='100644',oid='f'*40),dict(mode='100755',oid=current[name]['oid']),None):
                    with self.subTest(successor=name,bad=bad),patch.dict(current):
                        if bad is None: current.pop(name)
                        else: current[name]=bad
                        self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
            with patch.dict(current,{c._FIXTURE_ASSERTION_POLICIES[1]:dict(mode='100644',oid='ed0e8d7222eef7467ae38f01bd183dccebc8c0cc')}):
                self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
            with patch.dict(current,{c._FIXTURE_ASSERTION_TEST:dict(mode='100644',oid=c._FIXTURE_ASSERTION_REVISION)}):
                self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
            for name in self.new:
                with patch.dict(current,{name:dict(mode='100644',oid=self.old[name])}):
                    self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),{})
        current.update(exact(self.policies))
        self.assertEqual(c.fixture_written_subjects(self.source,observation,self.profiles),written)

    def test_a12_fragmentation_requires_full_a4_successor_tuple(self):
        catalogs={self.catalog:self.revision,c._PLAN:'24a8e53d5d029cb4a65776f19b34668a447b96e2',
                  c._EVIDENCE:'13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0',
                  'package.json':'53256b7987210240c882b8a1503638eab166aa66',c.POLICY:self.policy}
        for pins in (c._ROLE_READERS,c._A4_ROLE_READERS,{**c._A4_ROLE_READERS,**self.new}):
            self.source.exact=exact({**catalogs,**pins})
            result,inputs=c.fragmentation_subjects(self.catalog,self.source,observation)
            self.assertEqual(sum(row[2]['result']=='PASS' for row in result.values()),3)
            self.assertEqual(result['complete-cross-owner-settlement'][2]['result'],'UNKNOWN')
            self.assertEqual(set(inputs),set(self.source.exact))
        current=self.source.exact
        for name in (*c._A4_ROLE_READERS,self.catalog,c._PLAN,c._EVIDENCE,'package.json'):
            for bad in (dict(mode='100644',oid='f'*40),dict(mode='100755',oid=current[name]['oid']),None):
                with self.subTest(name=name,bad=bad),patch.dict(current):
                    if bad is None: current.pop(name)
                    else: current[name]=bad
                    self.assertEqual(c.fragmentation_subjects(self.catalog,self.source,observation),({},()))
        for name in self.new:
            with patch.dict(current,{name:dict(mode='100644',oid=self.old[name])}):
                self.assertEqual(c.fragmentation_subjects(self.catalog,self.source,observation),({},()))
        for name,value in c._A4_ROLE_OVERRIDES.items():
            with patch.dict(current,{name:dict(mode='100644',oid=c._ROLE_READERS[name])}):
                self.assertEqual(c.fragmentation_subjects(self.catalog,self.source,observation),({},()))

    def test_historical_route_exclusion_is_not_renewed_by_runner_update(self):
        for pins in _ROUTE_DATA_PIN_SETS:
            self.assertTrue(registered_route_premises(exact(pins)))
        historical=exact(_ROUTE_DATA_PIN_SETS[-1])
        selector='tools/qualification/eveos_affected_selection.py'
        # A9 already changed the selector; neither A9 nor A12 has an approved exclusion tuple.
        a9={**historical,selector:dict(mode='100644',oid='cc6816575e9986af380158b9a1e82022712e72b4')}
        self.assertFalse(registered_route_premises(a9))
        self.assertFalse(registered_route_premises({**a9,**exact(self.new)}))
        self.assertFalse(registered_route_premises({**historical,**exact(self.new)}))
        self.assertTrue(registered_route_premises(historical))
