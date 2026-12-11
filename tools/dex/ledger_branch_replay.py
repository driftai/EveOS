"""Recompose linear branch draft evidence by replaying the native advance packet."""
import json
from pathlib import Path
import re

from cell_review import read_bounded, require, sha, unique_fields
from cell_review_policy import read_json

SUMMARY = 'summary.json'
LEDGER = 'identity-ledger-draft.json'
EVENTS = 'lineage-advance-events.json'
MAX_STEPS_PER_BRANCH = 32
OBJECT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


def declarations(data):
    events = json.loads(data, object_pairs_hook=unique_fields)
    require(isinstance(events, list), 'Branch step events must be a JSON array')
    moves, restores = [], []
    for event in events:
        require(isinstance(event, dict), 'Branch step event must be a JSON object')
        kind = event.get('kind')
        if kind not in ('move', 'restore'):
            continue
        source = event.get('priorPath' if kind == 'move' else 'id')
        target = event.get('path')
        require(isinstance(source, str) and isinstance(target, str),
                'Branch step transition declaration must name an exact source and path')
        (moves if kind == 'move' else restores).append((source, target))
    return moves, restores


def verify_side(repo, base, base_pin, expected, tip_pin, steps):
    # Delayed import retains the native ledger/cell-review module ownership.
    from ledger_genesis import advance_edge

    prior, digest, proofs = base, base_pin, []
    for folder, pin in steps:
        directory = Path(folder).absolute()
        require(not directory.resolve().is_relative_to(repo.resolve()),
                'Branch step evidence must be outside the checkout')
        summary = read_json(directory / SUMMARY, pin)
        require(isinstance(summary.get('commit'), str) and OBJECT.fullmatch(summary['commit']),
                'Branch step commit must be an exact Git object')
        require(summary.get('priorLedgerSha256') == digest and summary.get('parent') == prior['commit'],
                'Branch step does not bind the preceding pinned draft and parent')
        recorded_events = read_bounded(directory / EVENTS)
        moves, restorations = declarations(recorded_events)
        current, packet, generated = advance_edge(repo, prior, digest, summary['commit'],
                                                  moves=moves, restorations=restorations)
        require(sha(packet[SUMMARY]) == pin,
                'Branch step summary does not match native replay')
        require(packet[EVENTS] == recorded_events,
                'Branch step events do not match native replay')
        require(packet[LEDGER] == read_bounded(directory / LEDGER),
                'Branch step ledger does not match native replay')
        digest = generated['ledgerSha256']
        proofs.append(dict(commit=generated['commit'], tree=generated['tree'], summarySha256=pin,
                           priorLedgerSha256=generated['priorLedgerSha256'], ledgerSha256=digest))
        prior = current
    require(prior == expected and digest == tip_pin,
            'Branch replay does not reach the exact pinned tip ledger')
    return proofs


def verify_branch_replays(repo, base, sides, digests, witnesses):
    grouped = {'left': [], 'right': []}
    for label, folder, pin in witnesses:
        require(label in grouped, 'Invalid branch step witness side')
        require(len(grouped[label]) < MAX_STEPS_PER_BRANCH, 'Branch step limit exceeded')
        grouped[label].append((folder, pin))
    return {label: verify_side(repo, base, digests['base'], side, digests[label], grouped[label])
            for label, side in zip(('left', 'right'), sides) if grouped[label]}

