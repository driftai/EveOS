"""Build a nonqualifying endpoint impact receipt from two exact pinned scorecards."""
import argparse
import json
from pathlib import Path
import re
from subprocess import CalledProcessError

from invalidation import plan
from snapshot import git


def pinned_scorecard_impact(repo, base, pair):
    """Bind retained scorecard endpoints to Git; don't run another assessment."""
    from advisory_query import View
    from snapshot import snapshot

    if any(not re.fullmatch(r'[a-f0-9]{64}', pair[i]) for i in (1, 3)):
        raise ValueError('Scorecard impact requires two exact SHA-256 summary pins')
    head = git(repo, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    old = git(repo, 'rev-parse', '--verify', '--end-of-options', base+'^{commit}').decode().strip()
    if old == head or git(repo, 'merge-base', old, head).decode().strip() != old:
        raise ValueError('Scorecard impact requires a distinct exact ancestor base')
    if git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all'):
        raise ValueError('Scorecard impact requires a clean candidate checkout')
    views = []
    for ref, directory, pin in ((old, *pair[:2]), (head, *pair[2:])):
        view = View(repo, ref, Path(directory).resolve(), pin)
        _, _, entries = snapshot(repo, ref)
        git_objects = {(e.path, e.oid, e.mode) for e in entries}
        graph_objects = {(n['path'], n['oid'], n['mode']) for n in view.graph['nodes']}
        row_objects = {(n['path'], n['revision'], n['mode']) for n in view.rows.values()}
        graph_ids = {(n['id'], n['path']) for n in view.graph['nodes']}
        row_ids = {(n['id'], n['path']) for n in view.rows.values()}
        if (len(view.graph['nodes']) != len(entries) or len(view.rows) != len(entries)
                or git_objects != graph_objects or git_objects != row_objects or graph_ids != row_ids):
            raise ValueError('Pinned scorecard graph and census do not match exact Git objects')
        views.append(view)
    prior, current = views
    identity = prior.graph.get('analyzerIdentity')
    if not identity or identity != current.graph.get('analyzerIdentity'):
        raise ValueError('Pinned scorecard analyzers differ or are unavailable')
    result = plan(prior.graph, current.graph)
    if git(repo, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip() != head or git(
            repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all'):
        raise ValueError('Candidate moved while generating DEX impact receipt')
    return dict(result, sourceScorecardPins=dict(old=pair[1], new=pair[3]), oldCommit=old, newCommit=head)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path,required=True)
    p.add_argument('--base',required=True)
    p.add_argument('--scorecard-pair',nargs=4,required=True,
                   metavar=('PRIOR','PRIOR_SHA256','CURRENT','CURRENT_SHA256'))
    a=p.parse_args()
    try:
        result=pinned_scorecard_impact(a.repo,a.base,a.scorecard_pair)
    except (ValueError, OSError, CalledProcessError, KeyError, TypeError) as error:
        p.error(str(error))
    print(json.dumps(result,separators=(',', ':')))
