"""Ordinary scoped review transport controls; no real authority or assessment."""
import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cell_review import canonical, sha
from governed_subjects import EFFECT_UNIT, SUCCESSOR_CASE_BLOB, SUCCESSOR_CASE_BLOBS
import scorecard_scoped as scoped
from dex import add_reviewed_read_arguments


class ScopedReviewRead(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.repo=self.root/'checkout'; self.repo.mkdir()
        self.directory=self.root/'review'; self.directory.mkdir()
        self.authority=self.root/'authority.json'; self.inputs=self.root/'inputs.json'
        self.actor=dict(producer='fixture-producer',reviewer='fixture-reviewer')
        self.coords=dict(commit='1'*40,tree='2'*40,ledgerSha256='3'*64)
        self.target=dict(id=scoped.CELL,path=scoped.TEST_PATH,revision=SUCCESSOR_CASE_BLOB,mode='100644')
        self.deps={p:dict(mode='100644',oid='5'*40) for p in scoped.REVIEW_DEPS}
        self.deps[scoped.TEST_PATH]['oid']=SUCCESSOR_CASE_BLOB
        self.row=dict(id=scoped.CELL,kind=scoped.REVIEW_KIND,unit='governed-effect-command-tuple',
            units=[EFFECT_UNIT],applicability='applicable',analyzer='tools/dex/scorecard_scoped.py',dependencies=self.deps)
        self.request=dict(schema=scoped.READ_SCHEMA,**self.coords,target=self.target,
            evaluatorPins={p:self.deps[p] for p in scoped.PIN_PATHS},ledger=str(self.root/'ledger.json'),
            artifact=str(self.root/'artifact.json'),artifactSha256='6'*64,
            reference=[str(self.root/'reference.json'),'7'*64],namedBinding=[str(self.repo/'report.json'),'8'*64,'9'*64],
            commandBinding=[str(self.root/'commands.json'),'a'*64],decisionBinding=[str(self.root/'decision.json'),'b'*64])
        Path(self.request['artifact']).write_bytes(b'fixture-only')
        self.evidence=dict(**self.coords,cell=scoped.CELL,case='fixture-exact-case',scopeSha256='c'*64,
            reportSha256='8'*64,sidecarSha256='9'*64,controlSha256='d'*64,logs={'healthy':'e'*64})
        self.claim=dict(id=scoped.CELL,kind=scoped.REVIEW_KIND,scopeFingerprint=sha(canonical(self.row)),
            decisionSha256='b'*64,evidence=self.evidence)
        self.result=dict(schema='eveos.dex.scoped-command-attestation-preview.v1',evidence=copy.deepcopy(self.evidence),
            decisionSha256='b'*64,previewOnly=True,result='UNKNOWN',sensitivity='NOT_SETTLED',landingAuthorized=False,
            authorityAttestation='NOT_ESTABLISHED_BY_DIGESTS_OR_ACTOR_LABELS')
        self.scope=dict(schema='eveos.dex.review-scope.v1',**self.coords,scopes=[self.row])
        self.review=dict(schema='eveos.dex.independent-cell-review.v2',**self.coords,**self.actor,cells=[])
        self.auth=dict(schema='eveos.dex.review-authority.v1',**self.coords,**self.actor)
        self.seal()
        # The existing preview is deliberately a fixture boundary here. Its actual
        # command/log/receipt tests remain separate; no source-only test grants authority.
        self.dependency_mock=patch.object(scoped,'_review_dependencies',return_value=copy.deepcopy(self.deps))
        self.preview_mock=patch.object(scoped,'consume_attestation_preview',return_value=self.result)
        self.dependency=self.dependency_mock.start(); self.addCleanup(self.dependency_mock.stop)
        self.preview=self.preview_mock.start(); self.addCleanup(self.preview_mock.stop)

    def write(self,path,value):
        raw=canonical(value); path.write_bytes(raw); return sha(raw)

    def seal(self):
        self.input_pin=self.write(self.inputs,self.request)
        scope_pin=self.write(self.directory/'scope.json',self.scope)
        self.review['scopeSha256']=scope_pin; self.auth['scopeSha256']=scope_pin
        self.review['witnesses']={'observations.json':self.write(self.directory/'observations.json',dict(
            schema='eveos.dex.review-observations.v1',scopeSha256=scope_pin,observations=[self.claim]))}
        self.review_pin=self.write(self.directory/'review.json',self.review)
        self.auth['reviewSha256']=self.review_pin; self.authority_pin=self.write(self.authority,self.auth)

    def call(self,**overrides):
        args=dict(repo=self.repo,inputs=self.inputs,inputs_pin=self.input_pin,directory=self.directory,
            review_pin=self.review_pin,authority_file=self.authority,authority_pin=self.authority_pin,actors=self.actor)
        return scoped.read_reviewed(**dict(args,**overrides))

    def test_exact_envelope_and_external_origin_hold(self):
        r=self.call(); self.assertEqual(r['reviewEnvelope']['state'],'EXACT_PINNED_ENVELOPE_VERIFIED')
        self.assertEqual(r['reviewEnvelope']['trustedOrigin'],'EXTERNAL_OPERATOR_AUTHENTICATION_REQUIRED')
        self.assertEqual(r['authorityAttestation'],'NOT_ESTABLISHED_BY_DIGESTS_OR_ACTOR_LABELS')
        self.assertEqual((r['result'],r['sensitivity'],r['landingAuthorized']),('UNKNOWN','NOT_SETTLED',False))
        self.preview.assert_called_once()

    def test_registered_maintenance_blob_needs_its_own_exact_target_pin(self):
        former, maintenance=SUCCESSOR_CASE_BLOBS
        self.assertEqual(former,SUCCESSOR_CASE_BLOB)
        self.target['revision']=maintenance; self.seal()
        with self.assertRaisesRegex(ValueError,'revision differs from pinned input'):
            self.call()
        self.preview.assert_not_called()
        self.deps[scoped.TEST_PATH]['oid']=maintenance
        self.dependency.return_value=copy.deepcopy(self.deps)
        self.request['evaluatorPins'][scoped.TEST_PATH]=self.deps[scoped.TEST_PATH]
        self.claim['scopeFingerprint']=sha(canonical(self.row))
        self.seal()
        self.assertEqual(self.call()['result'],'UNKNOWN')
        self.assertEqual(self.preview.call_args.args[7],self.target)

    def test_separate_pins_required(self):
        for field in ('inputs_pin','review_pin','authority_pin'):
            for bad in ('',None,'0'*64):
                with self.subTest(field=field,bad=bad), self.assertRaises(ValueError): self.call(**{field:bad})
        self.preview.assert_not_called()

    def test_actor_mismatch_self_approval_and_admission_refused(self):
        for actor in (dict(producer='other',reviewer='fixture-reviewer'),dict(producer='same',reviewer='SAME')):
            with self.subTest(actor=actor),self.assertRaises(ValueError): self.call(actors=actor)
        self.auth.update(cohortAuthoritySchema='eveos.dex.cohort-admission-authority.v1'); self.seal()
        with self.assertRaises(ValueError): self.call()
        self.preview.assert_not_called()

    def test_scope_and_dependency_mismatches_refused(self):
        for field,value in [('commit','0'*40),('tree','0'*40),('ledgerSha256','0'*64)]:
            with self.subTest(field=field):
                before=self.review[field]; self.review[field]=value; self.auth[field]=value; self.scope[field]=value; self.seal()
                with self.assertRaises(ValueError): self.call()
                self.review[field]=self.auth[field]=self.scope[field]=before; self.seal()
        for field,value in [('id','foreign'),('kind','test-vitality'),('units',[]),('dependencies',{})]:
            with self.subTest(field=field):
                before=self.row[field]; self.row[field]=value; self.claim['scopeFingerprint']=sha(canonical(self.row)); self.seal()
                with self.assertRaises(ValueError): self.call()
                self.row[field]=before; self.claim['scopeFingerprint']=sha(canonical(self.row)); self.seal()
        self.preview.assert_not_called()

    def test_target_and_input_evaluator_pins_refused(self):
        for field,value in [('id','other'),('path','other.py'),('revision','0'*40),('mode','100755')]:
            old=self.target[field]; self.target[field]=value; self.seal()
            with self.subTest(field=field),self.assertRaises(ValueError): self.call()
            self.target[field]=old; self.seal()
        for key in scoped.PIN_PATHS:
            old=self.request['evaluatorPins'][key]; self.request['evaluatorPins'][key]=dict(mode='100644',oid='0'*40); self.seal()
            with self.subTest(key=key),self.assertRaises(ValueError): self.call()
            self.request['evaluatorPins'][key]=old; self.seal()
        self.preview.assert_not_called()

    def test_witness_tuple_and_decision_mismatch(self):
        for field in tuple(self.evidence):
            with self.subTest(field=field):
                old=self.evidence[field]; self.evidence[field]='mismatch'; self.seal()
                with self.assertRaises(ValueError): self.call()
                self.evidence[field]=old; self.seal()
        self.claim['decisionSha256']='0'*64; self.seal()
        with self.assertRaises(ValueError): self.call()
        self.claim['decisionSha256']='b'*64; self.seal()
        self.assertEqual(self.call()['result'],'UNKNOWN')

    def test_scope_never_accepts_whole_closure_or_changed_readback(self):
        self.review['cells']=[{'id':scoped.CELL}]; self.seal()
        with self.assertRaises(ValueError): self.call()
        self.review['cells']=[]; self.seal()
        for field,value in [('result','PASS'),('sensitivity','SETTLED'),('landingAuthorized',True),('previewOnly',False)]:
            old=self.result[field]; self.result[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError): self.call()
            self.result[field]=old
        self.assertEqual(self.call()['sensitivity'],'NOT_SETTLED')

    def test_refuses_aliased_or_changed_inputs(self):
        with self.assertRaises(ValueError): self.call(authority_file=self.directory/'review.json')
        self.request['decisionBinding'][0]=self.request['commandBinding'][0]; self.seal()
        with self.assertRaises(ValueError): self.call()
        self.request['decisionBinding'][0]=str(self.root/'decision.json'); self.seal()
        def mutate(*args):
            self.authority.write_bytes(b'changed'); return self.result
        self.preview.side_effect=mutate
        with self.assertRaises(ValueError): self.call()

    def test_scope_is_not_a_full_clause_review(self):
        from cell_review_policy import index_scopes
        with self.assertRaises(ValueError): index_scopes(self.scope,{scoped.CELL:self.target},self.deps,{})

    def test_ordinary_dispatch_preserves_explicit_pin_arguments(self):
        parser=argparse.ArgumentParser(); add_reviewed_read_arguments(parser.add_subparsers(dest='command',required=True))
        argv=['advisory-scoped-effect','--repo',str(self.repo),'--inputs',str(self.inputs),'--evidence',str(self.directory),
              '--authority',str(self.authority),'--inputs-sha256',self.input_pin,'--review-sha256',self.review_pin,
              '--authority-sha256',self.authority_pin,'--producer',self.actor['producer'],'--reviewer',self.actor['reviewer']]
        self.assertEqual(scoped.reviewed_read_command(parser.parse_args(argv))['result'],'UNKNOWN')
        with self.assertRaises(SystemExit): parser.parse_args(argv[:-2])


    def test_review_dependencies_real_git(self):
        # A disposable synthetic Git population tests the real object reader.
        # No actual repository, authority or native run is modified.
        import cell_review_policy
        self.dependency_mock.stop()
        scoped.git(self.repo,'init','-q','--template=')
        scoped.git(self.repo,'config','core.autocrlf','false')
        for rel in scoped.REVIEW_DEPS:
            path=self.repo/rel; path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(('# disposable fixture '+rel+'\n').encode())
        scoped.git(self.repo,'add','--all')
        tree=scoped.git(self.repo,'write-tree').decode().strip()
        commit=scoped.git(self.repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                          'commit-tree',tree,'-m','synthetic dependency fixture').decode().strip()
        policy=self.repo/'tools/dex/cell_review_policy.py'
        with patch.object(cell_review_policy,'__file__',str(policy)):
            deps=scoped._review_dependencies(self.repo,commit,tree)
            self.assertEqual(set(deps),set(scoped.REVIEW_DEPS))
            with self.assertRaises(ValueError): scoped._review_dependencies(self.repo,commit,'0'*40)
            for rel in scoped.REVIEW_DEPS:
                path=self.repo/rel; raw=path.read_bytes(); path.write_bytes(raw+b'# wrong\n')
                with self.subTest(rel=rel),self.assertRaises(ValueError): scoped._review_dependencies(self.repo,commit,tree)
                path.write_bytes(raw)
            self.assertEqual(scoped._review_dependencies(self.repo,commit,tree),deps)

    def test_native_cli_wrong_input(self):
        # Full native CLI dispatch, not a replacement View. The mismatched pin
        # must stop before graph construction or receipt verification.
        cmd=[sys.executable,'-B',str(Path(__file__).with_name('dex.py')),'advisory-scoped-effect',
             '--repo',str(self.repo),'--inputs',str(self.inputs),'--evidence',str(self.directory),
             '--authority',str(self.authority),'--inputs-sha256','0'*64,'--review-sha256',self.review_pin,
             '--authority-sha256',self.authority_pin,'--producer',self.actor['producer'],'--reviewer',self.actor['reviewer']]
        result=subprocess.run(cmd,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertIn('Pinned artifact hash mismatch: inputs.json',result.stderr)
        self.assertEqual(result.stdout,'')


if __name__=='__main__': unittest.main()
