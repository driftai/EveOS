"""Conservative tab/card merge gate; not a production route or authorization layer."""
from collections import Counter
from copy import deepcopy
import json

from server_modules.eve_state_store_transaction import require

COLLECTIONS = (('bookmarks','links'), ('bookmarks','folders'), ('bookmarks','pins'),
               ('library','categories'), ('library','connections'))


def _validate(state, *, full):
    require(isinstance(state, dict) and set(state) <= {'metadata','bookmarks','library','knowledge','audioflix'}, 'Unknown state section')
    require(isinstance(state.get('metadata'), dict), 'Metadata required')
    for section, fields in {'bookmarks': {'links':list,'folders':dict,'pins':list,'config':dict},
                            'library': {'categories':dict,'connections':list},
                            'knowledge': {'scopedStorage':dict}}.items():
        obj=state.get(section)
        require(isinstance(obj,dict) and set(obj)==set(fields) and all(isinstance(obj[k],t) for k,t in fields.items()), 'Incomplete or unknown section: '+section)
    if full or 'audioflix' in state:
        require(isinstance(state.get('audioflix'),dict), 'Explicit AudioFlix required')
    for section,key in (('bookmarks','links'),('library','connections')):
        rows=state[section][key]
        require(all(isinstance(r,dict) and isinstance(r.get('id'),str) and r['id'] for r in rows), 'Missing record ID')
        require(len({r['id'] for r in rows})==len(rows), 'Duplicate record ID')


def _wire(value):
    # Python treats nested True/1 and False/0 as equal; JSON-backed ownership does not.
    return json.dumps(value,sort_keys=True,ensure_ascii=True,allow_nan=False,separators=(',',':'))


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


def merge_scoped_state(base, incoming, *, layer, workspace_id, category_name='', extract=None, merge=None):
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
    outside={ (s,k):_outside(base[s][k],old[s][k]) for s,k in COLLECTIONS }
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
    after=project(result)
    for s,k in COLLECTIONS:
        require(_equal(after[s][k],incoming[s][k]), 'Scoped merge lost or changed input: '+k)
        after_outside = _outside(result[s][k],after[s][k])
        require(_equal(after_outside,outside[s,k]), 'Scoped merge changed unrelated data: '+k)
        if isinstance(base[s][k], list):
            require(_outside_order(base[s][k],old[s][k])==_outside_order(result[s][k],after[s][k]), 'Scoped merge reordered unrelated data: '+k)
    return result
