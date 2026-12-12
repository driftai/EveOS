"""Browser fixture routing and direct-input evidence from the owning manifest."""
import hashlib
import json
import re

INVENTORY = 'tools/fixtures/storage/store-scripts.json'
COMMON = (
    INVENTORY, 'tools/fixtures/catalog.json', 'tools/fixtures/run.py', 'tools/fixtures/fixture_catalog_reader.py',
    'tools/fixtures/storage/eveos_storage_fixture_inputs.py', 'tools/fixtures/storage/drive.py',
    'tools/fixtures/storage/browser.cjs', 'tools/fixtures/storage/server.py',
    'tools/fixtures/storage/statement_coverage.cjs',
    'tools/fixtures/storage/browser-contracts.json', 'tools/smoke/modular_storage_facade_smoke.py',
    'server_modules/eve_state_store.py',
)
LANES = ('synthetic', 'store', 'store-apply', 'backup', 'restore', 'settings',
         'selection', 'selection-store', 'core-persist', 'selection-native')
PATH = re.compile(r'(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+[.]js')
ROUTE_GROUPS = {'modules', 'idb', 'core', 'library', 'audio', 'settings'}
FIELDS = {'storePaths', 'browserRoutes', 'probes', 'storeSeed'}
IDB_ROUTES = {
    '/idb-promotion.js': 'js/modules/core/indexeddb-selection-promotion.js',
    '/idb.js': 'js/modules/core/indexeddb-store.js',
}
PROBE_NAMES = dict(zip(LANES, (
    'probe.js', 'store-probe.js', 'store-probe.js', 'backup-probe.js', 'restore-probe.js',
    'settings-probe.js', 'selection-browser-probe.js', 'selection-store-probe.js', 'core-persist-probe.js', 'selection-native-probe.js',
)))
NATIVE_AUDIO_ROUTES = tuple(f"/audio-{name}.js" for name in ('schema','tree','groups','lab-config','lab-drift','lab-state','index','hotkeys','mutations','persistence','owner','pins-base','pins-store','detached','detached-store'))
REQUIRED_ROUTES = {
    'modules': {'/module/api.store.js','/module/shared.js'},
    'core': {'/core/storage.runtime.io.js'},
    'settings': {'/module/core.js'},
    'audio': {'/audio-recovery.js', '/audio-mirror.js'},
}


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate storage fixture inventory key: ' + key)
        result[key] = value
    return result


def script_path(path, prefix):
    return (isinstance(path, str) and path.startswith(prefix) and PATH.fullmatch(path)
            and not (set(path.split('/')) & {'.', '..'}))


def read_inventory(source, read=None):
    raw = (source / INVENTORY).read_bytes() if read is None else read(INVENTORY)
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict):
        raise ValueError('Storage fixture inventory must be an object')
    if data.keys() != FIELDS:
        raise ValueError('Storage fixture inventory fields do not match the owning schema')
    routes, probes, store = (data.get(key) for key in ('browserRoutes', 'probes', 'storePaths'))
    if (not isinstance(routes, dict) or set(routes) != ROUTE_GROUPS
            or not all(isinstance(value, dict) and value for value in routes.values())
            or not isinstance(probes, dict) or set(probes) != set(LANES)
            or not isinstance(store, list) or not store):
        raise ValueError('Storage fixture ownership groups do not match the browser lanes')
    if (any(not required <= routes[group].keys() for group, required in REQUIRED_ROUTES.items())
            or routes['audio'].keys() != REQUIRED_ROUTES['audio'] | set(NATIVE_AUDIO_ROUTES)):
        raise ValueError('Storage fixture required routes do not match their owners')
    pairs = [(key, path) for group in routes.values() for key, path in group.items()]
    paths = [path for _, path in pairs] + store
    keys = [key for key, _ in pairs]
    if (not all(script_path(path, 'js/') for path in paths) or len(set(paths)) != len(paths)
            or len(set(keys)) != len(keys)
            or not all(key.startswith('/') and script_path(key[1:], '') for key in keys)):
        raise ValueError('Storage fixture script ownership is malformed')
    if any(key in {'/probe.js', '/store-seed.js'} or key.startswith(('/store/', '/api/eve-state/modular/'))
           or (key.startswith('/audio-') and key not in routes['audio']) for key in keys):
        raise ValueError('Storage fixture route conflicts with a reserved route')
    if list(routes['idb'].items()) != list(IDB_ROUTES.items()):
        raise ValueError('Storage fixture IndexedDB entry and promotion routes must have exact owners and order')
    if store[-1]!='js/modules/features/data-state/data-state.core.js':
        raise ValueError('Storage fixture Store owner must follow its declared helpers')
    directory = 'tools/fixtures/storage/'
    if data['storeSeed'] != directory+'store-seed.js' or any(probes[lane] != directory+name for lane,name in PROBE_NAMES.items()):
        raise ValueError('Storage fixture probe ownership is malformed')
    return data


def browser_scripts(data, lane):
    routes = data['browserRoutes']
    files = dict(routes['idb'])
    if lane != 'core-persist':
        files.update(routes['modules'])
    if lane in ('core-persist', 'selection-store', 'selection-native'):
        files.update((route, path) for route, path in routes['core'].items()
                     if lane == 'core-persist' or route != '/core/restore-coordinator.js')
        files.update((key,path) for key,path in routes['library'].items()
                     if lane == 'selection-native' or not (key.startswith('/library/ratings/') or key == '/library/lc-entry-lookup.js'))
    if lane in ('store', 'store-apply', 'selection-store', 'selection-native'):
        files['/store-seed.js'] = data['storeSeed']
        files['/audio-recovery.js'] = routes['audio']['/audio-recovery.js']
        if lane in ('selection-store', 'selection-native'):
            files['/audio-mirror.js'] = routes['audio']['/audio-mirror.js']
        if lane == 'selection-native':
            for key in NATIVE_AUDIO_ROUTES:
                files[key] = routes['audio'][key]
        files.update((f'/store/{index}.js', path) for index, path in enumerate(data['storePaths']))
    if lane == 'settings':
        files.update(routes['settings'])
    files['/probe.js'] = data['probes'][lane]
    return files


def browser_script_phases(data, lane):
    """External script order, separated by the server's inline initialization boundaries."""
    if lane not in LANES:
        raise ValueError('Unsupported browser fixture lane')
    routes = data['browserRoutes']
    bindings = browser_scripts(data, lane)
    idb = list(routes['idb'])
    core = idb + [key for key in routes['core'] if key in bindings] + [key for key in routes['library'] if key in bindings]
    if lane == 'core-persist':
        phases = (core, [], [], ['/probe.js'])
    else:
        prefix = core if lane in ('selection-store', 'selection-native') else []
        if lane in ('store', 'store-apply', 'selection-store', 'selection-native'):
            prefix += [key for key in bindings if key == '/store-seed.js' or key.startswith(('/audio-', '/store/'))]
        if lane not in ('selection-store', 'selection-native'):
            prefix += idb
        prefix += [key for key in routes['modules'] if key != '/module/api.store.js']
        settings = ['/module/core.js'] + [key for key in routes['settings'] if key != '/module/core.js'] if lane == 'settings' else []
        phases = (prefix, ['/module/api.store.js'], settings, ['/probe.js'])
    order = [key for phase in phases for key in phase]
    if len(order) != len(bindings) or set(order) != set(bindings):
        raise ValueError('Browser fixture script phases differ from owned routes')
    return phases


def check_browser_initialization(data, lane, initialization):
    expected = [key for phase in browser_script_phases(data, lane) for key in phase]
    dependencies = {'idb', 'probe'}
    if lane != 'core-persist':
        dependencies.add('modules')
    if lane in ('core-persist', 'selection-store', 'selection-native'):
        dependencies.add('core')
    if lane in ('store', 'store-apply', 'selection-store', 'selection-native'):
        dependencies.add('store')
    if not isinstance(initialization, dict):
        raise RuntimeError('Missing browser initialization report: ' + lane)
    observed = initialization.get('dependencies')
    if (initialization.get('scriptOrder') != expected or not isinstance(observed, dict)
            or set(observed) != dependencies or any(value is not True for value in observed.values())):
        raise RuntimeError('Browser initialization report differs from the mounted scripts: ' + lane)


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
