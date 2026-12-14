"""Statement review batching preserves immutable source and analyzer boundaries."""
from dataclasses import replace
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from ledger import seed
from review_pack_measurement import ANALYZER_FILES, measure_review_scopes
from snapshot import batch_blobs, snapshot


class StatementBatchTest(unittest.TestCase):
    def test_duplicate_object_reads_preserve_eligible_paths_and_refuse_wrong_analyzer(self):
        from test_dex import GenesisContract
        fixture = GenesisContract('test_complete_snapshot')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for name in ANALYZER_FILES:
            fixture.write('tools/dex/'+name, Path(__file__).with_name(name).read_bytes())
        for name in ('owner.py','same.py','token.py'):
            fixture.write(name, b'def owner():\n    raise ValueError()\n    report()\n')
        fixture.write('owner.js', b'function owner() { throw new Error(); report(); }\n')
        fixture.git('add','.')
        fixture.git('commit','-qm','Identical allowed and policy-excluded inputs')
        commit,tree,entries = snapshot(fixture.root)
        from uuid import NAMESPACE_URL, uuid5
        ids={entry.path:str(uuid5(NAMESPACE_URL,entry.path)) for entry in entries}
        ledger=seed(commit,tree,entries,ids)
        scope={'scopes':[dict(id=ids[path],basis={}) for path in ('owner.py','same.py','token.py','owner.js','large.js')]}
        parser=Path(os.environ['DEX_TEST_PARSER'])
        groups=[]
        def observe(root, entries, limit, transform):
            entries=tuple(entries)
            groups.append(tuple(entry.path for entry in entries))
            return batch_blobs(root,entries,limit,transform)
        with patch('review_pack_measurement.batch_blobs',side_effect=observe):
            results=measure_review_scopes(fixture.root,entries,ledger,scope,parser)
        self.assertEqual(len(groups),2)
        self.assertEqual(len(groups[1]),2)
        self.assertIn('owner.js',groups[1])
        self.assertEqual(len(set(groups[1]).intersection(('owner.py','same.py'))),1)
        self.assertEqual(results[ids['owner.py']],results[ids['same.py']])
        self.assertEqual(results[ids['owner.py']]['measurement']['provenUnreachableSites'],1)
        self.assertEqual(results[ids['token.py']]['measurement']['limitation'],'sensitive-name-metadata-only')
        self.assertEqual(results[ids['large.js']]['measurement']['limitation'],'size-budget-metadata-only')
        self.assertEqual(results[ids['owner.js']]['measurement']['language'],'javascript')
        self.assertEqual(results[ids['owner.js']]['measurement']['provenUnreachableSites'],1)
        foreign=next(entry for entry in entries if entry.path=='same.py')
        wrong=[replace(entry,oid=foreign.oid,size=foreign.size) if entry.path.endswith('/flow_sensor.cjs')
               else entry for entry in entries]
        with self.assertRaisesRegex(ValueError,'does not match reviewed tree: flow_sensor.cjs'):
            measure_review_scopes(fixture.root,wrong,ledger,scope,parser)
