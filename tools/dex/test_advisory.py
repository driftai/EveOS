import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from advisory import SCHEMA, candidates
from advisory_health import bounds
from advisory_query import View, compare, terms
from advisory_source import SourceInventory
from awareness import SCHEMA as GRAPH_SCHEMA
from cell_review import canonical, sha
from interconnectivity import SCHEMA as CONTEXT_SCHEMA
from snapshot import git


class AdvisoryTests(unittest.TestCase):
    def test_bounds_retain_unknown_dormant_and_complementary(self):
        result = bounds(dict(beneficial=55,adverse=21,unknown=19,dormant=2,complementary=3,excluded=8),thresholds=True)
        self.assertEqual(result['boundsPercent'],[55,79])
        self.assertEqual(result['thresholdBand'],'maintainable')
        self.assertEqual(result['evidenceCoveragePercent'],76)
        self.assertIsNone(bounds(dict(excluded=8),thresholds=True)['boundsPercent'])
        self.assertEqual(bounds(dict(unknown=1),thresholds=True)['thresholdBand'],'crosses-thresholds')
        for favorable, expected in [(20,'near-dead-review'),(21,'at-risk'),(50,'critical-maintenance-boundary'),
                                     (54,'critical-maintenance-boundary'),(55,'maintainable'),(100,'fully-fresh')]:
            with self.subTest(favorable=favorable):
                result = bounds(dict(beneficial=favorable,adverse=100-favorable),thresholds=True)
                self.assertEqual(result['thresholdBand'],expected)
        self.assertEqual(bounds(dict(beneficial=1,adverse=1,unknown=1),thresholds=True)['boundsPercent'],[33.33,66.67])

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

    def test_capability_terms_support_synchronization_alias(self):
        self.assertEqual(terms('Where does AudioFlix synchronization persist queued tracks?'),
                         {'audio','flix','sync','persistence','queue','tracks'})


class AdvisorySnapshotTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.repo=self.root/'repo'
        self.repo.mkdir()
        for command in [('init','-q'),('config','user.name','Fixture'),('config','user.email','fixture@example.invalid')]:
            git(self.repo,*command)
        self.old=self.commit('Initial')
        self.new=self.commit('Peer birth')

    def commit(self,message):
        (self.repo/'evidence.md').write_text(message,encoding='utf-8')
        git(self.repo,'add','--','evidence.md')
        git(self.repo,'commit','-qm',message)
        return git(self.repo,'rev-parse','HEAD').decode().strip()

    def fixture(self,commit,names,peer=False):
        directory=self.root/commit
        directory.mkdir()
        tree=git(self.repo,'rev-parse',commit+'^{tree}').decode().strip()
        identity=dict(commit=commit,tree=tree)
        rows=[dict(id=name,path=f'fixture/{name}.js',revision='r-'+name,
                   subsystem='fixture',category='source-candidate',advisory=dict(populations={},
                   symbols=[dict(name='restorePlayback',line=6)] if name=='scheduler' else []))
              for name in names]
        graph=dict(schema=GRAPH_SCHEMA,**identity,nodes=[{key:value for key,value in row.items() if key!='advisory'}
                   for row in rows],groups=[],edges=[dict(source='consumer',target='scheduler',kind='js-module-candidate')])
        contexts=dict(schema=CONTEXT_SCHEMA,contexts=[dict(id='context',label='Queue',kind='declared')],links=[],
                      memberships=[dict(context='context',cell=name,kind='declared-member') for name in names])
        groups=[dict(id='shape',kind='exact-definition',members=['scheduler','peer'])] if peer else []
        artifacts={'cell-scorecard.jsonl':b''.join(canonical(row) for row in rows),'graph.json':canonical(graph),
                   'contexts.json':canonical(contexts),'advisory-candidates.json':canonical(dict(groups=groups,deprecations=[]))}
        for name,raw in artifacts.items():
            (directory/name).write_bytes(raw)
        summary=canonical(dict(**identity,activeCells=len(rows),advisory=dict(schema=SCHEMA,health=dict(contexts={})),
                               artifactHashes={name:sha(raw) for name,raw in artifacts.items()}))
        (directory/'summary.json').write_bytes(summary)
        return directory,sha(summary)

    def test_queries_reuse_identity_and_peer_birth_without_import(self):
        old=View(self.repo,self.old,*self.fixture(self.old,('scheduler','consumer')))
        new=View(self.repo,self.new,*self.fixture(self.new,('scheduler','consumer','peer'),peer=True))
        self.assertEqual(new.search('Where is playback restored?',context='Queue')['results'][0]['id'],'scheduler')
        self.assertEqual(new.profile('fixture/scheduler.js',6)['consumers'][0]['id'],'consumer')
        self.assertEqual(new.context('Queue',6)['members'],3)
        self.assertEqual(new.retirement('scheduler',6)['affected'][0]['id'],'consumer')
        self.assertEqual(new.retirement('scheduler',6)['relatedPeerCells'],1)
        self.assertEqual({row['id'] for row in compare(self.repo,old,new)['advisoryPeers']},{'scheduler','peer'})

    def test_attacks_on_hash_bound_snapshot_are_held(self):
        directory,pin=self.fixture(self.old,('scheduler','consumer'))
        with self.assertRaisesRegex(ValueError,'stale'):
            View(self.repo,self.new,directory,pin)
        with self.assertRaisesRegex(ValueError,'summary digest'):
            View(self.repo,self.old,directory,'0'*64)
        (directory/'graph.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'artifact digest'):
            View(self.repo,self.old,directory,pin)
