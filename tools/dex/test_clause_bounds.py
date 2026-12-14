"""Focused tests for scoped evidence and declared roles."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
from clause_bounds import build, fingerprint, run
from clause_evidence import canonical, sha
from flow_evidence import bounded
from role_obligations import explicit_targets, registrations
from snapshot import snapshot


class CommandDeclarationBounds(unittest.TestCase):
    def test_dup_code_producer_reports_written_placement_without_qualifying_mixed_chunk(self):
        from types import SimpleNamespace
        from manifest_observations import (ASSET_ASSEMBLY, ASSET_OWNER, CHUNK_ASSEMBLY, CHUNK_LOADER,
            CHUNK_START, ENTRY_PAGE, POLICY as MANIFEST_POLICY, READERS, boot_population, declarations)
        from producer_methods import ProducerMethods

        early,late,first,mixed='early.js','late.js','first.js','mixed.js'
        reader,revision=READERS['script-chunk']
        route=(early,first,mixed,CHUNK_LOADER,ASSET_OWNER,reader)
        tags=[f'<script src="{path}"></script>' for path in route]
        exact={path:dict(mode='100644',oid=path) for path in (*route,late,'other.js',ENTRY_PAGE,MANIFEST_POLICY)}
        exact[reader]['oid']=revision
        documents={ENTRY_PAGE:tags,CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY,
                   first:(CHUNK_START+"['other.js']);").splitlines(),
                   mixed:(CHUNK_START+"['late.js','https://example.invalid/reference.js']);").splitlines()}
        early_row,late_row=(dict(id=path,path=path,advisory={'definitionOverlap':{'eligible':1,'withExactPeer':1}})
                            for path in (early,late))
        candidates=[dict(kind='exact-definition',members=[early,late])]
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(rows={early:early_row,late:late_row},group_membership={early:candidates,late:candidates})
        def assess(row):
            known=declarations(exact,documents)
            self.assertNotIn(mixed,known)
            methods.source=SimpleNamespace(exact=exact,asset_inventory=(known,boot_population(exact,documents,known)))
            return methods.partial(row,'dup-code')
        for row in (early_row,late_row):
            clause=assess(row)
            self.assertEqual(clause['observations']['written-placement-1']['result'],'PASS')
            self.assertTrue({early,late,mixed,reader,MANIFEST_POLICY,ENTRY_PAGE}<=set(clause['evidence']))
            for subject in ('candidate-definitions','whole-clause-closure'):
                self.assertEqual(clause['observations'][subject]['result'],'UNKNOWN')
        for page in ([tags[0].replace('></script>',' async></script>'),*tags[1:]],
                     [*tags[:2],'<script>ambiguousAssembly()</script>',*tags[2:]],
                     [*tags,f'<script src="./{late}"></script>'],
                     ['<base href="other/">',*tags],
                     [*tags,f'<script src="{late}"></script>']):
            documents[ENTRY_PAGE]=page
            self.assertNotIn('written-placement-1',assess(early_row)['observations'])
        documents[ENTRY_PAGE]=tags
        exact[reader]['oid']='0'*40
        self.assertNotIn('written-placement-1',assess(early_row)['observations'])

        from cohort_populations import Populations
        from cohort_packet import PURPOSES, ROLE_EVIDENCE_LIMIT
        exact[reader]['oid']=revision
        exact['other-late.js']=dict(mode='100644',oid='other-late.js')
        documents[mixed]=(CHUNK_START+"['late.js','other-late.js','https://example.invalid/reference.js']);").splitlines()
        methods.view.rows['other-late']=dict(path='other-late.js')
        candidates[0]['members'].append('other-late')
        clause=assess(early_row)
        self.assertIn('written-placement-2',clause['observations'])
        population=Populations.__new__(Populations)
        population.exact=exact
        self.assertIn('written-placement-2',population.semantic(clause['subjects'],PURPOSES['dup-code'])['units'])
        parts=[f'extra-{i}.js' for i in range(ROLE_EVIDENCE_LIMIT)]
        for i,part in enumerate(parts):
            asset=f'extra-asset-{i}.js'
            exact.update({name:dict(mode='100644',oid=name) for name in (part,asset)})
            documents[part]=(CHUNK_START+f"['{asset}']);").splitlines()
        documents[ENTRY_PAGE]=[*tags[:2],*(f'<script src="{part}"></script>' for part in parts),*tags[2:]]
        clause=assess(early_row)
        self.assertLessEqual(len(clause['evidence']),ROLE_EVIDENCE_LIMIT)
        self.assertNotIn('written-placement-1',clause['observations'])

    def test_outdated_code_distinguishes_distinct_written_routes_to_one_owner(self):
        from types import SimpleNamespace
        from cohort_packet import PURPOSES
        from cohort_populations import Populations
        from producer_methods import ProducerMethods
        methods=ProducerMethods.__new__(ProducerMethods)
        groups=[dict(kind='guarded-owner-route', members=['old','owner'], ownerRoute=dict(predecessor='old',
                 successor='owner',line=site,successorDefinitionLine=target,hasExplicitFallback=False)) for site,target in ((12,15),(30,48))]
        methods.view=SimpleNamespace(rows={'owner':{'path':'owner.js'}},group_membership={'old':groups},relationship_rows=lambda *_:())
        population=Populations.__new__(Populations)
        population.exact={p:{'mode':'100644'} for p in ('old.js','owner.js')}
        methods.source=SimpleNamespace(exact=population.exact)
        proposal=methods.partial(dict(id='old',path='old.js',advisory={}), 'outdated-code')
        self.assertEqual(len(population.semantic(proposal['subjects'],PURPOSES['outdated-code'])['units']),3)
        self.assertTrue(all(row['result']=='UNKNOWN' for row in proposal['observations'].values()))

    def test_guarded_main_declarations_are_positive_only(self):
        from documentation_observations import command_references

        path='tools/fixtures/run.py'
        exact={path:{'mode':'100644'}}
        # Check the maintained runner's real source without importing it or executing a fixture.
        root=Path(__file__).resolve().parents[2]
        real=(root/path).read_text(encoding='utf-8')
        line=f'python -B {path} plan --profile browser --unregistered'
        row,=command_references([line],exact,lambda _:real)
        self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),
                         (['--profile'],[],['--unregistered']))

        head="import argparse\ndef main():\n    p=argparse.ArgumentParser()\n"
        option="    p.add_argument('--profile')\n"
        parse="    args=p.parse_args()\n"
        guard="if __name__ == '__main__':\n    main()\n"
        positives=[head+option+parse+guard]
        unknown=[
            head+option+parse, head+parse+option+guard, head+option+parse+"    yield None\n"+guard,
            head+"    other=argparse.ArgumentParser()\n    other.add_argument('--profile')\n"+parse+guard,
            head+option+"    p=argparse.ArgumentParser()\n"+parse+guard,
            head+option+parse+'main=other\n'+guard,
            head+option+parse+'argparse=other\n'+guard,
            head+option+parse+'argparse.ArgumentParser=other\n'+guard,
            head+"    if condition:\n    "+option+parse+guard,
            head+option+parse+'from unrelated import *\n'+guard,
            head+option+parse+"if __name__ == '__main__':\n    other()\n",
        ]
        for observed,sources in ((['--profile'],positives),([],unknown)):
            for source in sources:
                with self.subTest(source=source):
                    row,=command_references([line],exact,lambda _:source)
                    self.assertEqual(row['observed'],observed)
                    self.assertEqual(row['absent'],[])
                    self.assertEqual(row['unconfirmed'],sorted({'--profile','--unregistered'}-set(observed)))

    def test_nested_owner_and_explicit_argparse_abbreviation_policy(self):
        from documentation_observations import command_references

        path='tools/nested.py'
        source=("import argparse\np=argparse.ArgumentParser()\ns=p.add_subparsers()\n"
                "a=s.add_parser('local')\nb=s.add_parser('remote')\n"
                "x=a.add_subparsers()\ny=b.add_subparsers()\n"
                "c=x.add_parser('inspect',allow_abbrev=False)\nd=y.add_parser('inspect')\n"
                "c.add_argument('--full','--all',type=int)\nd.add_argument('--timeout',type=int)\n")
        fixtures=[
            (source,'local inspect --all 2', ['--all'],[],[]),
            (source,'local inspect --ful 2', [],['--ful'],[]),
            (source,'remote inspect --all 2', [],['--all'],[]),
            (source,'remote inspect --time 2', [],[],['--time']),
            (source,'local --extra inspect --full 2', [],[],['--extra','--full']),
            (source+"c.add_argument('--all')\n",'local inspect --all 2',[],[],['--all']),
            (source.replace('allow_abbrev=False','allow_abbrev=False,allow_abbrev=True'),
             'local inspect --all 2',[],[],['--all']),
            (source.replace('type=int','type=custom'),'local inspect --all 2',[],[],['--all']),
        ]
        for statement,args,yes,no,unknown in fixtures:
            row,=command_references([f'python {path} {args}'],{path:{'mode':'100644'}},lambda _:statement+'p.parse_args()')
            self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),(yes,no,unknown),args)

    def test_documentation_producer_rechecks_only_selected_parser_observations(self):
        from types import SimpleNamespace
        from cohort_populations import Populations
        from producer_methods import ProducerMethods
        from test_dex import GenesisContract

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path,guide='tools/selector.py','docs/commands.md'
        source=("import argparse\np=argparse.ArgumentParser()\ns=p.add_subparsers()\n"
                "a=s.add_parser('audit')\na.add_argument('--check')\n"
                "b=s.add_parser('record')\nb.add_argument('--seal')\np.parse_args()\n")
        fixture.write(path,source.encode())
        fixture.write(guide,f'python {path} audit --check yes\npython {path} audit --seal no\n'.encode())
        fixture.git('add','--',path,guide)
        fixture.git('commit','-qm','Track the documentation and separate command owners')
        from unittest.mock import patch
        from snapshot import git
        def evidence(*, too_large=False):
            _,_,entries=snapshot(fixture.root)
            native=SimpleNamespace(arguments=(fixture.root,),entries=entries,asset_manifest={},
                exact={e.path:dict(oid=e.oid,mode=e.mode) for e in entries})
            methods=ProducerMethods(native,SimpleNamespace(artifact=lambda _:b'{}'))
            with patch('producer_methods.git',wraps=git) as read:
                commands=methods.document_commands(guide)
            expected=[guide] if too_large else [guide,path]
            self.assertEqual([call.args for call in read.call_args_list],
                [(fixture.root,'cat-file','blob',native.exact[name]['oid']) for name in expected])
            return native,methods.documentation(dict(path=guide),commands=commands)

        native,prior=evidence()
        self.assertEqual({k:r['result'] for k,r in prior['observations'].items()},
                         {'documentation-accuracy':'UNKNOWN','cli-documentation-1':'PASS','cli-documentation-2':'FAIL'})
        population=Populations.__new__(Populations)
        population.exact=native.exact
        constructed=population.semantic(prior['subjects'],('independent-closure',),'documentation-vitality')
        self.assertIn(path,constructed['dependencies'])
        fixture.write(path,source.replace("'--seal'","'--attest'").encode())
        fixture.git('commit','-qam','Change an unrelated parser declaration')
        _,sibling=evidence()
        self.assertEqual(sibling['observations'],prior['observations'])
        fixture.write(path,source.replace("'--check'","'--audit-check'").encode())
        fixture.git('commit','-qam','Change the selected parser declaration')
        _,changed=evidence()
        self.assertEqual(changed['observations']['cli-documentation-1']['result'],'FAIL')
        self.assertEqual(changed['observations']['documentation-accuracy']['result'],'UNKNOWN')
        fixture.write(path,source.encode()+b'#'+b'x'*131072)
        fixture.git('commit','-qam','Oversized parser cannot supply documentation witness')
        _,limited=evidence(too_large=True)
        self.assertEqual(limited['observations']['cli-documentation-1']['result'],'UNKNOWN')

    def test_command_observation_cap_reports_omissions_and_pins_unparsed_owners(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from cohort_populations import Populations
        from producer_methods import ProducerMethods
        from snapshot import git
        from test_dex import GenesisContract

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        first,deferred,guide='tools/first.py','tools/deferred.py','docs/commands.md'
        parser=b"import argparse\np=argparse.ArgumentParser()\np.add_argument('--valid')\np.parse_args()\n"
        fixture.write(first,parser); fixture.write(deferred,parser)
        valid=(f'python {first} --valid yes\n'*12).encode()
        fixture.write(guide,valid)
        fixture.git('add','--',first,deferred,guide)
        fixture.git('commit','-qm','Exactly twelve eligible references')
        def collect():
            _,_,entries=snapshot(fixture.root)
            source=SimpleNamespace(arguments=(fixture.root,),entries=entries,asset_manifest={},
                exact={e.path:dict(oid=e.oid,mode=e.mode) for e in entries})
            methods=ProducerMethods(source,SimpleNamespace(artifact=lambda _:b'{}'))
            with patch('producer_methods.git',wraps=git) as reads:
                commands=methods.document_commands(guide)
            self.assertEqual([call.args[-1] for call in reads.call_args_list],
                             [source.exact[name]['oid'] for name in (guide,first)])
            return source,methods.documentation(dict(path=guide),commands=commands)

        _,complete=collect()
        self.assertNotIn('cli-documentation-population',complete['observations'])
        fixture.write(guide,valid+f'python {deferred} --unknown yes\n'.encode())
        fixture.git('commit','-qam','A thirteenth contradictory option is not measured')
        before,bounded=collect()
        outcomes=bounded['observations']
        self.assertEqual([outcomes[f'cli-documentation-{i}']['result'] for i in range(1,13)],['PASS']*12)
        self.assertEqual(outcomes['cli-documentation-population']['result'],'UNKNOWN')
        self.assertIn('1 eligible references were not assessed',outcomes['cli-documentation-population']['reason'])
        self.assertEqual(outcomes['cli-documentation-deferred-owner-1']['result'],'UNKNOWN')
        scope=Populations.__new__(Populations);scope.exact=before.exact
        self.assertIn(deferred,scope.semantic(bounded['subjects'],('independent-closure',),'documentation-vitality')['dependencies'])
        fixture.write(deferred,parser.replace(b'--valid',b'--unknown'))
        fixture.git('commit','-qam','Revise a known but unassessed command owner')
        after,still_bounded=collect()
        self.assertNotEqual(before.exact[deferred],after.exact[deferred])
        self.assertEqual(still_bounded['observations'],outcomes)

        from documentation_observations import command_references
        owners=[f'tools/deferred_{n:02}.py' for n in range(13)]
        available={path:dict(mode='100644') for path in [first,*owners]}
        lines=[f'python {first} --valid yes']*12+[f'python {owner} --bad yes' for owner in owners]
        reads=[]
        with_prior=command_references(lines,available,lambda p:reads.append(p) or parser.decode(),document=guide)
        self.assertEqual(reads,[first])
        held=[row for row in with_prior if row.get('subject','').startswith('cli-documentation-deferred-owner')]
        self.assertEqual([row['path'] for row in held],owners[:12])
        aggregate,=[row for row in with_prior if row.get('subject')=='cli-documentation-population']
        self.assertIn('12 of 13 deferred owners are bound',aggregate['unconfirmed'][0])

    def test_subcommand_declarations_resolve_by_selected_owner_only(self):
        from documentation_observations import command_references

        path='tools/fixture.py'
        source=("import argparse\np=argparse.ArgumentParser()\np.add_argument('--root')\n"
                "s=p.add_subparsers(dest='task',required=True)\n"
                "a=s.add_parser('audit')\na.add_argument('--forms',action='store_true')\n"
                "b=s.add_parser('record')\nb.add_argument('--pin')\n")
        fixtures=[
            (source,'audit --forms', ['--forms'],[],[]),
            (source,'audit --pin', [],['--pin'],[]),
            (source,'record --pin item', ['--pin'],[],[]),
            (source,'record --root', [],['--root'],[]),
            (source,'audit --for', [],[],['--for']),
            (source,'unknown --pin item', [],[],['--pin']),
            (source,'--root item audit --forms', [],[],['--forms','--root']),
            (source+"a.add_argument('tail',nargs=argparse.REMAINDER)\n",'audit object --extension',[],[],['--extension']),
            (source+"a=install(a)\n",'audit --forms',[],[],['--forms']),
            (source.replace("s=p.add_subparsers","p.add_argument('first')\ns=p.add_subparsers"),'audit --forms',[],[],['--forms']),
            (source.replace("s.add_parser('audit')","s.add_parser('audit',aliases=['inspect'])"),'audit --forms',[],[],['--forms']),
        ]
        for statement,args,yes,no,unknown in fixtures:
            with self.subTest(args=args,statement=statement):
                row,=command_references([f'python {path} {args}'],{path:{'mode':'100644'}},lambda _: statement+'p.parse_args()')
                self.assertEqual((row['observed'],row['absent'],row['unconfirmed']),(yes,no,unknown))

    def test_forwarded_remainder_does_not_create_an_absent_option_finding(self):
        import argparse
        from documentation_observations import command_references

        path='tools/launcher.py'
        parser=argparse.ArgumentParser(exit_on_error=False)
        parser.add_argument('--label')
        parser.add_argument('task')
        parser.add_argument('tail',nargs=argparse.REMAINDER)
        self.assertEqual(parser.parse_args(['run','--draft']).tail,['--draft'])
        self.assertIsNone(parser.parse_args(['run','--label=okay']).label)
        self.assertEqual(parser.parse_args(['--label=--draft','run']).label,'--draft')
        for mode in ("'...'",'argparse.REMAINDER'):
            source=("import argparse\np=argparse.ArgumentParser()\np.add_argument('--label')\n"
                    f"p.add_argument('task')\np.add_argument('tail',nargs={mode})\np.parse_args()")
            lines=[f'python {path} run --draft',f'python {path} --label="--draft" run',
                   f'python {path} --draft run',f'python {path} run -- --draft']
            rows=command_references(lines,{path:{'mode':'100644'}},lambda _: source)
            self.assertEqual([(r['line'],r['observed'],r['absent'],r['unconfirmed']) for r in rows],
                             [(1,[],[],['--draft']),(2,['--label'],[],[]),(3,[],[],['--draft'])])


class SupersessionBounds(unittest.TestCase):
    def test_deprecation_does_not_merge_successor_fallback_and_retirement_evidence(self):
        from types import SimpleNamespace
        from producer_methods import ProducerMethods

        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(group_membership={'subject':[]},relationship_rows=lambda *_: [])
        row=dict(id='subject',path='tools/sample.js',advisory=dict(deprecationLines=[34]))
        clause=methods.partial(row,'outdated-code')
        self.assertEqual(clause['applicability'],'undetermined')
        self.assertEqual({key:item['result'] for key,item in clause['observations'].items()},
                         {key:'UNKNOWN' for key in ('deprecation-declaration','replacement-contract',
                                                    'fallback-necessity','whole-clause-closure')})


def bundles(entries, commit='a'*40, tree='b'*40):
    cr=[]; rr=[]; fr=[]
    for i,e in enumerate(entries):
        base=dict(id='cell-'+str(i),path=e.path,revision=e.oid,mode=e.mode,category='source-candidate')
        evidence=dict(revision=e.oid,snapshot=tree)
        fp=sha(canonical(evidence))
        cr.append(dict(**base,evidence=evidence,evidenceFingerprint=fp,qualification='NOT_QUALIFIED',partition='source',
            clauses={k:dict(score=None) for k in ('dead-file','dead-code','dup-code','outdated-code')},
            reviewFlags=['no-detected-functional-connection'],duplicationObservation=dict(priority='NO_MATCH_DETECTED',
            eligibleDefinitions=1,matchingDefinitions=0,structuralOverlapPercent=0.0,exactObjectPeer=False)))
        rr.append(dict(**base,cellEvidence=fp,qualification='NOT_QUALIFIED',healthScore=None,redundancyScore=None,candidateGroups=0,triagedGroups=0))
        f=dict(**base,priorCellEvidence=fp,qualification='NOT_QUALIFIED',healthScore=None,deadCodeScore=None,
            snapshot=tree,analyzerFingerprint='test-analyzer',language='javascript',partition='source',
            flow=bounded(dict(state='MEASURED',sites=2,witnesses=[])))
        f['evidenceFingerprint']=fingerprint(f);fr.append(f)
    result=[]; prior=None
    for rows,schema,name in zip((cr,rr,fr),('eveos.dex.clause-evidence.v1','eveos.dex.review-workbench.v1','eveos.dex.direct-flow.v1'),
            ('clause-evidence.jsonl','cell-review-progress.jsonl','flow-evidence.jsonl')):
        artifacts={name:b''.join(canonical(r) for r in rows)}
        if rows is fr:artifacts['unreachable-review.json']=canonical([])
        s=dict(schema=schema,commit=commit,tree=tree,records=len(rows),healthScoresIssued=0,healthScore=None,
            qualification='NOT_QUALIFIED',artifactHashes={n:sha(v) for n,v in artifacts.items()})
        if prior:s['priorEvidenceFingerprint']=prior
        if rows is fr:s['analyzerFingerprint']='test-analyzer'
        s['evidenceFingerprint']=fingerprint(s);prior=s['evidenceFingerprint'];result.append((s,artifacts,rows))
    return result


class Tests(unittest.TestCase):
    def setUp(self):
        from snapshot import Entry
        self.entries=[Entry('package.json','100644','blob','c'*40,1),Entry('a.js','100644','blob','d'*40,1)]
        self.b=bundles(self.entries)
        self.raw=b'{"scripts":{"smoke:a":"node a.js","also":"node a.js"}}'

    def test_node(self):self.assertEqual(explicit_targets('node a.js --flag'),[(0,'node','a.js')])
    def test_python(self):self.assertEqual(explicit_targets('python -B tools/a.py'),[(0,'python','tools/a.py')])
    def test_chain(self):self.assertEqual(explicit_targets('npm run x && node a.js'),[(1,'node','a.js')])
    def test_node_test(self):self.assertEqual(len(explicit_targets('node --test a.js b.mjs')),2)
    def test_explicit_node_reporter_does_not_hide_registered_tests(self):
        self.assertEqual(explicit_targets('node --test --test-reporter=tap a.js b.mjs'),
                         [(0,'node','a.js'),(0,'node','b.mjs')])
        self.assertEqual(explicit_targets('node --test --test-reporter=./local.cjs a.js'),[])

    def test_complex(self):
        for s in ('node "a.js"','node $FILE','node a.js; rm x','echo a | node a.js','node a.js &&','cd sub && node a.js','echo a.js'):
            self.assertIsNone(explicit_targets(s))
    def test_unsupported(self):
        for s in ('node --test --test-name-pattern a.js','python -m unittest a.py','node ../a.js','node /a.js','node -e a.js'):
            self.assertEqual(explicit_targets(s),[])
    def test_no_duplicates(self):
        with self.assertRaises(ValueError):build(*self.b,raw_manifest=b'{"scripts":{"x":"node a.js","x":"node a.js"}}')
    def test_multiple_roles(self):
        rows,roles,tasks,s=build(*self.b,raw_manifest=self.raw)
        self.assertEqual((len(roles),s['registeredRoleCells']), (2,1))
        a=next(r for r in rows if r['path']=='a.js')
        self.assertEqual(a['clauses']['dead-file']['state'],'REGISTERED_ROLE_RETAIN_PENDING_REVIEW')
        self.assertFalse(a['clauses']['dead-file']['executionProven'])
        self.assertNotIn(a['id'],tasks['missing-connection-investigation'])
        self.assertIn(a['id'],tasks['missing-connection-with-registered-role'])
    def test_unknown_not_dead(self):
        rows,_,_,s=build(*self.b)
        self.assertEqual(s['registeredRoleCells'],0)
        self.assertTrue(all(r['healthScore'] is None and all(v['score'] is None for v in r['clauses'].values()) for r in rows))
        self.assertEqual(rows[0]['clauses']['dead-code']['possibleReachabilityPercent'],[0,100])
    def test_unresolved_target(self):
        _,roles,_,s=build(*self.b,raw_manifest=b'{"scripts":{"x":"node missing.js"}}')
        self.assertEqual(roles,[]);self.assertEqual(s['roleStats']['unresolvedTargets'],1)
    def test_symlink(self):
        from snapshot import Entry
        b=bundles([self.entries[0],Entry('a.js','120000','blob','d'*40,1)])
        self.assertEqual(build(*b,raw_manifest=self.raw)[1],[])
    def test_tampered_flow(self):
        self.b[2][2][0]['flow']['minimumUnreachablePercent']=100
        with self.assertRaises(ValueError):build(*self.b)
    def test_injected_score(self):
        self.b[1][2][0]['healthScore']=100
        with self.assertRaises(ValueError):build(*self.b)
    def test_wrong_revision(self):
        self.b[1][2][0]['revision']='e'*40
        with self.assertRaises(ValueError):build(*self.b)
    def test_duplicate_identity(self):
        self.b[1][2][1]['id']=self.b[1][2][0]['id']
        with self.assertRaises(ValueError):build(*self.b)
    def test_chain_mismatch(self):
        self.b[2][0]['priorEvidenceFingerprint']='x'
        with self.assertRaises(ValueError):build(*self.b)
    def test_determinism(self):self.assertEqual(build(*self.b,raw_manifest=self.raw),build(*self.b,raw_manifest=self.raw))
    def test_immutable_manifest(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t); repo=root/'repo';repo.mkdir()
            def g(*a):subprocess.run(['git','-C',str(repo),*a],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            g('init');g('config','user.email','fixture@example.invalid');g('config','user.name','Fixture')
            (repo/'package.json').write_bytes(self.raw);(repo/'a.js').write_text('function a() {}')
            g('add','.');g('commit','-m','fixture')
            commit,tree,entries=snapshot(repo);b=bundles(entries,commit,tree);paths=[]
            for i,(s,artifacts,_) in enumerate(b):
                p=root/f'{i}.zip';paths.append(p)
                with zipfile.ZipFile(p,'w') as z:
                    z.writestr('receipt.json',canonical(dict(summary=s)))
                    z.writestr('assessment/summary.json',canonical(s))
                    for n,v in artifacts.items():z.writestr('assessment/'+n,v)
            (repo/'package.json').write_text('{"scripts":{}}')
            result=run(repo,*paths,root/'out')
            self.assertEqual(result['registeredRoleCells'],1)
            self.assertEqual(result['roleStats']['explicitRegistrations'],2)


if __name__=='__main__':unittest.main(verbosity=2)
