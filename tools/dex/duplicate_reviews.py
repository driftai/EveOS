"""Shared exact-input review context for analyzer and impact advice."""
from collections import defaultdict
import json
import re
import subprocess


DUPLICATE_REVIEW_DATA = 'tools/dex/duplicate_reviews.json'


def review_contexts(repo, commit, tracked, raw, *, rows=None, subjects=None):
    """Yield bounded historical fixture contracts, not fresh coverage."""
    from advisory_reviews import DISPOSITIONS
    from cell_review import require, unique_fields
    from historical_qualification_evidence import linear_changes

    if raw is None:
        return
    data = json.loads(raw, object_pairs_hook=unique_fields)
    require(data['schema'] == 'eveos.dex.duplicate-review-context.v1'
            and isinstance(data['reviews'], list) and len(data['reviews']) <= 48,
            'Invalid retained duplicate review data')
    histories, seen = {}, set()
    # Pre-resolve unique review origins in one batched rev-list + SQLite cache lookup.
    if repo is not None:
        from dex_blob_cache import cached_linear_changes
        origins = {r.get('reviewedAt') for r in data['reviews'] if isinstance(r, dict)
                   and isinstance(r.get('reviewedAt'), str) and re.fullmatch(r'[a-f0-9]{40}', r['reviewedAt'])}
        histories.update(cached_linear_changes(repo, commit, origins, limit=512))
    for review in data['reviews']:
        disposition, sources, tests, origin = (review[key] for key in ('disposition', 'sources', 'tests', 'reviewedAt'))
        repair = disposition == 'avoidable-duplication'
        require(disposition in DISPOSITIONS & {'intentional-redundancy', 'avoidable-duplication'}
                and isinstance(sources, list) and len(sources) == 2
                and isinstance(tests, list) and 1 <= len(tests) <= 8
                and isinstance(origin, str) and re.fullmatch(r'[a-f0-9]{40}', origin)
                and isinstance(review['contract'], str) and 8 <= len(review['contract']) <= 500,
                'Invalid duplicate review scope')
        extra = [review['replacement']] if repair else []
        if repair:
            require(isinstance(review['beforeCommit'], str)
                    and re.fullmatch(r'[a-f0-9]{40}', review['beforeCommit']) and review['beforeCommit'] != origin,
                    'A consolidation must name its exact before snapshot')
        roles = review.get('roles', {})
        require(isinstance(roles, dict) and (not roles or not repair)
                and set(roles) <= set(sources) and all(role == 'contains-fallback' for role in roles.values()),
                'Invalid retained role context')
        dependencies = review.get('dependencies', [])
        require(isinstance(dependencies, list) and len(dependencies) <= 8
                and all(isinstance(path, str) and path for path in dependencies)
                and len(set(dependencies)) == len(dependencies)
                and not set(dependencies).intersection(sources + tests + extra),
                'Invalid retained review dependencies')
        bound = set(sources + tests + extra + dependencies)
        pair = frozenset(sources)
        require(all(isinstance(path, str) for path in bound) and len(pair) == 2 and pair not in seen,
                'Repeated or invalid duplicate review pair')
        seen.add(pair)
        if subjects is not None and not subjects.intersection(sources + extra + dependencies):
            continue
        a, b = sources
        matches = [peer for path, other in ((a, b), (b, a))
                   for peer in (rows or {}).get(path, {}).get('peers', []) if peer['path'] == other]
        if rows is not None and not repair and not matches:
            continue
        if origin not in histories:
            try:
                histories[origin] = linear_changes(repo, origin, commit, limit=512)
            except subprocess.CalledProcessError:
                histories[origin] = None
        changed = histories[origin]
        if changed is None:
            state = 'REVIEW_HISTORY_UNAVAILABLE'
        elif bound & changed or not bound <= tracked or (repair and matches):
            state = 'REASSESS_CHANGED_INPUTS'
        else:
            state = 'REVIEWED_CONSOLIDATION' if repair else 'REVIEWED_DISTINCT_CONTRACT'
        context = dict(review, state=state, disposition=disposition if state.startswith('REVIEWED_') else 'unresolved',
                       changedBoundPaths=None if changed is None else sorted(bound & changed),
                       missingBoundPaths=sorted(bound - tracked),
                       basis='RETAINED_FIXTURE_REVIEW; named sources, tests and dependencies only, not a fresh test or full dependency proof')
        yield context, matches, repair


def duplicate_review_evidence(snap, rows):
    repairs = defaultdict(list)
    for context, matches, repair in review_contexts(
            snap.repo, snap.commit, snap.by_path.keys(), snap.text.get(DUPLICATE_REVIEW_DATA), rows=rows):
        for peer in matches:
            peer['review'] = context
        if repair:
            for path in set(context['sources'] + [context['replacement']]) & snap.by_path.keys():
                repairs[path].append(context)
    return {path: dict(reviews=reviews) for path, reviews in repairs.items()}
