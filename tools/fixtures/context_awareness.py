"""Compare the existing tracked engineering inventory with explicit awareness.
Discovery is not authority, acceptance, deployment or permission to reopen work.
"""
import hashlib
import json
import re
from context_inventory import classify

CATEGORIES = ('docs', 'tests', 'smokes', 'qualification', 'fixtures')
STATES = ('active', 'completed', 'superseded', 'deferred', 'unverified')
BOUND = 8192


def require(condition, code):
    if not condition:
        raise ValueError(code)


def hex_id(value, length=40):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def eligible(path):
    # Never accept traversal, absolute names, or private evidence as awareness inputs.
    return (isinstance(path, str) and len(path) <= 512 and not path.startswith('/')
            and all(p not in ('', '.', '..') for p in path.split('/')) and classify(path) is not None
            and not (path.endswith(('.md', '.json')) and re.search(
                r'(^|[/_.-])(private|secret[s]?|credential[s]?|receipt[s]?|diagnostics)([/_.-]|$)', path, re.I)))


def checked_assets(rows, *, filter_private=False):
    require(isinstance(rows, list) and len(rows) <= BOUND, 'AWARENESS_ASSET_BOUND')
    result = {}
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'path', 'gitBlob'}, 'AWARENESS_ASSET_SCHEMA')
        name = row['path']
        if filter_private and not eligible(name):
            continue
        require(eligible(name) and hex_id(row['gitBlob']), 'AWARENESS_ASSET_IDENTITY')
        require(name not in result, 'AWARENESS_DUPLICATE_ASSET')
        result[name] = row['gitBlob']
    return result


def inventory_assets(inventory):
    require(inventory.get('schema') == 1 and inventory.get('status') == 'PASS'
            and hex_id(inventory.get('commit')), 'AWARENESS_INVENTORY_SCHEMA')
    require(set(inventory['assets']) == set(CATEGORIES), 'AWARENESS_INVENTORY_CATEGORIES')
    return checked_assets([row for key in CATEGORIES for row in inventory['assets'][key]], filter_private=True)


def identity(value):
    require(isinstance(value, dict) and set(value) == {'commit', 'tree'}
            and all(hex_id(v) for v in value.values()), 'AWARENESS_SOURCE_IDENTITY')
    return dict(value)


def cursor(value):
    if value is None:
        return None
    require(isinstance(value, dict) and set(value) == {'commit', 'tree', 'receiptSha256'}
            and hex_id(value['receiptSha256'], 64), 'AWARENESS_CURSOR_SCHEMA')
    identity({k: value[k] for k in ('commit', 'tree')})
    return dict(value)


def awareness_from_inventory(inventory):
    rows = inventory_assets(inventory)
    return {'schema': 1, 'reviewed': [{'path': p, 'gitBlob': b} for p, b in sorted(rows.items())],
            'authority': None, 'routing': None, 'claims': []}


def reconcile(inventory, source, awareness, *, basis):
    source = identity(source)
    require(source['commit'] == inventory.get('commit'), 'AWARENESS_INVENTORY_SOURCE_MISMATCH')
    require(basis in ('reviewed', 'parent', 'none'), 'AWARENESS_BASIS')
    require(isinstance(awareness, dict) and set(awareness) == {'schema', 'reviewed', 'authority', 'routing', 'claims'}
            and awareness['schema'] == 1, 'AWARENESS_INPUT_SCHEMA')
    current = inventory_assets(inventory)
    reviewed = checked_assets(awareness['reviewed'])
    authority, routing = cursor(awareness['authority']), cursor(awareness['routing'])
    findings = []
    for path in sorted(set(current) | set(reviewed)):
        old, new = reviewed.get(path), current.get(path)
        if old == new:
            continue
        code = ('UNREVIEWED_ASSET' if old is None else 'MISSING_ASSET' if new is None else 'CHANGED_ASSET')
        findings.append({'code': code, 'path': path, 'previousBlob': old, 'currentBlob': new})
    continuity = 'NOT_SUPPLIED'
    if authority is not None or routing is not None:
        continuity = 'MATCH' if authority is not None and authority == routing else 'MISMATCH'
        if continuity == 'MISMATCH':
            findings.append({'code': 'STALE_OR_MISSING_CURSOR', 'authority': authority, 'routing': routing})
    claims = awareness['claims']
    require(isinstance(claims, list) and len(claims) <= 256, 'AWARENESS_CLAIM_BOUND')
    carried, seen = [], set()
    for claim in claims:
        require(isinstance(claim, dict) and set(claim) == {'id', 'status', 'owner', 'evidenceSha256'}, 'AWARENESS_CLAIM_SCHEMA')
        cid = claim['id']
        require(isinstance(cid, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}', cid) is not None
                and cid not in seen and claim['status'] in STATES and hex_id(claim['evidenceSha256'], 64), 'AWARENESS_CLAIM_IDENTITY')
        seen.add(cid)
        owner = checked_assets([claim['owner']]); path, blob = next(iter(owner.items()))
        present = current.get(path)
        state = 'MATCH' if present == blob else 'MISSING' if present is None else 'CHANGED'
        if state != 'MATCH':
            findings.append({'code': 'OWNER_' + state, 'claimId': cid, 'path': path, 'previousBlob': blob, 'currentBlob': present})
        carried.append({**claim, 'ownerWitness': state, 'qualification': 'NOT_REASSESSED', 'action': 'REVIEW_ONLY'})
    return {'schema': 1, 'status': 'BLOCKED' if continuity == 'MISMATCH' else 'PASS', 'source': source, 'basis': basis,
            'inputSha256': digest(awareness), 'inventorySha256': digest(current), 'assetCount': len(current),
            'continuity': continuity, 'findings': findings, 'carriedClaims': carried,
            'meaning': 'Source presence and awareness differences only; no automatic review, closure, qualification or authorization.'}


def validate_report(report, inventory, source, awareness, *, basis):
    require(report == reconcile(inventory, source, awareness, basis=basis), 'AWARENESS_REPORT_INCOMPLETE_OR_CHANGED')
    return report
