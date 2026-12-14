"""Three-draft conflict preview must never authorize a tree or bypass replay."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import unittest
import uuid

from ledger import endpoint_conflicts, reconcile, seed, transition
from ledger_genesis import canonical
from snapshot import snapshot
import test_dex


class ConcurrentDrafts(unittest.TestCase):
    def test_unchanged_identity_and_equal_revisions_do_not_conceal_two_other_conflicts(self):
        fixture=test_dex.GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        repo=fixture.root
        head,tree,entries=snapshot(repo)
        base=seed(head,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})
        paths=['tools/demo/a.js','tools/demo/b.js']
        def branch(name):
            fixture.git('switch','-q','--detach',head)
            for path in paths:
                fixture.write(path,name.encode())
            fixture.write('space name.py',b'# shared revision')
            fixture.write('new.js',b'// same bytes but separate birth')
            fixture.git('add','--',*paths,'space name.py','new.js')
            fixture.git('commit','-qm',name)
            return transition(base,*snapshot(repo))[0]

        left,right=branch('left'),branch('right')
        actual=endpoint_conflicts(base,left,right)
        self.assertEqual(actual['conflictCount'],3)
        self.assertEqual(sorted(r['base']['path'] for r in actual['conflicts'] if 'base' in r),paths)
        competing=actual['conflicts'][-1]
        self.assertEqual((competing['kind'],competing['path']),('COMPETING_ACTIVE_PATH','new.js'))
        self.assertEqual(len(set(competing['ids'])),2)
        self.assertFalse(actual['historyVerified'] or actual['mergeAuthorized'])
        self.assertEqual(endpoint_conflicts(base,base,right)['conflicts'],[])
        with self.assertRaisesRegex(ValueError,'Concurrent identity conflict'):
            reconcile(base,left,right,*snapshot(repo))

        command=[sys.executable,'-B',str(Path(__file__).with_name('dex.py')),
                 'reconcile-ledgers','--repo',str(repo),'--preview-conflicts']
        for side,doc in zip(('base','left','right'),(base,left,right)):
            file=fixture.base/(side+'.json')
            raw=canonical(doc)
            file.write_bytes(raw)
            command.extend(['--'+side+'-ledger',str(file),'--'+side+'-sha256',sha256(raw).hexdigest()])
        before=snapshot(repo)
        result=subprocess.run(command,check=True,capture_output=True)
        self.assertEqual(json.loads(result.stdout)['conflicts'],actual['conflicts'])
        out=fixture.base/'forbidden'
        for invalid in (command[:-2],command[:-1]+['0'*64],command+['--out',str(out)],command+['--ref','HEAD']):
            self.assertNotEqual(subprocess.run(invalid,capture_output=True).returncode,0)
        self.assertFalse(out.exists())
        self.assertEqual(before,snapshot(repo))

    def test_invalid_history_shape_cannot_be_reported_as_a_clean_endpoint(self):
        from snapshot import Entry
        entry=Entry('a.py','100644','blob','a'*40,1)
        base=seed('b'*40,'c'*40,[entry],{entry.path:str(uuid.uuid4())})
        with self.assertRaisesRegex(ValueError,'dropped a reserved identity'):
            endpoint_conflicts(base,base,dict(base,records=[]))
        with self.assertRaisesRegex(ValueError,'established identity ancestry'):
            endpoint_conflicts(base,base,dict(base,records=[dict(base['records'][0],born='d'*40)]))
