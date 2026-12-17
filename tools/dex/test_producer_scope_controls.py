"""Maintained test bodies; discovery remains in the original registered test classes."""
from producer_methods import POLICY, ProducerMethods

def test_bulk_next_evidence_separates_exact_fixture_from_changed_review(self):
    from bulk_methods import scoped_next_evidence
    pin, fixture = 'a'*64, 'b'*64
    clause = 'test-vitality'
    row = dict(id='subject',clauses={clause:dict(producerFixtureObservations=[
        dict(fixture='sync',observations=38,closure='DIRECT_INPUTS_ONLY',receiptSha256=fixture)])})
    held=dict(state='HISTORICAL_REVIEW_HINT_ONLY',wholeAssessmentCarried=False,sourceScorecardSha256='c'*64,
        reassessmentInputs=dict(provenance='HELD_PRODUCER_ONLY',scopeFingerprint='d'*64,
            producerScopeFingerprint='e'*64,assessmentPaths=['bound.js'],runtimePaths={}),
        pendingChanges=dict(assessmentInputs=[],presenceInputs=['bound.js'],runtimeInputs={}))
    row['clauses'][clause]['historicalProducerCohorts']=[held]
    item = scoped_next_evidence(row,{})[clause]
    self.assertEqual(item['kind'],'EXACT_FIXTURE_ASSERTION_SCOPE')
    self.assertEqual(item['receipts'],[dict(fixture='sync',sha256=fixture)])
    row['independentReassessments'] = [dict(state='HISTORICAL_REASSESSMENT_REQUIRED',
                                         clause=clause,obligationSha256=pin,currentEvidence='NO_CURRENT_REVIEW')]
    scope = dict(cell='subject',clause=clause,changedDependencies=['smoke.js'],verifiedPresenceInputs=[])
    item = scoped_next_evidence(row,{pin:scope})[clause]
    self.assertEqual(item['kind'],'CHANGED_REVIEW_INPUTS')
    self.assertNotIn('receipts',item)
    self.assertEqual(item['heldProducerRechecks'][0]['verifiedPresenceInputs'],['bound.js'])
    self.assertEqual(item['obligations'][0]['changedInputs'],['smoke.js'])
    with self.assertRaisesRegex(ValueError,'scorecard subject'):
        scoped_next_evidence(row,{pin:dict(scope,cell='different-cell')})
    self.assertEqual(scoped_next_evidence(dict(row,clauses={}),{}),{})
    held_only=dict(row,independentReassessments=[],clauses={clause:{'historicalProducerCohorts':[held]}})
    self.assertEqual(scoped_next_evidence(held_only,{})[clause]['kind'],'RECHECK_HELD_PRODUCER_INPUTS')
    held['pendingChanges']['presenceInputs']=['outside.js']
    return held_only


def test_executed_clause_evidence_pins_self_once(self):
    self.assertEqual([ProducerMethods.clause(None,dict(path=p),k,executed=True)['evidence'] for k in ('dead-code','dead-file') for p in (POLICY,'tools/dex/bulk_methods.py')],[[POLICY],['tools/dex/bulk_methods.py',POLICY]]*2)


def test_reference_renderer_preserves_unknown_documentation_accuracy(self):
    methods=ProducerMethods.__new__(ProducerMethods)
    methods.declarations={}
    methods.incoming_documents={}
    path='docs/guide.md'
    methods.documents={path:{'links':[dict(result='PASS',fragmentStatus='UNASSESSED',
                                         referenceFragmentStatus='PASS')]}}
    scope=methods.documentation(dict(path=path))
    self.assertEqual({key:row['result'] for key,row in scope['observations'].items()},
                     {'documentation-accuracy':'UNKNOWN','result':'PASS',
                      'fragmentstatus':'UNKNOWN','referencefragmentstatus':'PASS'})
    self.assertIn('tools/dex/markdown_renderer.ps1',scope['evidence'])


def test_discovery_links_do_not_decide_documentation_role(self):
    from types import SimpleNamespace
    methods=ProducerMethods.__new__(ProducerMethods)
    methods.catalogs,methods.declarations={},{}
    methods.view=SimpleNamespace(group_membership={'one':[]})
    path,guide='docs/rules.md','docs/review.md'
    row=dict(path=path,id='one',advisory={},category='document',functionalMemberships=[])
    for parents in ({guide},set()):
        methods.incoming_documents={path:parents}
        for kind in ('dead-file','categorization'):
            result=methods.clause(row,kind)
            units=result['observations']
            if parents:
                self.assertEqual(units['documentation-entry-1']['result'],'PASS')
                self.assertEqual(result['subjects']['documentation-entry-1']['path'],guide)
            else:
                self.assertNotIn('documentation-entry-1',units)
            self.assertNotIn('FAIL',[item['result'] for item in units.values()])
            role='documented-role' if kind=='dead-file' else 'functional-ownership'
            self.assertEqual(units[role]['result'],'UNKNOWN')
            if kind=='dead-file':
                self.assertEqual(result['applicability'],'undetermined')
                self.assertEqual(units['whole-clause-closure']['result'],'UNKNOWN')


def assert_fixture_catalog_reader_boundary(self, source, view, fixture_readers, healthy):
    from unittest.mock import patch
    from producer_methods import CATALOGS
    exact = source.exact
    path = 'tools/fixtures/catalog.json'
    owner = CATALOGS[path][0]
    reader, reader_oid = fixture_readers[1]
    row = dict(path=path, clauses={'structural-hygiene': {}})
    healthy_clause = healthy.structural(row)
    self.assertEqual(healthy_clause['subjects']['consumer-boundary']['path'], owner)
    self.assertEqual(healthy_clause['observations']['consumer-boundary']['result'], 'PASS')
    self.assertIn(reader, healthy_clause['evidence'])

    with patch.dict(exact, {reader: dict(mode='100644', oid='0'*40)}):
        stale = ProducerMethods(source, view)
        self.assertEqual(set(stale.catalogs), set(CATALOGS) - {path})
        rejected = stale.structural(row)
        self.assertNotIn('consumer-boundary', rejected['subjects'])
        self.assertEqual(
            rejected['observations']['responsibility-and-coupling']['result'], 'UNKNOWN')
        self.assertNotIn(reader, rejected['evidence'])
        self.assertNotIn(owner, rejected['evidence'])
    self.assertEqual(exact[reader]['oid'], reader_oid)
    self.assertEqual(ProducerMethods(source, view).structural(row), healthy_clause)


def test_all_producer_catalog_families_require_shared_reader_policy(self):
    import json
    from types import SimpleNamespace
    from unittest.mock import patch
    from catalog_observations import POLICY, catalog_consumer_pins
    from cohort_populations import PopulationEvaluatorUnavailable
    from producer_methods import CATALOGS, ProducerMethods
    # This synthetic policy fixture intentionally uses the historical reader pair.
    fixture_readers = (('tools/fixtures/run.py','5f3aa64e057cbade0895548006e5dad10d599295'),
                       ('tools/fixtures/fixture_catalog_reader.py','6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8'))
    exact = {POLICY: dict(mode='100644', oid='policy')}
    exact.update({p: dict(mode='100644', oid=oid) for p, oid in fixture_readers})
    inputs = {}
    for path, (owner, schema, keys, _) in CATALOGS.items():
        pins = catalog_consumer_pins(path, owner, exact)
        self.assertTrue(pins, path)
        if path == 'tools/fixtures/catalog.json':
            self.assertEqual(pins, fixture_readers)
        exact.update({p: dict(mode='100644', oid=oid) for p, oid in pins})
        exact[path] = dict(mode='100644', oid=path)
        inputs[exact[owner]['oid']] = ([path.rsplit('/', 1)[-1]], 1)
        field = 'entry' if path.endswith('qualification_observations.json') else 'id'
        inputs[path] = ([json.dumps(dict(schema=schema, **dict.fromkeys(keys, [{field: 'sample'}])))], 1)
    entries = [SimpleNamespace(path=p, size=1, kind='blob', **v) for p, v in exact.items()]
    source = SimpleNamespace(exact=exact, entries=entries, arguments=('repo',), asset_manifest={})
    view = SimpleNamespace(artifact=lambda _: b'{}')
    with patch('producer_methods.blob_prefixes', return_value=inputs), patch.object(
            source, 'verify_policy', create=True) as verify:
        healthy = ProducerMethods(source, view)
        self.assertEqual(set(healthy.catalogs), set(CATALOGS))
        for path in CATALOGS:
            row = dict(path=path, clauses={'structural-hygiene': {}})
            for clause in (healthy.categorization(row), healthy.structural(row)):
                self.assertIn(POLICY, clause['evidence'])
        assert_fixture_catalog_reader_boundary(self, source, view, fixture_readers, healthy)
        verify.side_effect = PopulationEvaluatorUnavailable('stale catalog evaluator')
        return ProducerMethods(source, view).catalogs
