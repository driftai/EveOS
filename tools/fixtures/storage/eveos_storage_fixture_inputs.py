"""Browser fixture routing and direct-input evidence from the owning manifest."""
import hashlib
import json
import re

INVENTORY = 'tools/fixtures/storage/store-scripts.json'
COMMON = (
    INVENTORY, 'tools/fixtures/catalog.json', 'tools/fixtures/run.py',
    'tools/fixtures/storage/eveos_storage_fixture_inputs.py', 'tools/fixtures/storage/drive.py',
    'tools/fixtures/storage/browser.cjs', 'tools/fixtures/storage/server.py',
    'tools/fixtures/storage/browser-contracts.json', 'tools/smoke/modular_storage_facade_smoke.py',
    'server_modules/eve_state_store.py',
)
LANES = ('synthetic', 'store', 'store-apply', 'backup', 'restore', 'settings',
         'selection', 'selection-store', 'core-persist')
PATH = re.compile(r'(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+[.]js')


def read_inventory(source, read=None):
    raw = (source / INVENTORY).read_bytes() if read is None else read(INVENTORY)
    data = json.loads(raw)
    routes = data['browserRoutes']
    if set(routes) != {'modules', 'idb', 'core', 'library', 'audio', 'settings'} or set(data['probes']) != set(LANES):
        raise ValueError('Storage fixture ownership groups do not match the browser lanes')
    pairs = [pair for group in routes.values() for pair in group.items()]
    paths = [path for _, path in pairs] + data['storePaths']
    if (len(set(paths)) != len(paths) or len({key for key, _ in pairs}) != len(pairs)
            or not all(isinstance(key, str) and key.startswith('/') and PATH.fullmatch(key[1:]) for key, _ in pairs)
            or not all(isinstance(path, str) and path.startswith('js/') and PATH.fullmatch(path)
                       and not (set(path.split('/')) & {'.', '..'}) for path in paths)):
        raise ValueError('Storage fixture script ownership is malformed')
    fixture = [*data['probes'].values(), data['storeSeed']]
    if not all(isinstance(path, str) and path.startswith('tools/fixtures/storage/')
               and PATH.fullmatch(path) and not (set(path.split('/')) & {'.', '..'}) for path in fixture):
        raise ValueError('Storage fixture probe ownership is malformed')
    return data


def browser_scripts(data, lane):
    routes = data['browserRoutes']
    files = dict(routes['idb'])
    if lane != 'core-persist':
        files.update(routes['modules'])
    if lane in ('core-persist', 'selection-store'):
        files.update(routes['core'])
        files.update(routes['library'])
    if lane in ('store', 'store-apply', 'selection-store'):
        files['/store-seed.js'] = data['storeSeed']
        files['/audio-recovery.js'] = routes['audio']['/audio-recovery.js']
        if lane == 'selection-store':
            files['/audio-mirror.js'] = routes['audio']['/audio-mirror.js']
        files.update((f'/store/{index}.js', path) for index, path in enumerate(data['storePaths']))
    if lane == 'settings':
        files.update(routes['settings'])
    files['/probe.js'] = data['probes'][lane]
    return files


def input_paths(data, lane):
    return sorted(set(COMMON) | set(browser_scripts(data, lane).values()))


def bind_browser_inputs(source, commit, lane, git):
    def read(path):
        return git(source, 'show', f'{commit}:{path}')

    raw = read(INVENTORY)
    data = read_inventory(source, read)
    paths = input_paths(data, lane)
    entries = []
    for item in git(source, 'ls-tree', '-r', '-z', commit, '--', *paths).split(b'\0'):
        if not item:
            continue
        metadata, name = item.split(b'\t', 1)
        mode, kind, oid = metadata.decode('ascii').split()
        if kind != 'blob' or mode not in ('100644', '100755'):
            raise ValueError('Browser fixture direct input is not a regular Git blob')
        entries.append(dict(path=name.decode('utf-8'), mode=mode, oid=oid))
    entries.sort(key=lambda entry:entry['path'])
    if [entry['path'] for entry in entries] != paths:
        raise ValueError('Browser fixture direct input is absent from the source snapshot')
    value = dict(lane=lane, closure='DIRECT_INPUTS_ONLY',
                 inventorySha256=hashlib.sha256(raw).hexdigest(), entries=entries)
    canonical = json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return dict(value, sha256=hashlib.sha256(canonical).hexdigest())
