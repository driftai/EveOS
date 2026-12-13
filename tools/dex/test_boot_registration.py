"""Written boot relationships and bounded successor reassessment."""
from pathlib import Path
import unittest

import test_dex
from snapshot import snapshot


class BootContinuity(unittest.TestCase):
    def test_crossings_match_pairwise_definition_including_deletions_and_insertions(self):
        from asset_discovery import crossed_registrations
        from itertools import permutations

        prior = 'abcde'
        for after in permutations('acdef'):
            expected = {x for x in prior if x in after and any(
                (prior.index(x)<prior.index(y)) != (after.index(x)<after.index(y))
                for y in prior if y in after)}
            rows = crossed_registrations(prior,after,set(after))
            self.assertEqual([r['path'] for r in rows],[x for x in prior if x in expected])
            for row in rows:
                self.assertNotEqual(prior.index(row['path'])<prior.index(row['crossedPath']),
                                    row['successorRank']<row['crossedSuccessorRank'])

    def test_native_boot_reassessment_binds_crossings_and_page_loss(self):
        from asset_discovery import written_boot_registration_continuity, boot_registration_reassessments
        from manifest_observations import ENTRY_PAGE, VM_TAIL
        from types import SimpleNamespace

        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root=fixture.root

        def commit(page):
            if page is None:
                (root/ENTRY_PAGE).unlink()
            else:
                fixture.write(ENTRY_PAGE,''.join(f'<script src="{p}"></script>' for p in page).encode())
            fixture.git('add','--',ENTRY_PAGE,'js','tools/dex')
            fixture.git('commit','-qm','boot')
            return snapshot(root)[0]

        parts=['js/config/manifest/scripts.parts/'+name+'.js' for name in 'abcd']
        names=[*parts,*VM_TAIL]
        for path in names:
            fixture.write(path,('// '+path).encode())
        for name in ('advisory_query.py','asset_discovery.py','manifest_observations.py'):
            fixture.write('tools/dex/'+name,Path(__file__).with_name(name).read_bytes())
        before=commit(names)
        after=commit([*reversed(parts[:3]),*names[3:]])
        view=SimpleNamespace(paths={p:p for p in names},rows={p:dict(path=p) for p in names})
        delta=written_boot_registration_continuity(root,before,after)
        self.assertFalse(delta['findings'])
        self.assertEqual(delta['validPlacementCount'],len(names))
        jobs=boot_registration_reassessments(delta,view,view,{})
        self.assertEqual([j[0] for j in jobs],parts[:3])
        for row in delta['orderChanges']:
            self.assertEqual(row['predecessorRelationship']['crossedOrdinal'],names.index(row['crossedPath'])+1)
            self.assertFalse(row['relationshipRetirementAuthorityEstablished'])
        added,missing,orphan=(parts[0].replace('a.js',n+'.js') for n in ('new','missing','orphan'))
        for path in (added,missing):
            fixture.write(path,b'// candidate')
            view.paths[path]=path
            view.rows[path]=dict(path=path)
        view.paths[ENTRY_PAGE]=ENTRY_PAGE
        view.rows[ENTRY_PAGE]=dict(path=ENTRY_PAGE)
        successor=commit([added,orphan,*names])
        more=written_boot_registration_continuity(root,before,successor)
        self.assertEqual(more['orderChanges'],[])
        self.assertEqual(more['expectedCount'],len(names))
        self.assertEqual({r['path']:r['state'] for r in more['successorAdditions']},
                         {added:'NEW_WRITTEN_REGISTRATION',missing:'MISSING_WRITTEN_REGISTRATION',
                          orphan:'TARGET_NOT_TRACKED_REGULAR_FILE'})
        self.assertEqual({j[0] for j in boot_registration_reassessments(more,view,view,{})},
                         {added,missing,ENTRY_PAGE})
        fixture.git('rm','-q',added,missing)
        lost=written_boot_registration_continuity(root,after,commit(None))
        self.assertIsNone(lost['successorPageRevision'])
        self.assertEqual({j[0] for j in boot_registration_reassessments(lost,view,view,{})},set(names))
        self.assertFalse(lost['wholeAssessmentCarried'])

    def test_inverse_use_binds_peer_changes_and_marks_incomplete_ownership(self):
        from manifest_observations import (ENTRY_PAGE, CHUNK_START, ASSET_OWNER, ASSET_ASSEMBLY,
            CHUNK_ASSEMBLY, CHUNK_LOADER, POLICY, READERS, asset_use_candidates, boot_population, declarations)

        first,peer,target='first.js','peer.js','target.js'
        reader,pin=READERS['script-chunk']
        paths=[first,peer,CHUNK_LOADER,ASSET_OWNER,reader]
        exact={p:dict(mode='100644',oid=p) for p in [*paths,ENTRY_PAGE,target,POLICY]}
        exact[reader]['oid']=pin
        chunk=(CHUNK_START+"['target.js']);").splitlines()
        docs={ENTRY_PAGE:[f'<script src="{p}"></script>' for p in paths],first:chunk,peer:chunk,
              CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY}
        def read():
            known=declarations(exact,docs)
            boot=boot_population(exact,docs,known)
            return list(asset_use_candidates(target,exact,known,boot))
        rows=read()
        self.assertEqual(len(rows),2)
        for row in rows:
            self.assertEqual(row['duplicateDeclaredOwners'],[first,peer])
            self.assertTrue(set(paths)<=row['dependencies'].keys())
            self.assertEqual(row['ownershipPopulation'],'LITERAL_PEERS')
        docs[peer]=['unknown()']
        exact[peer]=dict(mode='100644',oid='changed')
        held,=read()
        self.assertEqual(held['ownershipPopulation'],'OPAQUE')
        self.assertEqual(held['dependencies'][peer]['oid'],'changed')
        self.assertFalse(held['runtimeLoadingEstablished'] or held['wholeClauseCarried'])
