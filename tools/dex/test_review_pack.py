"""Review pack closure, queue stamps, and no self-issued scores."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid
from cell_review import CLAUSES, canonical, read_bounded, sha
from ledger import seed
from review_pack import run
from review_pack_measurement import ANALYZER_FILES, measure_review_scopes
from snapshot import git, snapshot

class ReviewPackTest(unittest.TestCase):
    def test_candidates_and_cursor_are_bound_to_exact_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root/'repo'
            repo.mkdir()
            git(repo,'init','--quiet')
            for path,text in {'primary.js':'const x=1;\n','equivalent.js':'const x=1;\n',
                              'test_runner.py':'# primary.js\n','guide.md':'See primary.js.\n'}.items():
                (repo/path).write_text(text, encoding='utf-8')
            git(repo,'add','.')
            git(repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--quiet','-m','Review pack fixture')
            commit,tree,entries = snapshot(repo)
            ledger = root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})))
            selected = ['primary.js','equivalent.js']
            first = run(repo,commit,ledger,selected,None,1,root/'first')
            raw = (root/'first'/'observations.jsonl').read_bytes()
            row = json.loads(raw)
            self.assertEqual(first['artifactHashes']['observations.jsonl'],sha(raw))
            self.assertEqual(row['sameObjectPaths'],['equivalent.js'])
            self.assertEqual(row['literalReferenceCandidates']['documentation'],['guide.md'])
            self.assertEqual(row['literalReferenceCandidates']['tests'],['test_runner.py'])
            self.assertEqual(set(row['clauses']),CLAUSES)
            self.assertEqual(set(row['clauses'].values()),{'AWAITING_INDEPENDENT_SCOPE'})
            self.assertEqual(first['healthScoresIssued'],0)
            second = run(repo,commit,ledger,selected,first['nextCursor'],2,root/'second')
            self.assertEqual(second['index'],1)
            self.assertEqual(second['remaining'],0)
            with self.assertRaisesRegex(ValueError,'Stale or invalid'):
                run(repo,commit,ledger,selected[::-1],first['nextCursor'],1,root/'wrong')
            with self.assertRaisesRegex(ValueError,'unknown path'):
                run(repo,commit,ledger,['missing.js'],None,1,root/'missing')

    def test_statement_units_cover_exact_python_and_js_subscopes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root/'repo'
            repo.mkdir()
            git(repo,'init','--quiet')
            paths = ['owner.py','owner.mjs','secret.mjs','style.css']
            for path, source in zip(paths, (
                'def run():\n    return 1\n    print("committed")\n',
                'export function run() { return 1; report("committed"); }\n',
                'function run() { return 1; report("private"); }\n',
                'body { color: white }\n'
            )):
                (repo/path).write_text(source, encoding='utf-8')
            git(repo,'add','.')
            git(repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--quiet','-m','Statement scopes')
            commit,tree,entries = snapshot(repo)
            ledger = root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})))
            (repo/'owner.py').write_text('print("unstaged")',encoding='utf-8')
            parser = Path(os.environ['DEX_TEST_PARSER'])
            first = run(repo,commit,ledger,paths,None,2,root/'first',flow_parser=parser)
            evidence = (root/'first'/'observations.jsonl').read_bytes()
            self.assertNotIn(b'committed',evidence)
            for ordinal, raw in enumerate(evidence.splitlines()):
                row = json.loads(raw)
                measured = row['statementUnits']
                self.assertEqual(row['path'],paths[ordinal])
                self.assertEqual((measured['sites'],measured['provenUnreachableSites'],measured['unknownSites']),(2,1,1))
                self.assertEqual([unit['observation'] for unit in measured['units']],['UNRESOLVED','DIRECTLY_UNREACHABLE'])
                self.assertFalse(measured['wholeClauseDenominatorVerified'])
                self.assertEqual(row.pop('rowSha256'),sha(canonical(row)))
            with self.assertRaisesRegex(ValueError,'Stale or invalid'):
                run(repo,commit,ledger,paths,first['nextCursor'],2,root/'stale')
            second = run(repo,commit,ledger,paths,first['nextCursor'],2,root/'second',flow_parser=parser)
            rows = [json.loads(line) for line in (root/'second'/'observations.jsonl').read_bytes().splitlines()]
            self.assertEqual(rows[0]['statementUnits']['limitation'],'sensitive-name-metadata-only')
            self.assertEqual(rows[1]['statementUnits']['state'],'NOT_APPLICABLE')
            self.assertEqual(second['healthScoresIssued'],0)
            bad_parser = root/'bad.js'
            bad_parser.write_text('untrusted',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Parser hash mismatch'):
                run(repo,commit,ledger,paths,None,1,root/'wrong-parser',flow_parser=bad_parser)

    def test_reviewer_resolves_same_units_from_exact_analyzer_tree(self):
        from cell_review_policy import index_scopes
        from cohort_packet import POLICY, ROLE_PLAN, prepare, verified_packet
        from cohort_populations import POLICY as POPULATION_POLICY, STATEMENTS

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root/'source'
            repo.mkdir()
            git(repo,'init','--quiet')
            tool_folder = repo/'tools'/'dex'
            tool_folder.mkdir(parents=True)
            for name in ANALYZER_FILES:
                (tool_folder/name).write_bytes(Path(__file__).with_name(name).read_bytes())
            for name in (*POLICY,POPULATION_POLICY):
                (repo/name).write_bytes((Path(__file__).resolve().parents[2]/name).read_bytes())
            (repo/'owner.py').write_text('def owner():\n    raise ValueError()\n    report()\n',encoding='utf-8')
            git(repo,'add','.')
            git(repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--quiet','-m','Pinned analyzer')
            commit,tree,entries = snapshot(repo)
            ledger = seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})
            cid = next(row['id'] for row in ledger['records'] if row['path']=='owner.py')
            scope = {'scopes':[{'id':cid,'basis':{}}]}
            parser = Path(os.environ['DEX_TEST_PARSER'])
            with self.assertRaisesRegex(ValueError,'pinned flow parser'):
                measure_review_scopes(repo,entries,ledger,scope,None)
            exact = measure_review_scopes(repo,entries,ledger,scope,parser)
            self.assertEqual(exact[cid]['measurement']['provenUnreachableSites'],1)
            (repo/'owner.py').write_text('report()',encoding='utf-8')
            self.assertEqual(measure_review_scopes(repo,entries,ledger,scope,parser),exact)
            missing_analyzer = [entry for entry in entries if not entry.path.endswith('/flow_sensor.cjs')]
            with self.assertRaisesRegex(ValueError,'does not match reviewed tree'):
                measure_review_scopes(repo,missing_analyzer,ledger,scope,parser)
            clauses = {kind:dict(applicability='eligible' if kind=='dead-code' else 'undetermined',
                evidence=['owner.py'],denominator='Native statement units or unresolved population.',
                counterevidence='Only the fixture statement footprint is established.') for kind in CLAUSES}
            plan = dict(schema=ROLE_PLAN,cohort='statement-cohort',producer='fixture-producer',
                        cells=[dict(path='owner.py',role='Synthetic Python owner.',criticality='normal',clauses=clauses)])
            plan_path, ledger_path, packet_dir = root/'plan.json',root/'ledger.json',root/'packet'
            plan_path.write_bytes(canonical(plan))
            ledger_path.write_bytes(canonical(ledger))
            packet = prepare(repo,commit,ledger_path,plan_path,packet_dir,None,flow_parser=parser)
            dead_code = packet['cells'][0]['clauses']['dead-code']
            self.assertEqual(dead_code['populationMethod'],STATEMENTS)
            self.assertEqual([row['result'] for row in dead_code['observations'].values()],['UNKNOWN','FAIL'])
            self.assertEqual(packet['readyForReviewCells'],0)
            _, scopes = verified_packet(repo,commit,ledger_path,packet_dir,sha(canonical(packet)),flow_parser=parser)
            records = {row['id']:row for row in ledger['records']}
            objects = {row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
            verified = index_scopes(scopes,records,objects,exact)[cid,'dead-code']
            self.assertEqual(verified['units'],['statement-1','statement-2'])
            from scorecard import proposed_scopes
            proposal=root/'scorecard-proposal.json'
            proposal.write_bytes(canonical(dict(scopes,schema='eveos.dex.review-scope-proposal.v1')))
            observed=proposed_scopes(repo,entries,ledger,sha(ledger_path.read_bytes()),proposal,parser)
            self.assertEqual(observed[cid,'dead-code']['directUnreachabilityWitnesses'],1)
            self.assertEqual(observed[cid,'dead-code']['unresolvedReachability'],1)
            self.assertEqual(len(scopes['scopes']),1)
            clauses['dead-code']['observations'] = {'statement-2':dict(result='PASS',reason='Contradicts the fixture witness.')}
            plan_path.write_bytes(canonical(plan))
            with self.assertRaisesRegex(ValueError,'contradicts native'):
                prepare(repo,commit,ledger_path,plan_path,root/'false-producer',None,flow_parser=parser)

    def test_native_doc_exclusion_rejects_literal_executable_consumer(self):
        from cohort_packet import POLICY, ROLE_PLAN, packet_for
        from cohort_populations import POLICY as POPULATION_POLICY
        from test_dex import GenesisContract

        fixture=GenesisContract(); self.addCleanup(fixture.doCleanups); fixture.setUp()
        own=Path(__file__).resolve().parents[2]
        for path in set(POLICY)|{POPULATION_POLICY,'tools/dex/invalidation.py','tools/dex/documentation_observations.py','tools/dex/markdown_fragments.py'}:
            fixture.write(path,(own/path).read_bytes())
        guide='docs/README.md'
        selected=dict(applicability='not-applicable',reason='documentation-excluded-from-executable-scope',
                       evidence=[guide],denominator='This plain document has no executable statement population.',
                       counterevidence='A source consumer or embedded executable content requires a separate scope.')
        clauses={kind:dict(method='unestablished-population',applicability='undetermined',evidence=[guide],
                           denominator='Outside this applicability scope.',counterevidence='No independent result.') for kind in CLAUSES}
        clauses['dead-code']=selected
        plan=dict(schema=ROLE_PLAN,cohort='native-markdown-applicability',producer='fixture-producer',
                  cells=[dict(path=guide,role='Documentation applicability',criticality='unreviewed',clauses=clauses)])
        ledger=fixture.base/'exact-ledger.json'
        def current(label):
            fixture.git('add','.')
            fixture.git('commit','-qm',label)
            commit,tree,entries=snapshot(fixture.root)
            ledger.write_bytes(canonical(seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})))
            return commit
        baseline=current('Plain document and exact policies')
        _,scope=packet_for(fixture.root,baseline,ledger,plan)
        self.assertEqual(scope['scopes'][0]['applicability'],'not-applicable')
        self.assertIn('tools/dex/invalidation.py',scope['scopes'][0]['dependencies'])
        for bad, message in (([], 'plan must be a JSON object'), (dict(plan,cells=[None]), 'cells and clauses must be JSON objects'),
                             (dict(plan,cells=[dict(plan['cells'][0],clauses=dict(clauses, **{'dead-file':None}))]), 'cells and clauses must be JSON objects')):
            with self.assertRaisesRegex(ValueError,message):
                packet_for(fixture.root,baseline,ledger,bad)
        fixture.write(guide,b'---\nexecutable: unknown\n---\n# Heading\n')
        generated=current('Unsupported generated Markdown content')
        with self.assertRaisesRegex(ValueError,'Markdown exclusion premises'):
            packet_for(fixture.root,generated,ledger,plan)
        fixture.write(guide,b'# Docs\n')
        fixture.write('tools/compile_input.py',b"compile_markdown('../docs/README.md')\n")
        active=current('Literal reference in executable source')
        with self.assertRaisesRegex(ValueError,'Markdown exclusion premises'):
            packet_for(fixture.root,active,ledger,plan)

    def test_positive_review_input_continuity_and_unavailable_evidence(self):
        from advisory_health import independent_review_continuity, staged_review_reassessments
        kind='structural-hygiene'
        evidence=dict(dependencies={'producer.py':dict(mode='100644',oid='original')},
                      absentPaths=['override.py'])
        active=dict(id='guide',path='guide.md',mode='100644',revision='guide-body')
        proof=dict(coverage='COMPLETE',reviewedInputs=evidence)
        origin={'guide':dict(active,clauses={kind:{'independentScope':proof}})}
        producer=dict(id='producer',path='producer.py',mode='100644',revision='original')
        current={'guide':active,'producer':producer}
        def inspect(after,state,recheck):
            result=independent_review_continuity(origin,after)
            row,=result['observations']
            self.assertEqual((row['state'],result['reassessmentCandidates']),(state,recheck))
            self.assertFalse(row['reviewCarried'])
            self.assertFalse(row['isAdverse'])
        inspect(dict(current,other=dict(path='other.py',mode='100644',revision='new')),
                'HISTORICAL_REVIEW_NOT_RENEWED',[])
        inspect(dict(current,producer=dict(producer,revision='changed')),
                'HISTORICAL_REASSESSMENT_REQUIRED',['guide'])
        inspect(dict(current,override=dict(path='override.py',mode='100644',revision='present')),
                'HISTORICAL_REASSESSMENT_REQUIRED',['guide'])
        inspect(dict(current,producer=dict(producer,revision=None)),
                'HISTORICAL_DEPENDENCY_EVIDENCE_UNAVAILABLE',[])
        inspect({'different-id':active,'producer':producer},'HISTORICAL_TARGET_NOT_ACTIVE',[])
        checks,_=staged_review_reassessments(origin,[dict(id='override',path='override.py',kind='birth-proposal')])
        self.assertEqual(checks,[('guide','guide.md',kind)])
        proof.pop('reviewedInputs')
        inspect(current,'HISTORICAL_REVIEW_INPUTS_UNAVAILABLE',[])
        checks,unavailable=staged_review_reassessments(origin,[dict(id='producer',path='producer.py',kind='revision-proposal')])
        self.assertFalse(checks)
        self.assertEqual(unavailable,[dict(id='guide',clause=kind,state='HISTORICAL_REVIEW_INPUTS_UNAVAILABLE')])

    def test_verified_successor_reopens_independent_scope_after_restored_input(self):
        from cell_review_policy import AUTHORITY, SCHEMA, SCOPE, WITNESS
        from ledger_genesis import advance_draft
        from scorecard import run as scorecard, SIZE_POLICY
        from test_dex import GenesisContract

        fx=GenesisContract();self.addCleanup(fx.doCleanups);fx.setUp()
        from advisory import METHODS
        own=Path(__file__).resolve().parent
        for name in METHODS:
            fx.write('tools/dex/'+name,(own/name).read_bytes())
        fx.write(SIZE_POLICY,(own.parents[1]/SIZE_POLICY).read_bytes())
        fx.git('add','tools');fx.git('commit','-qm','Pin existing advisory evaluators')
        guide,source='docs/README.md','tools/demo/a.js'
        absent,unrelated='tools/demo/temporary.py','tools/demo/unrelated.py'
        original=(fx.root/source).read_bytes()
        commit,tree,entries=snapshot(fx.root)
        ids={e.path:str(uuid.uuid4()) for e in entries}
        ledger=fx.base/'baseline.json'
        ledger.write_bytes(canonical(seed(commit,tree,entries,ids)))
        oid={e.path:dict(oid=e.oid,mode=e.mode) for e in entries}
        common=dict(commit=commit,tree=tree,ledgerSha256=sha(ledger.read_bytes()))
        cid,kind=ids[guide],'structural-hygiene'
        row=dict(id=cid,kind=kind,applicability='eligible',unit='artifact-contract-subjects',
                 analyzer=guide,dependencies={path:oid[path] for path in (guide,source)},absentPaths=[absent],units=['organization'])
        from cell_review_policy import index_scopes
        for wrong in ([source], ['../temporary.py'], [absent,absent], [absent.replace('/',chr(92))], ['bad'+chr(0)+'name']):
            with self.subTest(absentPaths=wrong), self.assertRaisesRegex(ValueError,'Invalid scoped absent paths'):
                index_scopes(dict(scopes=[dict(row,absentPaths=wrong)]),{cid:dict(path=guide)},oid,{})
        scope=dict(schema=SCOPE,scopes=[row],**common)
        scope_sha=sha(canonical(scope))
        observation=dict(id=cid,kind=kind,scopeFingerprint=sha(canonical(row)),
                         results={'organization':'PASS'},disqualifying={})
        proof=dict(schema=WITNESS,scopeSha256=scope_sha,observations=[observation])
        review=dict(schema=SCHEMA,producer='fixture-producer',reviewer='fixture-reviewer',scopeSha256=scope_sha,**common,
                    witnesses={'observations.json':sha(canonical(proof))},
                    cells=[dict(id=cid,criticality='normal',clauses=[
                        dict(kind=kind,witness='observations.json',claimSha256=sha(canonical(observation)))])])
        review_pin=sha(canonical(review))
        owner=dict(schema=AUTHORITY,producer=review['producer'],reviewer=review['reviewer'],
                   scopeSha256=scope_sha,reviewSha256=review_pin,**common)
        review_dir=fx.base/'independent';review_dir.mkdir()
        for fname,data in [('scope',scope),('review',review),('authority',owner),('observations',proof)]:
            (review_dir/(fname+'.json')).write_bytes(canonical(data))
        before=fx.base/'original-scorecard'
        scorecard(fx.root,commit,ledger,before,advisory=True,
                  review_binding=(review_dir,review_pin,review_dir/'authority.json',sha(canonical(owner))))

        fx.git('rm','--',source);fx.git('commit','-qm','Retire exact input')
        remove=fx.base/'retirement'
        advance_draft(fx.root,ledger,common['ledgerSha256'],'HEAD',remove)
        previous=remove/'identity-ledger-draft.json'
        fx.write(source,original);fx.git('add',source);fx.git('commit','-qm','Restore exact input')
        restore=fx.base/'restoration'
        advance_draft(fx.root,previous,sha(previous.read_bytes()),'HEAD',restore,restorations=[(ids[source],source)])
        restored=restore/'identity-ledger-draft.json'
        for pathname in (absent,unrelated):
            fx.write(pathname,b'# transient exact presence\n')
        fx.git('add','--',absent,unrelated);fx.git('commit','-qm','Introduce two temporary inputs')
        birth=fx.base/'temporary-birth'
        advance_draft(fx.root,restored,sha(restored.read_bytes()),'HEAD',birth)
        previous=birth/'identity-ledger-draft.json'
        fx.git('rm','--',absent,unrelated);fx.git('commit','-qm','Retire temporary inputs')
        death=fx.base/'temporary-retirement'
        advance_draft(fx.root,previous,sha(previous.read_bytes()),'HEAD',death)
        latest=death/'identity-ledger-draft.json'
        self.assertEqual(next(row['oid'] for row in json.loads(latest.read_bytes())['records']
                              if row['id']==ids[source]),oid[source]['oid'])
        replay=[(folder,sha((folder/'summary.json').read_bytes())) for folder in (remove,restore,birth,death)]
        after=fx.base/'successor-scorecard'
        prior_link=(before,sha((before/'summary.json').read_bytes()))
        with patch('scorecard.read_bounded',wraps=read_bounded) as reads:
            endpoint=scorecard(fx.root,'HEAD',latest,fx.base/'endpoint-only',advisory=True,prior_path=ledger,
                               prior_scorecard_binding=prior_link)
        self.assertEqual(sum(call.args[0]==ledger.absolute() for call in reads.call_args_list),1)
        no_replay,=endpoint['historicalCohortContinuity']['independentReviewContinuity']['observations']
        self.assertEqual((no_replay['state'],no_replay['verifiedPresenceInputs']),('HISTORICAL_REVIEW_NOT_RENEWED',[]))
        summary=scorecard(fx.root,'HEAD',latest,after,advisory=True,prior_path=ledger,prior_replay=replay,
                          prior_scorecard_binding=prior_link)
        with_replay,=summary['historicalCohortContinuity']['independentReviewContinuity']['observations']
        self.assertEqual((with_replay['state'],with_replay['verifiedPresenceInputs'],with_replay['changedDependencies']),
                         ('HISTORICAL_REASSESSMENT_REQUIRED',sorted([source,absent]),[]))
        current=next(json.loads(line) for line in (after/'cell-scorecard.jsonl').read_bytes().splitlines()
                     if (b'"id":"'+cid.encode()+b'"') in line)
        self.assertIn('historical-independent-review-presence:'+kind,current['candidateImpactReasons'])
        self.assertNotIn('independentScope',current['clauses'][kind])
        self.assertEqual((current['qualification'],summary['completeCells']),('HELD',0))

        fx.write(unrelated,b'# next unrelated revision\n')
        fx.git('add','--',unrelated);fx.git('commit','-qm','Advance beyond the reviewed interruption')
        follow=fx.base/'follow-on'
        advance_draft(fx.root,latest,sha(latest.read_bytes()),'HEAD',follow)
        successor=fx.base/'follow-on-scorecard'
        continued=scorecard(fx.root,'HEAD',follow/'identity-ledger-draft.json',successor,advisory=True,prior_path=latest,
                            prior_scorecard_binding=(after,sha((after/'summary.json').read_bytes())))
        still_open,=continued['historicalCohortContinuity']['independentReviewContinuity']['observations']
        self.assertEqual((still_open['state'],still_open['verifiedPresenceInputs'],still_open['reviewCarried']),
                         ('HISTORICAL_REASSESSMENT_REQUIRED',sorted([source,absent]),False))
        later=next(json.loads(line) for line in (successor/'cell-scorecard.jsonl').read_bytes().splitlines()
                   if (b'"id":"'+cid.encode()+b'"') in line)
        self.assertIn('historical-independent-review-presence:'+kind,later['candidateImpactReasons'])
        self.assertNotIn('independentScope',later['clauses'][kind])
        self.assertEqual(still_open['origin'],dict(commit=commit,scorecardSha256=prior_link[1],
                                                  binding='REVIEW_SOURCE_SCORECARD'))
        from advisory_health import retain_pending_independent_reviews
        no_transfer=retain_pending_independent_reviews(dict(observations=[]),summary,
                             {'replacement-id':later},commit='successor',scorecard='pinned')
        self.assertEqual(no_transfer['reassessmentCandidates'],[])
        separate=dict(still_open,prior=dict(still_open['prior'],reviewSha256='f'*64))
        distinct=retain_pending_independent_reviews(dict(observations=[separate]),summary,{cid:later},
                                                   commit='successor',scorecard='pinned')
        self.assertEqual(len(distinct['observations']),2)

        from advisory_query import View, compare
        earlier_view=View(fx.root,'HEAD^',after,sha((after/'summary.json').read_bytes()))
        follow_view=View(fx.root,'HEAD',successor,sha((successor/'summary.json').read_bytes()))
        ordinary=compare(fx.root,earlier_view,follow_view)
        target=next(item for item in ordinary['candidateImpacts'] if item['id']==cid)
        self.assertEqual(target['reasons'],['historical-independent-review-presence:'+kind])
        self.assertEqual(ordinary['semanticReuseApproved'],0)
        self.assertEqual(target['independentReassessments'],later['independentReassessments'])
        self.assertEqual(target['independentReassessments'][0]['obligationSha256'],still_open['obligationSha256'])
        self.assertEqual(json.loads((successor/'relationship-review-queues.json').read_bytes())['historical-independent-reassessment'],[cid])
        further={row['id']:row for row in follow_view.rows.values()}
        further[ids[source]]=dict(further[ids[source]],revision='a'*40)
        accumulated=retain_pending_independent_reviews(dict(observations=[]),continued,further,
                                                         commit='successor',scorecard='pinned')
        updated,=accumulated['observations']
        self.assertEqual(updated['changedDependencies'],[source])
        self.assertEqual(updated['verifiedPresenceInputs'],sorted([source,absent]))
        self.assertFalse(updated['reviewCarried'])
        from index_admission import preview_index
        fx.write(unrelated,b'# staged unrelated\n');fx.git('add','--',unrelated)
        staged=preview_index(fx.root,follow_view,follow_view.commit,follow_view.tree)
        self.assertNotIn(cid,{row['id'] for row in staged['affectedCandidates']})
        fx.write(source,b'# staged bound change\n');fx.git('add','--',source)
        staged=preview_index(fx.root,follow_view,follow_view.commit,follow_view.tree)
        target=next(item for item in staged['affectedCandidates'] if item['id']==cid)
        self.assertIn('historical-independent-review-input:'+kind,target['reasons'])
        match,=target['stagedReviewInputs']
        self.assertEqual((match['priorObligationSha256'],match['stagedInputs']),(still_open['obligationSha256'],[source]))
        self.assertEqual(staged['qualification'],'NOT_QUALIFIED')

        from cell_review_policy import REASSESSMENT_PINS, score_scope
        fx.git('commit','-qm','Improve the bound contract after independent recheck')
        repaired=fx.base/'later-reviewed-revision'
        follow_ledger=follow/'identity-ledger-draft.json'
        advance_draft(fx.root,follow_ledger,sha(follow_ledger.read_bytes()),'HEAD',repaired)
        latest_ledger=repaired/'identity-ledger-draft.json'
        latest_commit,latest_tree,entries=snapshot(fx.root)
        latest_objects={entry.path:dict(oid=entry.oid,mode=entry.mode) for entry in entries}
        snapshot_binding=dict(commit=latest_commit,tree=latest_tree,ledgerSha256=sha(latest_ledger.read_bytes()))
        new_row=dict(row,dependencies={path:latest_objects[path] for path in row['dependencies']})
        new_scope=dict(scope,scopes=[new_row],**snapshot_binding)
        new_scope_pin=sha(canonical(new_scope))
        proposed=scorecard(fx.root,'HEAD',latest_ledger,fx.base/'recheck-proposal',advisory=True,
            prior_path=follow_ledger,prior_scorecard_binding=(successor,sha((successor/'summary.json').read_bytes())))
        exact_obligation,=proposed['historicalCohortContinuity']['independentReviewContinuity']['observations']
        self.assertNotEqual(exact_obligation['obligationSha256'],still_open['obligationSha256'])
        link=dict({key:still_open['prior'][key] for key in REASSESSMENT_PINS},
                  obligationSha256=exact_obligation['obligationSha256'],rationale='Rechecked the precise guide obligation and all bound source presence premises.')
        adverse=dict(observation,scopeFingerprint=sha(canonical(new_row)),results={'organization':'FAIL'},
                     disqualifying={'organization':'broken-required-contract'},reassesses=[link])
        with self.assertRaisesRegex(ValueError,'needs complete current scoped observations'):
            score_scope(new_row,dict(adverse,results={'organization':'UNKNOWN'},disqualifying={}))
        with self.assertRaisesRegex(ValueError,'Invalid historical reassessment link'):
            score_scope(new_row,dict(adverse,reassesses=[link,link]))
        scope_doc=dict(proof,observations=[adverse],scopeSha256=new_scope_pin)
        new_refs=[dict(id=cid,criticality='normal',clauses=[
            dict(kind=kind,witness='observations.json',claimSha256=sha(canonical(adverse)))])]
        new_review=dict(review,scopeSha256=new_scope_pin,cells=new_refs,**snapshot_binding,
                        witnesses={'observations.json':sha(canonical(scope_doc))})
        new_review_pin=sha(canonical(new_review))
        new_owner=dict(owner,scopeSha256=new_scope_pin,reviewSha256=new_review_pin,**snapshot_binding)
        updated_dir=fx.base/'successor-review'; updated_dir.mkdir()
        for name,value in [('scope',new_scope),('review',new_review),('authority',new_owner),('observations',scope_doc)]:
            (updated_dir/(name+'.json')).write_bytes(canonical(value))
        evaluated=scorecard(fx.root,'HEAD',latest_ledger,fx.base/'reassessed',advisory=True,
            prior_path=follow_ledger,prior_scorecard_binding=(successor,sha((successor/'summary.json').read_bytes())),
            review_binding=(updated_dir,new_review_pin,updated_dir/'authority.json',sha(canonical(new_owner))))
        discharged=evaluated['historicalCohortContinuity']['independentReviewContinuity']
        resolved,=discharged['observations']
        self.assertEqual((resolved['state'],resolved['resolvedBy']['reviewSha256'],resolved['resolvedBy']['currentAdverse']),
                         ('HISTORICAL_REASSESSMENT_RESOLVED',new_review_pin,True))
        self.assertEqual((resolved['prior']['reviewSha256'],resolved['reviewCarried']), (review_pin,False))
        self.assertEqual((discharged['reassessmentCandidates'],evaluated['completeCells']), ([],0))
        pinned=fx.base/'reassessed'
        latest_view=View(fx.root,'HEAD',pinned,sha((pinned/'summary.json').read_bytes()))
        current_scope=latest_view.rows[cid]['clauses'][kind]['independentScope']
        self.assertEqual(current_scope['adverseReview']['subjects'],['organization'])
        self.assertEqual(latest_view.rows[cid]['qualification'],'HELD')
        from advisory_health import reassessment_covers_obligation
        current_inputs=current_scope['reviewedInputs']
        self.assertTrue(reassessment_covers_obligation(exact_obligation,current_inputs,link))
        for invalid in (dict(current_inputs,reviewPopulation={'units':[]}),dict(current_inputs,absentPaths=[])):
            self.assertFalse(reassessment_covers_obligation(exact_obligation,invalid,link))
        self.assertFalse(reassessment_covers_obligation(exact_obligation,current_inputs,
                                                       dict(link,obligationSha256=still_open['obligationSha256'])))
        two=dict(historicalCohortContinuity=dict(independentReviewContinuity=dict(observations=[still_open,separate])))
        blocked=retain_pending_independent_reviews(dict(observations=[]),two,latest_view.rows,
                                                     commit=follow_view.commit,scorecard=follow_view.scorecard_sha256)
        outcomes={item['prior']['reviewSha256']:item['state'] for item in blocked['observations']}
        self.assertEqual(outcomes,{review_pin:'HISTORICAL_REASSESSMENT_RESOLVED','f'*64:'HISTORICAL_REASSESSMENT_REQUIRED'})

if __name__=='__main__':
    unittest.main()
