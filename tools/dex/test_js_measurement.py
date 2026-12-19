"""Run against the exact bundled parser; synthetic Git corpus only."""
import copy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from advisory_source import SourceInventory
from js_measurement import measure, sha, PARSER_SHA
from snapshot import snapshot
FUNC='''function calculate(items) {
 const result = [];
 for (const item of items) {
  if (item > 0) result.push(item * 2);
  else result.push(0);
 }
 return result;
}
'''
class Tests(unittest.TestCase):
    def test_markdown_advisory_comment_roles_keep_raw_and_material_occurrences(self):
        from unittest.mock import patch
        from invalidation import markdown_applicability, markdown_consumers
        from markdown_reference_evidence import markdown_consumer_roles
        from snapshot import git
        owners=('invalidation.py','markdown_reference_evidence.py','js_measurement.py','flow_sensor.cjs')
        with tempfile.TemporaryDirectory() as location:
            repo=Path(location).resolve()
            git(repo,'init','--template=','-q')
            for opts in [('user.name','Fixture'),('user.email','fixture@example.invalid'),('commit.gpgsign','false')]:
                git(repo,'config',*opts)
            for name in owners:
                relative=Path('tools/dex')/name
                (repo/relative).parent.mkdir(parents=True,exist_ok=True)
                (repo/relative).write_bytes(Path(__file__).with_name(name).read_bytes())
            for name, content in {'Guide.md':'# Guide\n','Mixed.js':'const x="ðŸ˜€Guide.md"; // Guide.md\n',
                    'Text.js':'// Guide.md\n','Read.mjs':'import fs from "node:fs"; fs.readFileSync("Guide.md");\n',
                    'Invalid.js':'const broken=; // Guide.md\n','Shebang.js':'#!/usr/bin/env Guide.md\n','external.py':'print("Guide.md")\n'}.items():
                (repo/name).write_bytes(content.encode('utf-8'))
            (repo/'other').mkdir()
            (repo/'other'/'Guide.md').write_text('# Other',encoding='utf-8')
            git(repo,'add','.')
            git(repo,'commit','-qm','Exact advisory fixtures')
            commit,_,entries=snapshot(repo)
            exact={e.path:dict(oid=e.oid,mode=e.mode) for e in entries}
            proof=markdown_consumer_roles(repo,commit,'Guide.md',self.parser,32)
            raw=markdown_applicability(repo,commit,commit,'Guide.md',exact,exact)['trackedLiteralConsumersAfter']
            self.assertEqual(proof['candidateSources'],raw)
            search={}
            self.assertEqual(markdown_consumers(repo,commit,'Guide.md',exact,_searches=search),raw)
            with patch('snapshot.subprocess.check_output',side_effect=AssertionError('repeat basename search')):
                self.assertEqual(markdown_consumers(repo,commit,'other/Guide.md',exact,_searches=search),{})
            pairs=[(r['source'],r['classification']) for r in proof['observations']]
            self.assertEqual(pairs,[('Invalid.js','UNKNOWN'),('Mixed.js','UNKNOWN'),('Mixed.js','PARSED_COMMENT_ONLY'),
                                    ('Read.mjs','UNKNOWN'),('Shebang.js','UNKNOWN'),('Text.js','PARSED_COMMENT_ONLY'),('external.py','UNKNOWN')])
            self.assertEqual([r['sourceObject'] for r in proof['observations']],[exact[p] for p,_ in pairs])
            self.assertEqual(proof['parserSha256'],PARSER_SHA)
            self.assertFalse(proof['wholeAssessmentCarried'])
            run = subprocess.run
            def duplicate_reply(command, *args, **kwargs):
                result = run(command, *args, **kwargs)
                if len(command)>1 and Path(command[1]).name=='flow_sensor.cjs':
                    replies = result.stdout.splitlines()
                    self.assertGreater(len(replies),1)
                    result.stdout = (replies[0]+b'\n')*len(replies)
                return result
            with patch('js_measurement.subprocess.run',side_effect=duplicate_reply):
                refused = markdown_consumer_roles(repo,commit,'Guide.md',self.parser,32)
            self.assertEqual([(r['source'],r['classification']) for r in refused['observations']],
                             [(p,'UNKNOWN') for p,_ in pairs])
            self.assertEqual(markdown_consumer_roles(repo,commit,'Guide.md',self.parser,32),proof)
            requested='tools/dex/flow_sensor.cjs'
            missing=[e for e in entries if e.path!=requested]
            from dataclasses import replace
            fallback=[replace(e,mode='120000') if e.path==requested else e for e in entries]
            for inventory in (missing,fallback):
                with patch('snapshot.snapshot',return_value=(commit,proof['tree'],inventory)):
                    unavailable=markdown_consumer_roles(repo,commit,'Guide.md',self.parser,32)
                self.assertEqual(unavailable['state'],'EVALUATOR_UNAVAILABLE')
                self.assertEqual(unavailable['unavailableEvaluators'],[requested])
                self.assertEqual(unavailable['observations'],[])
                self.assertFalse(unavailable['wholeAssessmentCarried'])
            capped=markdown_consumer_roles(repo,commit,'Guide.md',self.parser,1)
            self.assertEqual((capped['candidateSources'],capped['omitted']),(raw,6))
            (repo/'Text.js').write_bytes(b'const x="Guide.md";\n')
            git(repo,'add','Text.js')
            git(repo,'commit','-qm','Change exact source role')
            newer=markdown_consumer_roles(repo,'HEAD','Guide.md',self.parser,32)
            retained=next(r for r in newer['observations'] if r['source']=='Text.js')
            self.assertNotEqual(retained['sourceObject'],exact['Text.js'])
            self.assertEqual(retained['classification'],'UNKNOWN')
            wrong=repo/'wrong-acorn.js'; wrong.write_bytes(b'invalid')
            with self.assertRaisesRegex(ValueError,'parser hash mismatch'):
                markdown_consumer_roles(repo,commit,'Guide.md',wrong,32)
            with patch('markdown_reference_evidence.Path') as pretend:
                pretend.return_value.resolve.return_value.parents[2]=repo
                (repo/'tools/dex/flow_sensor.cjs').write_bytes(b'stale')
                self.assertEqual(markdown_consumer_roles(repo,commit,'Guide.md',self.parser,32)['state'],'EVALUATOR_MISMATCH')
    def test_written_order_preconditions_distinguish_presence_and_advisory_scope(self):
        from types import SimpleNamespace
        bad="assert(source.indexOf('first') < source.indexOf('second'));"
        cases={'unproved':bad, 'same':"assert(source.includes('first') && source.indexOf('first') < source.indexOf('second'));",
               'prior':"assert(source.includes('first'));\n"+bad,
               'chain':"assert(source.includes('first') && source.indexOf('first') < source.indexOf('second') && source.indexOf('second') < source.indexOf('third'));",
               'mismatch':"assert(other.includes('first'));\n"+bad,
               'interrupted':"assert(source.includes('first'));\nsource=replace(source);\n"+bad,
               'different-receiver':"assert(source.indexOf('first') < other.indexOf('second'));",
               'inert-comment':'// '+bad}
        with SourceInventory(self.parser) as probe:
            for key,text in cases.items():
                probe.observe(key,SimpleNamespace(path='tools/smoke/check.js'),None,text,[])
            probe.observe('non-test',SimpleNamespace(path='js/component.js'),None,bad,[])
            for key in ('same','prior','chain','different-receiver','inert-comment'):
                self.assertEqual(probe.cells[key]['writtenOrderPreconditionLeads'],[])
            self.assertNotIn('writtenOrderPreconditionLeads',probe.cells['non-test'])
            for key,line in (('unproved',1),('mismatch',2),('interrupted',3)):
                self.assertEqual(probe.cells[key]['writtenOrderPreconditionLeads'],[
                    dict(line=line,scope='DIRECT_LITERAL_INDEX_ORDER_PRECONDITION_LEAD',executionEstablished=False)])
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        cls.parser=Path(os.environ['DEX_TEST_PARSER'])
        files={'a.js':FUNC,'b.mjs':'// comment\n'+FUNC,'c.js':FUNC.replace('* 2','* 3'),
               'wrapped.js':'(function(){\n'+FUNC+'})();\n','test_a.js':FUNC,'invalid.js':'const =','empty.js':'',
               'tiny.js':'const n=1;', 'token_secret.js':FUNC,'vendor.js':FUNC,'doc.md':'x',
               'method.js':'const obj = { calculate(items) {\n'+FUNC.split('{',1)[1].rsplit('}',1)[0]+'} };',
               'assigned.js':'const calculate = '+FUNC.replace('function calculate','function').rstrip()+';',
               'nested.js':FUNC.replace('return result;', 'function inner() { '+FUNC.split('{',1)[1].rsplit('}',1)[0]+' } return result;'),
               'renamed.js':FUNC.replace('calculate','different'), 'script.cjs':FUNC}
        def git(*args):subprocess.run(['git','-C',str(cls.root),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        git('init','-q');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        for n,v in files.items():(cls.root/n).write_text(v,encoding='utf-8')
        git('add','.');git('commit','-qm','fixture')
        c,t,e=snapshot(cls.root);cls.entries=e;cls.rows=[]
        for x in e:
            category='test-candidate' if x.path=='test_a.js' else 'documentation' if x.path=='doc.md' else 'excluded-scope' if x.path=='vendor.js' else 'source-candidate'
            lane='test' if category=='test-candidate' else 'source' if category=='source-candidate' else None
            cls.rows.append(dict(id='id-'+x.path,path=x.path,revision=x.oid,mode=x.mode,category=category,partition=lane,
                exactObjectState='NOT_APPLICABLE' if not lane else 'EMPTY_NOT_MEASURED' if not x.size else 'MEASURED',
                evidenceFingerprint='fixture',qualification='NOT_QUALIFIED',redundancyScore=None,freshnessScore=None,outdatedScore=None))
        cls.prior=dict(commit=c,tree=t,records=len(e),evidenceFingerprint='fixture')
        cls.records,cls.groups,cls.summary=measure(cls.root,cls.rows,cls.prior,cls.parser)
        cls.by={p['path']:p for p in cls.records}
    def test_index_signal_replays_exact_bounded_predicate_with_separate_contract(self):
        from types import SimpleNamespace
        from advisory import candidates
        from advisory_reviews import build, compare_index_signal, INDEX_DOMAIN, SCHEMA
        writer = 'function publish(i,p) { window.indexGate = Number.isInteger(i) && i >= 0 && i < p.limit; }'
        reader = 'function receive(i,p) { if (window.indexGate === true) return i; return null; }'
        def group(producer=writer,consumer=reader):
            scripts={'writer.js':producer,'reader.js':consumer}
            with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
                for path,body in scripts.items():
                    inventory.observe(path,SimpleNamespace(path=path),{},body,())
            rows={p:dict(path=p,category='source-candidate',subsystem='fixture') for p in scripts}
            groups,_,_=candidates(rows,inventory.cells,{'groups':[]})
            return next(g for g in groups if g['kind']=='boolean-signal-contract')
        contract=dict(domain=INDEX_DOMAIN,requiredField='limit',upperInclusive=False)
        original=group()
        self.assertEqual(compare_index_signal(original,contract)['result'],'COMPATIBLE')
        diverges=compare_index_signal(group(writer.replace('<','<=')),contract)
        self.assertEqual((diverges['result'],diverges['witness']),
                         ('DIVERGENT',dict(index='configured-limit',producerAllows=True,consumerRequires=False)))
        self.assertEqual(compare_index_signal(original,dict(contract,requiredField='otherLimit'))['result'],'UNKNOWN')
        self.assertEqual(compare_index_signal(original,dict(contract,domain=None))['result'],'UNKNOWN')
        self.assertEqual(compare_index_signal(group(consumer=reader.replace('return i','return i+1')),contract)
                         ['result'],'UNKNOWN')
        split=compare_index_signal(group(consumer=reader.replace('window.','globalThis.')),contract)
        self.assertEqual(split['result'],'UNKNOWN')
        self.assertIn('same global receiver',split['reason'])
        self.assertEqual(compare_index_signal(group(producer=writer+' function extra() {}'),contract)
                         ['result'],'UNKNOWN')
        with self.assertRaisesRegex(ValueError,'Invalid index-signal'):
            compare_index_signal(original,dict(contract,upperInclusive='false'))
        interval = group('function offerShade(i,p) { window.indexGate = i >= 2 && i < p.limit; }')
        bounded = dict(requiredField='limit',upperInclusive=False,integerOnly=False,
                       lower=dict(value=1,inclusive=False),domain=dict(numeric='integer',limits=[3,7]))
        self.assertEqual(compare_index_signal(interval,bounded)['result'],'COMPATIBLE')
        self.assertEqual(compare_index_signal(interval,dict(bounded,domain=dict(numeric='fraction-unestablished',
                         limits=[3,7])))['result'],'UNKNOWN')
        numeric=compare_index_signal(interval,dict(bounded,domain=dict(numeric='finite-number',limits=[3,7])))
        self.assertEqual((numeric['result'],numeric['witness']['index']),('DIVERGENT',1.5))
        with self.assertRaisesRegex(ValueError,'Invalid bounded numeric'):
            compare_index_signal(interval,dict(bounded,domain=dict(numeric='finite-number',limits=[1,300])))
        names=original['members']
        case=dict(key='index-contract',clause='contract-divergence',candidateGroup=original['id'],
                  cells=[dict(path=n,revision='fixture-revision') for n in names],indexSignalContract='contract.json',
                  disposition='compatible-interface',confidence='bounded-static',criticality='unreviewed',
                  tests=[], **dict.fromkeys(('population','responsibilities','contracts','sideEffects',
                                           'platformLimits','uncertainty','nextAction'),'Bounded fixture scope.'))
        view=SimpleNamespace(commit='fixture',tree='fixture-tree',scorecard_sha256='pin',
             candidates={'groups':[original]},identify=lambda n:n,
             locate=lambda n:dict(id=n,path=n,revision='fixture-revision'),
             incoming={n:[] for n in names},memberships={n:[] for n in names},result=lambda **kw:kw)
        with tempfile.TemporaryDirectory() as scratch:
            r=Path(scratch).resolve()
            import json
            plan=r/'plan.json'
            payload=dict(schema=SCHEMA,commit=view.commit,tree=view.tree,scorecardSha256='pin',items=[case])
            premise=dict(schema='eveos.dex.index-signal-premise.v1',candidateGroup=original['id'],required=contract,
                         cellRevisions=[dict(id=n,revision='fixture-revision') for n in sorted(names)])
            def replay(doc):
                raw=json.dumps(doc).encode()
                (r/'contract.json').write_bytes(raw)
                case['proofs']=[dict(path='contract.json',sha256=sha(raw))]
                plan.write_text(json.dumps(payload),encoding='utf8')
                return build(self.root,view,plan,r)
            result=replay(premise)
            self.assertEqual(result['findings'][0]['indexSignalComparison']['result'],'COMPATIBLE')
            self.assertEqual((result['authority'],result['admission']),('PRODUCER_ADVISORY','HELD'))
            with self.assertRaisesRegex(ValueError,'exact group and revisions'):
                replay(dict(premise,cellRevisions=[]))
            with self.assertRaisesRegex(ValueError,'contradicts'):
                replay(dict(premise,required=dict(contract,requiredField='otherLimit')))
            case['indexSignalContract'] = contract
            with self.assertRaisesRegex(ValueError,'must name one pinned evidence'):
                replay(premise)
            del case['indexSignalContract']
            case['consumerPrerequisite']=dict(producer='writer.js',consumer='reader.js')
            relation=replay(premise)['findings'][0]['consumerPrerequisite']
            self.assertEqual((relation['kind'],relation['dependentExecution'],relation['durableAcknowledgement']),
                             ('necessary-prerequisite','NOT_INFERRED','NOT_INFERRED'))
            case['consumerPrerequisite']['consumer']='other.js'
            with self.assertRaisesRegex(ValueError,'two exact compatible interface roles'):
                replay(premise)
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def test_parser_pin(self):self.assertEqual(sha(self.parser.read_bytes()),PARSER_SHA)
    def test_coverage(self):self.assertEqual(len(self.records),len(self.rows))
    def test_comment(self):self.assertEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['b.mjs']['units'][0]['fingerprint'])
    def test_wrapper(self):self.assertEqual(self.by['wrapped.js']['units'][0]['fingerprint'],self.by['a.js']['units'][0]['fingerprint'])
    def test_behavior_change(self):self.assertNotEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['c.js']['units'][0]['fingerprint'])
    def test_rename_distinct(self):self.assertNotEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['renamed.js']['units'][0]['fingerprint'])
    def test_partition(self):self.assertEqual(self.by['test_a.js']['jsStructuralOverlapPercent'],0)
    def test_match(self):self.assertEqual(self.by['a.js']['jsStructuralOverlapPercent'],100)
    def test_method(self):self.assertEqual(self.by['method.js']['jsState'],'MEASURED')
    def test_assignment(self):self.assertEqual(self.by['assigned.js']['jsState'],'MEASURED')
    def test_nested(self):self.assertEqual(len(self.by['nested.js']['units']),1)
    def test_states(self):
        for n,s in [('invalid.js','PARSE_OR_BUDGET_UNAVAILABLE'),('tiny.js','NO_ELIGIBLE_DEFINITIONS'),('empty.js','EMPTY_NOT_MEASURED'),('token_secret.js','NOT_MEASURED'),('vendor.js','NOT_APPLICABLE')]:
            self.assertEqual(self.by[n]['jsState'],s);self.assertIsNone(self.by[n]['jsStructuralOverlapPercent'])
    def test_no_scores(self):self.assertTrue(all(p['redundancyScore'] is None and p['freshnessScore'] is None for p in self.records))
    def test_identity_mismatch(self):
        rows=copy.deepcopy(self.rows);rows[0]['revision']='bad'
        with self.assertRaises(ValueError):measure(self.root,rows,self.prior,self.parser)
    def test_duplicate(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows+[self.rows[0]],self.prior,self.parser)
    def test_dirty_isolation(self):
        p=self.root/'a.js';original=p.read_bytes()
        try:
            p.write_text('dirty',encoding='utf-8');self.assertEqual(measure(self.root,self.rows,self.prior,self.parser),(self.records,self.groups,self.summary))
        finally:p.write_bytes(original)
    def test_tampered_parser(self):
        p=self.root/'fake-parser.js';p.write_text('throw 1;')
        with self.assertRaises(ValueError):measure(self.root,self.rows,self.prior,p)

    def test_storage_inventory_reports_mutation_sites_without_keys(self):
        with SourceInventory(self.parser) as intake:
            result = intake.javascript('''
// localStorage.setItem('commented', 'secret')
localStorage.getItem('read-only');
window.localStorage['setItem']('literal-key', '');
globalThis.sessionStorage[operation]('computed-operation');
const store = transaction.objectStore('bookmarks');
store.put(next, key);
IDBStore.setIf(key, payload, witness);
window.EveCoreStorage.saveText(storageKey, '');
indexedDB.deleteDatabase('test-db');
delete localStorage[otherKey];
list.push('unrelated mutation');
''','.js','storage-fixture.js')
        observed = [(site['family'],site['operation'],site['dynamic']) for site in result['storageWrites']]
        self.assertEqual(observed,[('localStorage','setItem',False),('sessionStorage','computed-call',True),
                                   ('object-store-candidate','put',True),('IDBStore','setIf',True),
                                   ('EveCoreStorage','saveText',True),('indexedDB','deleteDatabase',False),
                                   ('localStorage','property-write',True)])
        self.assertNotIn('literal-key',str(result['storageWrites']))
        self.assertEqual(result['storageWrites'][0]['keySha256'],sha(b'literal-key'))

class WrittenLoaderSuccessorReview(unittest.TestCase):
    def test_exact_successor_restores_routes_without_expanding_authority(self):
        from test_loader_route_controls import test_exact_successor_restores_routes_without_expanding_authority
        test_exact_successor_restores_routes_without_expanding_authority(self)
        from test_loader_route_controls import test_parser_successor_binds_every_changed_chunk
        test_parser_successor_binds_every_changed_chunk(self)

class DeclarationPeerReview(unittest.TestCase):
    def setUp(self):
        from advisory_query import View
        from snapshot import Entry, git
        view=self.view=View.__new__(View)
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        view.repo=Path(temp.name)
        git(view.repo,'init','--template=','-q')
        view.rows,view.paths,view._file_use_entries={},{},{}
        view.summary={'advisory':{'omittedOversizedGroups':{'same-symbol':5,'exact-definition':1}}}
        for num,name in enumerate(('one','two','alpha','beta','gamma','delta'),1):
            path=name+'.js'
            data=(name+'\r\nline2\r\nline3').encode()
            (view.repo/path).write_bytes(data)
            revision=git(view.repo,'hash-object','-w','--no-filters',path).decode().strip()
            route=dict(reader='js/script-loader.js',scope='WRITTEN_LOADER_ROUTE_ONLY',assemblySha256='b'*64)
            if num<=2:
                route.update(role='declaration',firstOrdinal=1 if num==1 else 4,lastOrdinal=3 if num==1 else 5,
                             localhostCounts={'critical':2,'external':int(num==1)})
            else:
                owner='one' if num<5 else 'two'
                route.update(role='local-target',manifestOrdinal=num-2 if num<5 else num-1,
                             owner=owner+'.js',ownerRevision=view.rows[owner]['revision'],
                             earlierDirectOrdinal=19 if name=='alpha' else None)
            profile=dict(writtenLoaderRoute=route)
            if name!='beta':
                profile['definitionOverlap']=dict(eligible=1,withExactPeer=1)
            view.paths[path]=name
            view.rows[name]=dict(id=name,path=path,mode='100644',revision=revision,subsystem='demo',
                                 category='source-candidate',advisory=profile)
            view._file_use_entries[path]=Entry(path,'100644','blob',revision,len(data))
        view.nodes={i:dict(path=r['path'],mode=r['mode'],category=r['category'],oid=r['revision'],
                           coverage='candidate-analysis') for i,r in view.rows.items()}
        from unittest.mock import patch
        expected={(r['path'],r['revision']):copy.deepcopy(r['advisory']['writtenLoaderRoute']) for r in view.rows.values()}
        self.enterContext(patch('advisory_search.written_loader_routes',return_value=expected))
        names=['alpha','beta','gamma','delta']
        group=dict(id='g',kind='binding-name-independent-definition',members=names,
                   definitions=[dict(cell=key,symbol='new' if key=='gamma' else 'old',line=1,endLine=3)
                                for key in names])
        inside=dict(id='in',kind='exact-definition',members=names[:2],definitions=group['definitions'][:2])
        view.group_membership={name:[group] for name in names}
        view.group_membership['alpha'].append(inside)

    def test_multiple_targets_in_one_group_count_once_and_preserve_placement(self):
        view=self.view
        self.assertIsNone(view.declaration_peer_review('alpha',1))
        result=view.declaration_peer_review('one',1)
        self.assertEqual(result['groupCounts'],{'binding-name-independent-definition':1})
        self.assertEqual((result['localTargets'],result['externalLiterals'],result['targetsWithCrossOwnerPeers']),(2,1,2))
        self.assertEqual(result['targetsWithoutDefinitionEvidence'],1)
        self.assertEqual(result['globalOversizedOmissions'],{'exact-definition':1})
        first,other=result['examples'][0]['example']
        self.assertEqual((first['earlierDirectOrdinal'],other['reportedSite']['symbol']),(19,'new'))
        self.assertEqual(first['spanSha256'],sha(b'alpha\r\nline2\r\nline3'))
        self.assertFalse(result['examples'][0]['sameSourceLines'])
        self.assertEqual(other['ownerRevision'],view.rows['two']['revision'])
        held=view.declaration_peer_review('one',0)
        self.assertEqual((held['examples'],held['examplesOmitted']),([],1))
        self.assertEqual(held['semanticEquivalence'],'UNKNOWN')
        self.assertFalse(held['wholeClauseCarried'])

    def test_spans_use_committed_bytes_and_refuse_impossible_lines(self):
        view=self.view
        (view.repo/'alpha.js').write_bytes(b'unrelated')
        sites=view.group_membership['alpha'][0]['definitions']
        for site in sites:
            site.update(line=2,endLine=2)
        group=view.declaration_peer_review('one',1)['examples'][0]
        self.assertTrue(group['sameSourceLines'])
        self.assertEqual(group['example'][0]['spanSha256'],sha(b'line2\r\n'))
        for line in (True,0,4):
            sites[0].update(line=line,endLine=line)
            with self.assertRaisesRegex(ValueError,'outside'):
                view.declaration_peer_review('one',1)

    def test_peer_reads_preserve_native_graph_exclusions_before_batching(self):
        from unittest.mock import patch
        from awareness import review_entry
        from snapshot import Entry
        view=self.view
        view.nodes['beta']['coverage']='aggregate-budget-metadata-only'
        result=view.declaration_peer_review('one',0)
        self.assertEqual(result['missingDefinitionStates'],{'aggregate-budget-metadata-only':1})
        view.nodes['alpha']['coverage']='aggregate-budget-metadata-only'
        with patch('snapshot.batch_blobs',side_effect=AssertionError('unexpected source read')):
            with self.assertRaisesRegex(ValueError,'eligible source'):
                view.declaration_peer_review('one',1)
        path='CredentialDemo.js'
        row=dict(view.rows['alpha'],path=path)
        entry=Entry(path,'100644','blob',row['revision'],12)
        node=dict(view.nodes['alpha'],path=path,coverage='candidate-analysis')
        with self.assertRaisesRegex(ValueError,'eligible source'):
            review_entry(row,{path:entry},{'alpha':node})

    def test_inconsistent_peers_and_route_populations_abstain(self):
        for key,patch in (('two',dict(firstOrdinal=3)),('two',dict(assemblySha256='c'*64)),
                          ('alpha',dict(ownerRevision='0'*40)),('alpha',dict(manifestOrdinal=2)),
                          ('alpha',dict(manifestOrdinal=True)),('alpha',dict(reader='other.js')),('gamma',dict(manifestOrdinal=2)),
                          ('one',dict(localhostCounts={'critical':3})),('gamma',dict(owner='missing.js'))):
            view=copy.deepcopy(self.view)
            view.rows[key]['advisory']['writtenLoaderRoute'].update(patch)
            self.assertEqual(view.declaration_peer_review('one',3)['state'],'ROUTE_BINDINGS_UNAVAILABLE',patch)
        view=copy.deepcopy(self.view)
        for key,n in (('alpha',2),('beta',1)):
            view.rows[key]['advisory']['writtenLoaderRoute']['manifestOrdinal']=n
        self.assertEqual(view.declaration_peer_review('one',3)['state'],'ROUTE_BINDINGS_UNAVAILABLE')
        view=copy.deepcopy(self.view)
        view.rows['beta']['revision']='stale'
        self.assertEqual(view.declaration_peer_review('one',1)['state'],'ROUTE_BINDINGS_UNAVAILABLE')
        self.view.group_membership['alpha'][0]['definitions'].pop()
        self.assertEqual(self.view.declaration_peer_review('one',1)['state'],'PEER_MEMBERSHIP_UNAVAILABLE')

    def test_asset_observation_reuses_only_the_same_graph_and_preserves_separate_budgets(self):
        from unittest.mock import patch
        from uuid import uuid4
        from awareness import build_graph
        from discovery import build_enriched, enrich
        from ledger import seed
        from snapshot import git, batch_blobs
        from test_discovery import DiscoveryTests

        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            DiscoveryTests().fixture(root)
            for owner in ('a','b'):
                folder=root/'js'/owner
                folder.mkdir(parents=True)
                (folder/'module.js').write_bytes(b'const local = "./sibling.js";')
                (folder/'sibling.js').write_bytes(b'// file')
            git(root,'add','js')
            git(root,'commit','-qm','Equal bodies resolve relative to their owner')
            commit,tree,entries=snapshot(root)
            draft=seed(commit,tree,entries,{e.path:str(uuid4()) for e in entries})
            (root/'index.html').write_bytes(b'unrelated')
            expected=enrich(root,build_graph(root,commit,draft,None))
            seen=[]
            with patch('discovery.batch_blobs',side_effect=AssertionError('redundant asset pass')):
                actual=build_enriched(root,draft,observe=lambda _,e,*args:seen.append(e.path))
            self.assertEqual(actual,expected)
            self.assertIn('js/a/module.js',seen)
            self.assertNotIn('secret.json',seen)
            with patch('awareness.BUDGET',0),patch('discovery.batch_blobs',wraps=batch_blobs) as fallback:
                limited=build_enriched(root,draft)
                fallback.assert_called_once()
                self.assertEqual(limited,enrich(root,build_graph(root,commit,draft,None)))
                self.assertEqual(limited[1]['candidates'],expected[1]['candidates'])
            with patch('discovery.BUDGET',0):
                empty=build_enriched(root,draft)
                self.assertFalse(empty[1]['candidates'])
                self.assertEqual(empty[1]['bytesRead'],0)

if __name__=='__main__':unittest.main(verbosity=2)
