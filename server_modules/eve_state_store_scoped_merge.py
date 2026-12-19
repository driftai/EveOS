"""Conservative tab/card merge gate; not a production route or authorization layer."""
from collections import Counter
from copy import deepcopy

from server_modules.eve_state_store_transaction import require

from server_modules.eve_state_store_detached import FIELD as DETACHED, exact_wire as _wire, validate_detached

COLLECTIONS = (('bookmarks','links'), ('bookmarks','folders'), ('bookmarks','pins'),
               ('library','categories'), ('library','connections'))


def _validate(state, *, full):
    sections = {'metadata','bookmarks','library','knowledge','audioflix'} | ({DETACHED} if full else set())
    require(isinstance(state, dict) and set(state) <= sections, 'Unknown state section')
    require(isinstance(state.get('metadata'), dict), 'Metadata required')
    for section, fields in {'bookmarks': {'links':list,'folders':dict,'pins':list,'config':dict},
                            'library': {'categories':dict,'connections':list},
                            'knowledge': {'scopedStorage':dict}}.items():
        obj=state.get(section)
        require(isinstance(obj,dict) and set(obj)==set(fields) and all(isinstance(obj[k],t) for k,t in fields.items()), 'Incomplete or unknown section: '+section)
    validate_detached(state)
    if full or 'audioflix' in state:
        require(isinstance(state.get('audioflix'),dict), 'Explicit AudioFlix required')
    for section,key in (('bookmarks','links'),('library','connections')):
        rows=state[section][key]
        require(all(isinstance(r,dict) and isinstance(r.get('id'),str) and r['id'] for r in rows), 'Missing record ID')
        require(len({r['id'] for r in rows})==len(rows), 'Duplicate record ID')


def _items(value):
    return Counter(map(_wire,value))


def _equal(a,b):
    return _items(a)==_items(b) if isinstance(a,list) and isinstance(b,list) else _wire(a)==_wire(b)


def _outside(full, selected):
    if isinstance(full,dict):
        require(isinstance(selected,dict) and all(k in full and _wire(full[k])==_wire(v) for k,v in selected.items()), 'Projection differs from source map')
        return {k:v for k,v in full.items() if k not in selected}
    require(isinstance(full,list) and isinstance(selected,list), 'Invalid collection projection')
    total, subset = _items(full), _items(selected)
    require(not subset-total, 'Projection differs from source records')
    return total-subset


def _outside_order(full, selected):
    remaining = _items(selected)
    result = []
    for record in full:
        key = _wire(record)
        if remaining[key]: remaining[key] -= 1
        else: result.append(key)
    return result


def _check_selected_folder_pin_targets(base, result, submitted_pins):
    """Reject new dangling references, without repairing preexisting orphaned pins."""
    selected = [pin for pin in submitted_pins if pin.get('targetType')=='folder']
    if not selected:
        return
    from server_modules.eve_state_store_layers_folders import _folder_nodes_for_tree
    from server_modules.eve_state_store_layers_pins import _pin_target_context
    from server_modules.eve_state_store_layers_shared import _scoped_key

    prior = {_wire(pin) for pin in base['bookmarks']['pins'] if pin.get('targetType')=='folder'}
    indexed = {}
    def matches(state,key,folder):
        cache_key = (id(state),key)
        if cache_key not in indexed:
            tree = state['bookmarks']['folders'].get(key)
            indexed[cache_key] = Counter(node.get('id') for node in _folder_nodes_for_tree(tree))
        return indexed[cache_key][folder]
    for pin in selected:
        identity = pin.get('targetId')
        require(isinstance(identity,str) and identity.count('::')>=2, 'Folder Quick Pin target is not exact')
        target = _pin_target_context(pin)
        key = _scoped_key(target['workspace_id'],target['category_name'])
        folder = target['folder_id']
        require(folder and identity==f'{key}::{folder}', 'Folder Quick Pin target is not exact')
        after = matches(result,key,folder)
        if after==1:
            continue
        require(after==0 and _wire(pin) in prior and matches(base,key,folder)==0,
                'Folder Quick Pin target would be missing or ambiguous')


def merge_scoped_state(base, incoming, *, layer, workspace_id, category_name='', extract=None, merge=None,
                       _reset_card_pins=False):
    """Use real layer semantics, but fail closed on loss, normalization or scope widening.

    Only tab/card content is admitted. Global config/hierarchy, knowledge, AudioFlix
    and metadata are retained from base, never modified through a scoped save.
    Compare logical JSON values without collapsing Boolean and number types.
    Submitted selected records are replacements, not patches for omitted fields.
    Raw envelopes and opaque files have a separate stage-write guard.
    Caller must obtain base and commit result under one authoritative lock/token.
    """
    require(layer in ('tab','card') and isinstance(workspace_id,str) and workspace_id and workspace_id==workspace_id.strip(), 'Unsupported scope')
    require(isinstance(category_name,str) and category_name==category_name.strip() and bool(category_name)==(layer=='card'), 'Invalid category scope')
    _validate(base,full=True); _validate(incoming,full=False)
    if extract is None or merge is None:
        from server_modules.eve_state_store_layers import extract_layer_state, merge_layer_state
        extract=extract or extract_layer_state; merge=merge or merge_layer_state
    scope=dict(layer=layer,workspace_id=workspace_id,category_name=category_name)
    project=lambda state:extract(deepcopy(state),**scope)
    old=project(base); submitted=project(incoming)
    identity={'type':'workspace' if layer=='tab' else 'card','workspaceId':workspace_id}
    if layer=='card':identity['categoryName']=category_name
    require(all(incoming['metadata'].get(k)==v for k,v in identity.items()) and not any(incoming['metadata'].get(k) for k in ('folderId','bookmarkId')), 'Payload selection mismatch')
    require(_equal(incoming['bookmarks']['config'],old['bookmarks']['config'])
            and _equal(incoming['knowledge'],old['knowledge']), 'Global configuration or knowledge change held')
    require('audioflix' not in incoming or _equal(incoming['audioflix'],base['audioflix']), 'Global AudioFlix change held')
    # Projection must contain every submitted item; filtering must never silently
    # discard a record that belongs to another workspace/card.
    for section,key in COLLECTIONS:
        require(_equal(incoming[section][key],submitted[section][key]), 'Out-of-scope or noncanonical input: '+key)
    checks = COLLECTIONS
    if _reset_card_pins:
        require(layer == 'card' and not incoming['bookmarks']['pins'], 'Reset pins require an empty card selection')
        checks = tuple(member for member in COLLECTIONS if member != ('bookmarks','pins'))
    outside={ (s,k):_outside(base[s][k],old[s][k]) for s,k in checks }
    # IDs are globally unique even when scoped data is edited.
    for s,k in (('bookmarks','links'),('library','connections')):
        selected_ids={r['id'] for r in old[s][k]}
        foreign={r['id'] for r in base[s][k] if r['id'] not in selected_ids}
        require(not foreign.intersection(r['id'] for r in incoming[s][k]), 'Cross-scope ID collision')
    merged=merge(deepcopy(base),deepcopy(incoming),**scope)
    # Legacy merge drops AudioFlix and can change shared knowledge and active
    # workspace/config. None of these are part of the admitted mutation.
    result=deepcopy(base)
    for s,k in COLLECTIONS:result[s][k]=deepcopy(merged[s][k])
    _validate(result,full=True)
    _check_selected_folder_pin_targets(base,result,incoming["bookmarks"]["pins"])
    after=project(result)
    if _reset_card_pins:
        from server_modules.eve_state_store_layers_pins import _normalize_quick_pins, _pin_matches_card_scope

        links = base['bookmarks']['links']
        retained = [pin for pin in base['bookmarks']['pins']
                    if not _pin_matches_card_scope(pin, workspace_id, category_name, links=links)]
        expected_pins = _normalize_quick_pins(retained, links=links)
        require(len(expected_pins) == len(retained) and not after['bookmarks']['pins']
                and _wire(result['bookmarks']['pins']) == _wire(expected_pins),
                'Card reset changed unrelated pin identity, content or ordering')
    for s,k in checks:
        require(_equal(after[s][k],incoming[s][k]), 'Scoped merge lost or changed input: '+k)
        after_outside = _outside(result[s][k],after[s][k])
        require(_equal(after_outside,outside[s,k]), 'Scoped merge changed unrelated data: '+k)
        if isinstance(base[s][k], list):
            require(_outside_order(base[s][k],old[s][k])==_outside_order(result[s][k],after[s][k]), 'Scoped merge reordered unrelated data: '+k)
    return result


def reset_card_content(base, *, workspace_id, category_name):
    """Build one held scoped clear, retaining Library entries and other owners."""
    from server_modules.eve_state_store_layers import extract_layer_state

    scope = dict(layer='card', workspace_id=workspace_id, category_name=category_name)
    incoming = extract_layer_state(deepcopy(base), **scope)
    incoming['bookmarks'].update(links=[], folders={}, pins=[])
    incoming['library']['connections'] = []
    result = merge_scoped_state(base, incoming, **scope, _reset_card_pins=True)
    order = result['bookmarks']['config'].get('categoryOrderByWorkspace', {})
    require(isinstance(order, dict), 'Category order is not canonical')
    if workspace_id in order:
        rows = order[workspace_id]
        require(isinstance(rows, list) and all(isinstance(row, str) for row in rows),
                'Scoped category order is not canonical')
        order[workspace_id] = [row for row in rows if row != category_name]
    return result
