"""Tests of exact pinned scorecard input and endpoint receipt boundaries."""
import json
from pathlib import Path
import unittest

from awareness import SCHEMA
from interconnectivity import SCHEMA as CONTEXT_SCHEMA
from snapshot import snapshot


class PinnedScorecardImpactTests(unittest.TestCase):
    def test_native_generation_binds_scorecard_pins_and_exact_git_census(self):
        from tempfile import TemporaryDirectory
        from cell_review import canonical, sha
        from pinned_scorecard_impact import pinned_scorecard_impact
        from snapshot import git

        with TemporaryDirectory() as directory:
            home=Path(directory).resolve()
            repo=home/'repo'
            repo.mkdir()
            git(repo,'init','-q')
            git(repo,'config','user.name','Fixture')
            git(repo,'config','user.email','fixture@example.invalid')
            git(repo,'config','commit.gpgsign','false')
            git(repo,'config','core.autocrlf','false')
            source=repo/'fixture.py'
            stable=repo/'unchanged.py'
            stable.write_text('stable = 1\n',encoding='utf-8')

            def card(label, value):
                source.write_text(f'value = {value}\n',encoding='utf-8')
                git(repo,'add','--',source.name,stable.name)
                git(repo,'commit','-qm',label)
                commit,tree,entries=snapshot(repo)
                nodes=[dict(id=e.path,path=e.path,oid=e.oid,mode=e.mode,
                            subsystem='fixture',category='source-candidate') for e in entries]
                graph=dict(schema=SCHEMA,commit=commit,tree=tree,analyzerIdentity='a'*64,
                           nodes=nodes,edges=[],groups=[])
                context=dict(schema=CONTEXT_SCHEMA,commit=commit,tree=tree,
                             contexts=[],memberships=[],links=[])
                artifacts={'graph.json':canonical(graph),'contexts.json':canonical(context),
                           'advisory-candidates.json':canonical({'groups':[]}),
                           'cell-scorecard.jsonl':b''.join(canonical(dict(
                               id=n['id'],path=n['path'],revision=n['oid'],mode=n['mode'])) for n in nodes)}
                target=home/label
                target.mkdir()
                for name,raw in artifacts.items():
                    (target/name).write_bytes(raw)
                summary=dict(commit=commit,tree=tree,activeCells=len(nodes),advisory={'schema':'eveos.dex.advisory.v1'},
                             artifactHashes={name:sha(raw) for name,raw in artifacts.items()})
                body=canonical(summary)
                (target/'summary.json').write_bytes(body)
                return commit,target,sha(body)

            old,prior,prior_pin=card('prior',1)
            head,current,current_pin=card('current',2)
            pair=str(prior),prior_pin,str(current),current_pin
            result=pinned_scorecard_impact(repo,old,pair)
            self.assertEqual((result['oldCommit'],result['newCommit']),(old,head))
            self.assertEqual(result['sourceScorecardPins'],dict(old=prior_pin,new=current_pin))
            self.assertEqual([row['path'] for row in result['candidates']],[source.name])
            self.assertEqual(result['qualification'],'NOT_QUALIFIED')
            with self.assertRaisesRegex(ValueError,'stale for this ref'):
                pinned_scorecard_impact(repo,old,(*pair[:2], str(prior), prior_pin))
            with self.assertRaisesRegex(ValueError,'summary digest differs'):
                pinned_scorecard_impact(repo,old,(*pair[:3], '0'*64))

            graph_path=current/'graph.json'
            summary_path=current/'summary.json'
            original_graph=graph_path.read_bytes()
            original_summary=summary_path.read_bytes()
            for field,wrong,error in (
                ('oid','0'*40,'census do not match exact Git objects'),
                ('analyzerIdentity','b'*64,'analyzers differ or are unavailable'),
            ):
                with self.subTest(field=field):
                    graph=json.loads(original_graph)
                    if field=='oid':
                        graph['nodes'][0][field]=wrong
                    else:
                        graph[field]=wrong
                    graph_path.write_bytes(canonical(graph))
                    summary=json.loads(original_summary)
                    summary['artifactHashes']['graph.json']=sha(graph_path.read_bytes())
                    summary_path.write_bytes(canonical(summary))
                    with self.assertRaisesRegex(ValueError,error):
                        pinned_scorecard_impact(repo,old,(*pair[:3],sha(summary_path.read_bytes())))
            graph_path.write_bytes(original_graph)
            summary_path.write_bytes(original_summary)
            source.write_text('uncommitted = True\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'requires a clean candidate checkout'):
                pinned_scorecard_impact(repo,old,pair)

    def test_cli_help_entrypoint_exposes_scorecard_pair_flag(self):
        import os, subprocess, sys
        script = Path(__file__).resolve().with_name('pinned_scorecard_impact.py')
        env = dict(os.environ, PYTHONPATH=str(script.parent))
        proc = subprocess.run([sys.executable, '-B', str(script), '--help'],
                              capture_output=True, text=True, env=env, timeout=15)
        self.assertEqual(proc.returncode, 0)
        self.assertIn('--scorecard-pair', proc.stdout)
