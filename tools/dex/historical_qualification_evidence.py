"""Reopen retained native fixture references only across unchanged documented inputs."""
from collections import defaultdict
import json

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from qualification_evidence import catalog, contract_observations, registered_dependencies
from snapshot import git


def qualification_generations(repo, ledger, bindings):
    """Partition exact-current reports and authenticate historical source coordinates."""
    from snapshot import commit_coordinates
    import re

    current, historical = [], []
    require(len(bindings)<=12 and len({pin for _,pin in bindings})==len(bindings),
            'Repeated or excessive qualification reports')
    for path,pin in bindings:
        raw = read_bounded(path.absolute())
        require(isinstance(pin,str) and HEX.fullmatch(pin) and sha(raw)==pin,
                'Qualification evidence digest differs')
        report=json.loads(raw,object_pairs_hook=unique_fields)
        source=report.get('inputSourceMaterial') or {}
        original=source.get('head')
        require(isinstance(original,str) and re.fullmatch(r'[0-9a-f]{40}',original),
                'Qualification evidence lacks an exact source commit')
        if original==ledger['commit']:
            current.append((path,pin))
        else:
            origin=commit_coordinates(repo,original)
            require(origin==(original,source.get('tree')),'Historical qualification source tree differs')
            historical.append((path,pin,*origin))
    return current,historical


def linear_changes(repo, original, head, *, limit=64):
    """Return every changed path along a bounded, complete no-merge ancestry."""
    if head == original:
        return set()
    # Read parent links in one batch. The bound and merge checks happen before reading
    # path changes; matching endpoint trees alone would miss an edit later reverted.
    history = git(repo, 'rev-list', '--first-parent', '--parents', f'--max-count={limit + 1}',
                  head, '--').decode('ascii').splitlines()
    expected = head
    for line in history:
        commit, *parents = line.split()
        if commit != expected:
            break
        if commit == original:
            raw = git(repo, 'log', '--format=', '--no-show-signature', '--no-notes',
                      '--full-history', '--no-ext-diff', '--no-renames', '--ignore-submodules=none',
                      '--name-only', '-z',
                      f'{original}..{head}', '--')
            return {path.decode('utf-8') for path in raw.split(b'\0') if path}
        if len(parents) != 1:
            break
        expected = parents[0]
    return None


def historical_fixture_references(repo, entries, ledger, historical):
    """Reuse only native fixture evidence with uninterrupted known registered inputs."""
    from runtime_statement_evidence import regular
    from snapshot import snapshot, commit_coordinates
    from subprocess import CalledProcessError

    if not historical:
        return {},[]
    head=ledger['commit']
    active={r['path']:r for r in ledger['records'] if r['state']=='active'}
    current=regular(entries)
    current_catalog=catalog(repo,head)
    result=defaultdict(list)
    summary=[]
    for path,pin,original,tree in historical:
        # A native affected log lives under its original checkout, not the current one.
        resolved=path.resolve()
        owner=repo
        if len(resolved.parents)>=6 and tuple(p.name for p in resolved.parents[1:5])==(
                'timed-qualification','smoke-results','runtime','data'):
            owner=resolved.parents[5]
        old_head,old_tree,old_entries=snapshot(repo,original)
        require((old_head,old_tree)==(original,tree),'Historical qualification coordinates differ')
        # The exact native reader owns report/log correspondence. Reopen at the
        # original checkout root only when its Git objects prove the same tree.
        try:
            owner_coordinates=commit_coordinates(owner,original)
        except (OSError,CalledProcessError,ValueError):
            owner_coordinates=None
        if owner_coordinates!=(original,tree):
            summary.append(dict(sha256=pin,originalCommit=original,originalTree=tree,
                                reusedFixturePairs=0,wholeClauseCarried=False,
                                reason='Original native log checkout is unavailable'))
            continue
        records,_=contract_observations(owner,old_entries,dict(commit=original,tree=tree),[(path,pin)])
        old=regular(old_entries)
        old_catalog=catalog(repo,original)
        edge_changes=linear_changes(repo,original,head)
        pairs=0
        for subject,contracts in records.items():
            cell=active.get(subject)
            if not cell or edge_changes is None:
                continue
            try:
                git(repo,'merge-base','--is-ancestor',cell['born'],original)
            except (KeyError,CalledProcessError):
                continue
            for contract in contracts:
                fixture=contract['fixture']
                policy=old_catalog[fixture]
                if (contract['evidenceKind']!='VALIDATED_FIXTURE_CONTRACT' or policy!=current_catalog.get(fixture)
                        or subject not in policy['sources']):
                    continue
                lockfiles={'package-lock.json','npm-shrinkwrap.json'} & (old.keys() | current.keys())
                known=registered_dependencies(policy,old) | lockfiles
                prefix=policy.get('dependencyPrefix')
                if prefix and any(k.startswith(prefix) for k in edge_changes):
                    continue
                if (known!=(registered_dependencies(policy,current) | lockfiles) or known & edge_changes
                        or not known<=old.keys() or not known<=current.keys()
                        or any((old[k].mode,old[k].oid)!=(current[k].mode,current[k].oid) for k in known)
                        or (cell['mode'],cell['oid'],contract['revision'])!=(
                            current[subject].mode,current[subject].oid,current[subject].oid)):
                    continue
                exact={k:dict(mode=old[k].mode,oid=old[k].oid) for k in sorted(known)}
                result[subject].append(dict(fixture=fixture,cell=cell['id'],sourceRevision=cell['oid'],
                    originalCommit=original,originalTree=tree,reportSha256=pin,
                    registeredDependenciesSha256=sha(canonical(exact)),registeredDependencyCount=len(exact),
                    state='HISTORICAL_BOUNDED_FIXTURE_REFERENCE',wholeClauseCarried=False))
                pairs+=1
        summary.append(dict(sha256=pin,originalCommit=original,originalTree=tree,
                            reusedFixturePairs=pairs,wholeClauseCarried=False))
    return result,summary
