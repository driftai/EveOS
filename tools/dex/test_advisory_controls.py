"""Maintained test bodies; discovery remains in the original registered test classes."""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from advisory import candidates
from advisory_query import View
from advisory_source import SourceInventory
from cell_review import canonical, sha
from snapshot import git

def test_collector_calibrates_exact_and_renamed_candidates(self):
    source = '''function startPlayback(track) {
    const entry = track.id;
    const queue = [];
    if (entry > 0) queue.push(entry * 2);
    else queue.push(0);
    return queue;
    enqueue(entry);
}'''
    samples = {'a.js':source,'b.js':'// function decoy() {}\n'+source,
               'rename.js':source.replace('startPlayback','restorePlayback'),
               'different.js':source.replace('track.id','track.url'),'test.js':source,
               'notes.py':'# def fake():\ndef genuine():\n    return "class decoy: pass"\n'}
    with SourceInventory(Path(os.environ['DEX_TEST_PARSER']),['a.js']) as inventory:
        for name, body in samples.items():
            inventory.observe(name,SimpleNamespace(path=name),{},body,())
    rows={name:dict(path=name,category='test-candidate' if name=='test.js' else 'source-candidate',
                    subsystem='fixture') for name in samples}
    groups,omitted,counts = candidates(rows,inventory.cells,{'groups':[]})
    by_kind={row['kind']:row['members'] for row in groups if row['kind']!='same-symbol'}
    self.assertEqual(by_kind['exact-definition'],['a.js','b.js'])
    self.assertEqual(by_kind['binding-name-independent-definition'],['a.js','b.js','rename.js'])
    self.assertEqual(dict(counts),{'a.js':1,'b.js':1})
    self.assertFalse(omitted)
    self.assertEqual([row['name'] for row in inventory.cells['b.js']['symbols']],['startPlayback'])
    self.assertEqual([row['name'] for row in inventory.cells['notes.py']['symbols']],['genuine'])
    self.assertEqual(inventory.cells['a.js']['statements']['directlyUnreachable'],1)
    self.assertEqual(set(inventory.measurements),{'a.js'})


def test_nested_callable_leads_preserve_units_and_bind_safe_syntax_only(self):
    # Same callable body under disjoint measured owners and a property
    # assignment. The assignment receiver is NOT an equivalence claim.
    import hashlib
    body = '''(value) {
            const seen = new Set();
            return String(value || '').split(',').map(item => item.trim())
                .filter(Boolean).filter(item => {
                    const key = item.toLowerCase();
                    if (seen.has(key)) return false;
                    seen.add(key);
                    return true;
                });
        }'''
    def nested(prefix='function owner() {', tail='', content=body):
        return prefix+'\nfunction parseList'+content+'\nreturn parseList;\n}'+tail
    samples={
        'a.js':nested(),
        'b.js':'ns.parseList = function '+body+';',
        'different.js':nested(content=body.replace("split(',')","split(';')")),
        'capture.js':nested('function owner(external) {',content=body.replace('String(value', 'String(external')),
        'receiver.js':nested(content=body.replace('String(value', 'String(this.value')),
        'arguments.js':nested(content=body.replace('String(value', 'String(arguments[0]')),
        'shadow.js':nested('function owner(String) {'),
        'shadow-destructure.js':nested('function owner({String}) {'),
        'eval.js':nested(tail='\neval("anything");'),
        'test.js':nested(),
        'stale.js':nested(),
    }
    rows={}
    with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
        for path,text in samples.items():
            raw=text.encode('utf-8')
            oid=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            entry=SimpleNamespace(path=path,oid=oid,mode='100644')
            rows[path]=dict(path=path,revision=oid,mode='100644',category='test-candidate' if path=='test.js' else 'source-candidate',subsystem='fixture')
            inventory.observe(path,entry,{},text,())
    facts=inventory.cells
    rows['stale.js']['revision']='0'*40
    for path in ('capture.js','receiver.js','arguments.js','shadow.js','shadow-destructure.js','eval.js'):
        self.assertFalse(any(s['symbol'].endswith('parseList') for s in facts[path]['nestedCallableComparison']['sites']),path)
    groups,omitted,peers=candidates(rows,facts,{'groups':[]})
    group,=[g for g in groups if g['kind']=='nested-callable-comparison']
    self.assertEqual(group['members'],['a.js','b.js'])
    self.assertEqual(group['disposition'],'SYNTAX_CANDIDATE_ONLY')
    self.assertFalse(group['semanticEquivalenceEstablished'] or group['extractionSafetyEstablished'] or group['measurementCredit'])
    self.assertNotIn('definitions',group)
    a,b=group['callableSites']
    self.assertEqual((a['coveredByMeasuredDefinition'],b['coveredByMeasuredDefinition']),(True,False))
    self.assertEqual((a['bindingForm'],b['bindingForm']),('declaration','assignment'))
    self.assertEqual(a['ambientNames'],['Boolean','Set','String'])
    for site in (a,b):
        text=samples[site['path']]
        self.assertEqual(site['revision'],rows[site['path']]['revision'])
        self.assertEqual(site['sourceTextSha256'],sha(text.encode()))
        self.assertEqual(site['occurrenceSha256'],sha(text[site['startOffset']:site['endOffset']].encode()))
        self.assertEqual(site['measurementUnitOrdinal'],0)
    self.assertEqual(len(facts['a.js']['definitions']),1)
    self.assertEqual(facts['a.js']['definitions'][0]['symbol'],'owner')
    old_facts={p:{k:v for k,v in f.items() if k!='nestedCallableComparison'} for p,f in facts.items()}
    old_groups,old_omitted,old_peers=candidates(rows,old_facts,{'groups':[]})
    self.assertEqual([g for g in groups if g['kind']!='nested-callable-comparison'],old_groups)
    self.assertEqual(peers,old_peers)
    self.assertEqual(omitted,old_omitted)


def test_nested_callable_occurrence_budget_and_unbound_sites(self):
    import hashlib
    body='(value) { const a = value + 1; const b = a * 2; const c = b + 3; return c * 4 + 5 + 6; }'
    text='\n'.join('function item'+str(i)+body for i in range(270))
    raw=text.encode()
    oid=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
    with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
        inventory.observe('bound',SimpleNamespace(path='bound.js',oid=oid,mode='100644'),{},text,())
        inventory.observe('unbound',SimpleNamespace(path='unbound.js'),{},text,())
    bound=inventory.cells['bound']['nestedCallableComparison']
    unbound=inventory.cells['unbound']['nestedCallableComparison']
    self.assertEqual(len(bound['sites']),128)
    self.assertEqual(bound['omissions']['attemptCap'],14)
    self.assertEqual(bound['omissions']['retentionCap'],128)
    self.assertEqual(len(inventory.cells['bound']['definitions']),270)
    self.assertEqual(unbound['sites'],[])
    self.assertEqual(unbound['omissions']['unbound'],128)
    rows={'bound':dict(path='bound.js',revision=oid,mode='100644',category='source-candidate',subsystem='fixture')}
    groups,omitted,_=candidates(rows,{'bound':inventory.cells['bound']},{'groups':[]})
    self.assertFalse(any(g['kind']=='nested-callable-comparison' for g in groups))
    self.assertEqual(omitted['nested-callable-comparison'],1)


def test_callable_site_readback_exact_utf16_and_independent_cap(self):
    # Exact Git objects, not worktree text. Exercise the query owner with
    # a bounded synthetic candidate artifact (not a published scorecard).
    import copy
    from collections import defaultdict
    from advisory_query import MAX_CALLABLE_READBACK_SITES
    from advisory import GROUP_LIMIT
    git(self.repo,'config','core.autocrlf','false')
    body='function parseList(value) { return value + "😀"; }'
    prefix='// 😀\r\n/* x */ '
    text=prefix+body+'\r\n'
    names=[f'site{i:02d}' for i in range(MAX_CALLABLE_READBACK_SITES+1)]
    rows,entries,sites={},{},[]
    def units(s): return len(s.encode('utf-16-le'))//2
    for cid in names:
        path=cid+'.js'
        raw=text.encode('utf-8')
        encoding='UTF8_BOM_REMOVED' if cid==names[0] else 'UTF8'
        if encoding=='UTF8_BOM_REMOVED': raw=b'\xef\xbb\xbf'+raw
        (self.repo/path).write_bytes(raw)
        git(self.repo,'add','--',path)
        oid=git(self.repo,'rev-parse',':'+path).decode().strip()
        entries[cid]=SimpleNamespace(path=path,oid=oid,mode='100644')
        rows[cid]=dict(id=cid,path=path,revision=oid,mode='100644',category='source-candidate',subsystem='fixture')
        sites.append(dict(cell=cid,path=path,revision=oid,mode='100644',sourceEncoding=encoding,
            sourceTextSha256=sha(text.encode()),startOffset=units(prefix),endOffset=units(prefix+body),
            startLine=2,startColumn=units('/* x */ '),endLine=2,endColumn=units('/* x */ '+body),
            occurrenceSha256=sha(body.encode()),ordinal=0,symbol='parseList',safeClass='LOCAL_SYNTAX_UNVERIFIED_AMBIENT',
            shapeFingerprint='1'*64,ambientNames=[],coveredByMeasuredDefinition=True,
            measurementUnitOrdinal=0,bindingForm='declaration',kind='FunctionDeclaration',astNodes=40))
    git(self.repo,'commit','-qm','Callable source fixture')
    # A later worktree edit cannot alter a committed-source readback.
    (self.repo/(names[0]+'.js')).write_text('changed',encoding='utf-8')
    group=dict(kind='nested-callable-comparison',key='source:LOCAL_SYNTAX_UNVERIFIED_AMBIENT:'+'1'*64,
               members=names,callableSites=sites,disposition='SYNTAX_CANDIDATE_ONLY',
               semanticEquivalenceEstablished=False,extractionSafetyEstablished=False,measurementCredit=False)
    group['id']=sha(canonical([group['kind'],group['key'],names]))
    view=View.__new__(View)
    view.repo=self.repo
    view.rows=rows
    view.summary={'advisory':{'omittedOversizedGroups':{'nested-callable-comparison':2}}}
    view.group_membership=defaultdict(list,{cid:[group] for cid in names})
    origin=names[0]
    # Exercise real Git blob reads; lookup isolation is explicit here.
    with patch.object(view,'_review_entry',side_effect=lambda record:entries[record['id']]) as lookup:
        result=view.callable_site_review(origin)
        self.assertEqual(result['sitesReturned'],MAX_CALLABLE_READBACK_SITES)
        self.assertEqual(result['sitesOmitted'],1)
        self.assertEqual(result['globalOversizedOmissions'],2)
        self.assertEqual(result['groups'][0]['callableSites'][0]['cell'],origin)
        self.assertEqual(result['groups'][0]['callableSites'][0]['offsetBasis'],'UTF16_CODE_UNITS_HALF_OPEN')
        self.assertEqual(lookup.call_count,MAX_CALLABLE_READBACK_SITES)
        self.assertFalse(result['measurementCredit'])
        self.assertFalse(result['semanticEquivalenceEstablished'])
        self.assertEqual(view.definition_peer_review(origin,12),[])
        self.assertEqual(view.callable_site_review(origin,GROUP_LIMIT)['sitesReturned'],MAX_CALLABLE_READBACK_SITES)
        self.assertEqual(view.callable_site_review(origin,2)['sitesReturned'],2)
        self.assertEqual(view.callable_site_review(origin,0)['sitesOmitted'],len(names))
        from advisory_callable_sites import declaration_callable_projection
        owner='manifest-owner'; other='other-owner'; assembly='f'*64
        rows[owner]=dict(path='manifest.js');routes={owner:dict(role='declaration',assemblySha256=assembly)}
        for i,cid in enumerate(names):
            routes[cid]=dict(role='local-target',owner='manifest.js' if i<2 else 'other.js',
                ownerRevision='a'*40,manifestOrdinal=i+1,localhostBucket='critical',assemblySha256=assembly)
        projected=declaration_callable_projection(view,owner,routes,names[:2],2)
        self.assertEqual((projected['reportedGroups'],projected['groupsReturned'],projected['sitesReturned']),(1,1,2))
        left,right=projected['examples'][0]['callableSites']
        self.assertEqual(left['cell'],origin)
        self.assertEqual(right['cell'],names[2])
        self.assertEqual((left['writtenRoute']['owner'],right['writtenRoute']['owner']),('manifest.js','other.js'))
        self.assertFalse(projected['measurementCredit'] or projected['semanticEquivalenceEstablished'] or projected['wholeClauseCarried'])
        self.assertEqual(declaration_callable_projection(view,owner,routes,names[:2],1)['groupsOmitted'],1)
        self.assertEqual(declaration_callable_projection(view,owner,routes,names[:2],0)['sitesReturned'],0)
        wrong={**routes,names[2]:{**routes[names[2]],'assemblySha256':'e'*64}}
        with self.assertRaisesRegex(ValueError,'route assembly differs'):
            declaration_callable_projection(view,owner,wrong,names[:2],2)
        # Route-less groups are not promoted to cross-owner candidates.
        self.assertEqual(declaration_callable_projection(view,owner,{k:v for k,v in routes.items() if k in [owner,*names[:2]]},names[:2],12)['reportedGroups'],0)
        # Exercise the ordinary View route with the actual declaration_members
        # validator and exact committed occurrence reader. Only route acquisition
        # is mocked here; the native loader replay remains a separate check.
        from snapshot import Entry
        for name,path in ((owner,'manifest.js'),(other,'other.js')):
            data=b'// declaration fixture\n'
            (self.repo/path).write_bytes(data)
            revision=git(self.repo,'hash-object','-w','--no-filters',path).decode().strip()
            entries[name]=SimpleNamespace(path=path,oid=revision,mode='100644')
            rows[name]=dict(id=name,path=path,revision=revision,mode='100644',category='source-candidate',subsystem='fixture')
            routes[name]=dict(role='declaration',assemblySha256=assembly,localhostCounts={'external':0})
        for name,row in rows.items():
            row['advisory']={'writtenLoaderRoute':routes[name]}
        view.paths={row['path']:name for name,row in rows.items()}
        view.nodes={name:dict(coverage='candidate-analysis') for name in rows}
        view._file_use_entries={e.path:e for e in entries.values()}
        expected={(row['path'],row['revision']):routes[name] for name,row in rows.items()}
        with patch('advisory_search.written_loader_routes',return_value=expected):
            ordinary=view.declaration_peer_review(owner,2)
            self.assertEqual(ordinary['callableProjection']['sitesReturned'],2)
            self.assertEqual(ordinary['callableProjection']['examples'][0]['callableSites'][1]['cell'],names[2])
            del view._declaration_members
            prior=rows[names[2]]['revision'];rows[names[2]]['revision']='0'*40
            self.assertEqual(view.declaration_peer_review(owner,2)['state'],'ROUTE_BINDINGS_UNAVAILABLE')
            rows[names[2]]['revision']=prior
            del view._declaration_members
        rows.pop(owner);rows.pop(other)
        for field,value,message in (
            ('revision','0'*40,'row anchor'),('mode','100755','row anchor'),
            ('sourceTextSha256','0'*64,'source digest'),('sourceEncoding','UTF8','source digest'),
            ('occurrenceSha256','0'*64,'occurrence digest'),('startOffset',4,'surrogate pair'),
            ('endOffset',9999,'offsets outside'),('startColumn',0,'line or column'),
            ('shapeFingerprint','0'*64,'partition or row anchor')):
            bad=copy.deepcopy(group)
            bad['callableSites'][0][field]=value
            view.group_membership[origin]=[bad]
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,message):
                view.callable_site_review(origin,2)
        view.group_membership[origin]=[group]
        old=entries[origin].mode
        entries[origin].mode='100755'
        with self.assertRaisesRegex(ValueError,'committed object differs'):
            view.callable_site_review(origin,2)
        entries[origin].mode=old
        rows[names[1]]['category']='test-candidate'
        with self.assertRaisesRegex(ValueError,'partition or row anchor'):
            view.callable_site_review(origin,2)
        rows[names[1]]['category']='source-candidate'
        bad=copy.deepcopy(group); bad['id']='0'*64
        view.group_membership[origin]=[bad]
        with self.assertRaisesRegex(ValueError,'group anchor'):
            view.callable_site_review(origin,2)
        bad=copy.deepcopy(group); bad['callableSites'].append(bad['callableSites'][0])
        view.group_membership[origin]=[bad]
        with self.assertRaisesRegex(ValueError,'Duplicate callable site ordinal'):
            view.callable_site_review(origin,2)


def test_typed_statement_readback(self):
    # At the trusted receipt boundary only; acquisition/refusal controls live with the runtime owner.
    from advisory import attach
    from interconnectivity import SCHEMA as CONTEXT_SCHEMA
    cid='renderer-cell'; peer='unrelated-cell'
    claims={kind:{} for kind in ('documentation-vitality','structural-hygiene','test-vitality','dead-file')}
    facts=dict(symbols=[],apiLiterals=[],roles=[],definitions=[],
               statements=dict(state='MEASURED',eligible=257,directlyUnreachable=0))
    source=SimpleNamespace(cells={cid:facts,peer:facts},measurements={cid:{},peer:{}},instrument={})
    ordinary={f'statement-{i}':[dict(receiptSha256='a'*64)] for i in range(1,258) if i!=156}
    typed={'statement-156':[dict(kind='CONTINUE_CONTROL_TRANSFER',ordinaryPositionCredit=False,
                                 receiptSha256='b'*64,fixture='dex-renderer-continue-transfer')]}
    def build(publish):
        rows=[dict(id=key,path=key+'.py',revision='c'*40,mode='100644',category='source-candidate',
                   subsystem='fixture',clauses=claims) for key in (cid,peer)]
        def retained(*args,typed_witnesses=None):
            if publish and typed_witnesses is not None: typed_witnesses[cid]=typed
            return {cid:ordinary}
        with patch('advisory.verify_receipts',side_effect=retained):
            result,_=attach(Path('.'),[],dict(commit='c'*40,tree='d'*40),'e'*64,rows,
                            dict(groups=[],edges=[]),dict(schema=CONTEXT_SCHEMA,contexts=[],memberships=[],links=[]),[],source,[])
        return result,rows
    baseline,without=build(False)
    diagnostic,rows=build(True)
    meta=rows[0]['advisory'].pop('typedStatementEvidence')
    self.assertEqual(meta,dict(witnesses=typed,ordinaryPositionCredit=False,assessmentDisposition='UNREVIEWED'))
    self.assertEqual(rows,without)
    self.assertEqual(diagnostic,baseline)
    self.assertEqual(rows[0]['advisory']['populations']['direct-suite-reachability'],
                     dict(beneficial=256,adverse=0,unknown=1))
    self.assertEqual(rows[0]['advisory']['executionReceipts'],['a'*64])


def assert_repaired_document_scorecard_row(self, prior_row, repaired_row):
    # Compare reads advisory populations, not these raw Scorecard measurements.
    self.assertEqual(prior_row['revision'],repaired_row['revision'])
    for row,failed in ((prior_row,1),(repaired_row,0)):
        observation=row['clauses']['documentation-vitality']['reproducibleObservation']
        self.assertEqual((observation['revision'],observation['eligible'],observation['failed']),
                         (row['revision'],1,failed))


def test_native_comparison_distinguishes_lost_measurement_from_a_repaired_link(self):
    import copy
    import json
    from clause_evidence import canonical
    import uuid
    from pathlib import Path
    from advisory import METHODS
    from advisory_query import View, compare
    from ledger import seed
    from ledger_genesis import advance_draft
    from scorecard import SIZE_POLICY, run
    from snapshot import snapshot
    from test_dex import GenesisContract

    fixture=GenesisContract(); self.addCleanup(fixture.doCleanups); fixture.setUp()
    root=Path(__file__).resolve().parents[2]
    for path in {SIZE_POLICY,*(f'tools/dex/{name}' for name in METHODS)}:
        fixture.write(path,(root/path).read_bytes())
    filepath='docs/unstable.md'
    original=b'# Guide\n[Missing target](./not-present.md)\n'
    fixture.write('docs/README.md',b'# Guide\n[Existing target](../tools/demo/a.js)\n')
    from documentation_observations import CAP
    from unittest.mock import patch
    quoted='docs/quoted.md'
    fixture.write(quoted,b'> [Guide](README.md)')
    fixture.write('docs/empty.md',b'# No literal links')
    fixture.write('docs/over.md',b'x'*(CAP+1))
    fixture.write(filepath,original)
    fixture.git('add','--','tools','docs'); fixture.git('commit','-qm','One good and one broken link')
    initial=snapshot(fixture.root)
    ids={e.path:str(uuid.uuid4()) for e in initial[2]}
    ledger=fixture.base/'coverage-ledger.json'; ledger.write_bytes(canonical(seed(*initial,ids)))
    before=fixture.base/'before-coverage'
    def render_quote(bodies):
        self.assertIn(quoted,bodies)
        return {},{quoted:['README.md'],filepath:['not-present.md']},{}
    with patch('markdown_renderer.bind_reference',return_value=render_quote):
        run(fixture.root,initial[0],ledger,before,advisory=True,markdown_reference_pwsh='fixture')
    prior=View(fixture.root,initial[0],before)

    def advance(path,previous):
        folder=fixture.base/path
        advance_draft(fixture.root,previous,sha(previous.read_bytes()),'HEAD',folder)
        copy=folder/'identity-ledger-draft.json'
        viewdir=folder/'scorecard'; run(fixture.root,'HEAD',copy,viewdir,advisory=True)
        return View(fixture.root,'HEAD',viewdir),copy

    fixture.write(filepath,b'\x00\xffopaque\n')
    fixture.git('add','--',filepath); fixture.git('commit','-qm','Remove observability, not the bad cell')
    opaque,opaque_ledger=advance('opaque',ledger)
    fixture.write(filepath,original); fixture.write('docs/not-present.md',b'# Now maintained\n')
    fixture.git('add','--','docs'); fixture.git('commit','-qm','Add the missing target without changing its link')
    repaired,_=advance('repaired',opaque_ledger)
    self.assertEqual({prior.paths[filepath],opaque.paths[filepath],repaired.paths[filepath]},{ids[filepath]})
    def bounds_report(view):
        full=compare(fixture.root,prior,view)['measurementCoverageContinuity']
        self.assertFalse(full['wholeHealthImprovementEstablished'])
        return next(r for r in full['differences'] if r['method']=='tracked-markdown-destinations')
    from bulk_methods import project
    def scan(view,path,expected,eligible):
        row=view.rows[ids[path]]
        clause=row['clauses']['documentation-vitality']
        self.assertEqual(clause['literalDestinationScan'],dict(state=expected,eligible=eligible))
        self.assertEqual(clause['wholeClause'],'UNKNOWN')
        if expected!='MEASURED':
            self.assertNotIn('reproducibleObservation',clause)
            self.assertNotIn('tracked-markdown-destinations',row['advisory']['populations'])
            record,=[r for r in project(row,{}) if r[0]=='documentation-vitality']
            self.assertEqual(record[1:3],('UNRESOLVED',0))
            self.assertEqual(json.loads(record[-1])['nextEvidence']['literalDestinationScan'],
                             clause['literalDestinationScan'])
    scan(prior,'docs/empty.md','EMPTY',0)
    scan(prior,'docs/over.md','BYTE_LIMIT',None)
    scan(prior,filepath,'MEASURED',1)
    scan(opaque,filepath,'UNSUPPORTED_TEXT',None)
    scan(repaired,filepath,'MEASURED',1)
    assert_repaired_document_scorecard_row(self, prior.rows[ids[filepath]], repaired.rows[ids[filepath]])
    historical=copy.deepcopy(opaque.rows[ids[filepath]])
    historical['clauses']['documentation-vitality'].pop('literalDestinationScan')
    self.assertFalse(any(r[0]=='documentation-vitality' for r in project(historical,{})))
    for bad in (None,{},dict(state='EMPTY',eligible=False),dict(state='UNSUPPORTED_TEXT',eligible=0)):
        historical['clauses']['documentation-vitality']['literalDestinationScan']=bad
        with self.assertRaisesRegex(ValueError,'[Ll]iteral destination scan'):
            project(historical,{})
    rendered=copy.deepcopy(prior.rows[ids[quoted]])
    record,=[r for r in project(rendered,{}) if r[0]=='documentation-vitality']
    self.assertEqual(record[1:3],('UNRESOLVED',0))
    guidance=json.loads(record[-1])['nextEvidence']
    self.assertEqual(guidance['literalDestinationScan'],dict(state='EMPTY',eligible=0))
    self.assertEqual(guidance['renderedFileLinks'],{'PASS':1})
    mixed,=[r for r in project(prior.rows[ids[filepath]],{}) if r[0]=='documentation-vitality']
    self.assertEqual(mixed[1:3],('BOUNDED_FINDING',1))
    self.assertEqual(json.loads(mixed[-1])['nextEvidence']['renderedFileLinks'],{'FAIL':1})
    with patch.dict(rendered['advisory']['populations'],{'tracked-markdown-fragments':{'beneficial':1}}):
        with self.assertRaisesRegex(ValueError,'unbound fragment'):
            project(rendered,{})
    observation=rendered['clauses']['documentation-vitality']['reproducibleObservation']
    for bad in ({'eligible':1},{'failed':1},{'renderedFileLinks':{'PASS':True}}):
        with patch.dict(observation,bad),self.assertRaisesRegex(ValueError,'Literal destination scan'):
            project(rendered,{})
    for path in (quoted,'docs/empty.md',filepath):
        forged=copy.deepcopy(prior.rows[ids[path]])
        forged['advisory']['populations']['tracked-markdown-destinations']={'beneficial':1,'adverse':0}
        with self.assertRaisesRegex(ValueError,'Literal destination scan'):
            project(forged,{})
    aborted=fixture.base/'interrupted-scorecard'
    with patch('documentation_observations.link_destinations',side_effect=RuntimeError('analyzer failed')):
        with self.assertRaisesRegex(RuntimeError,'analyzer failed'):
            run(fixture.root,initial[0],ledger,aborted,advisory=True)
    self.assertFalse(aborted.exists())
    lost= bounds_report(opaque)
    self.assertEqual((lost['prior']['eligible'],lost['current']['eligible']), (2,1))
    self.assertEqual((lost['interpretation'],lost['coverageLossCells']),('RECORDED_COVERAGE_LOSS',1))
    self.assertEqual(lost['coverageLossExamples'][0]['cell'],ids[filepath])
    self.assertTrue(lost['adverseReductionRequiresCoverageReview'])
    fixed=bounds_report(repaired)
    self.assertEqual((fixed['prior']['eligible'],fixed['current']['eligible']), (2,2))
    self.assertEqual((fixed['prior']['adverse'],fixed['current']['adverse'],fixed['coverageLossCells']), (1,0,0))
    self.assertFalse(fixed['adverseReductionRequiresCoverageReview'])
