"""Proportional affected-test selection for EveOS qualification."""
import hashlib, json, os, re, stat, subprocess, sys
from shutil import which
from eveos_qualification_manifest import (DASHBOARD_HYDRATION_SOURCE, DASHBOARD_HYDRATION_TESTS, ROOT, dashboard_hydration_registrations,
                                         DEVELOPMENT_ASSERTION_LEAVES, load_package, without_nested_gates)
from eveos_timed_qualification_execution import DEX_DISCOVERY_ARGS
sys.path.insert(0,str(ROOT / "tools/fixtures"))
try:
    from fixture_catalog_reader import read_fixture_catalog
finally:
    sys.path.pop(0)
sys.path.insert(0,str(ROOT / "tools/fixtures/storage"))
WORLD_BOOK_CLIENT = 'tools/smoke/world_book_client_smoke.js'
WORLD_BOOK_CLIENT_INPUTS = (WORLD_BOOK_CLIENT, 'js/modules/core/eveos-local-control.js',
                            'js/modules/features/world-book/world-book.client.js',
                            'js/modules/features/world-book/world-book.notes.client.js')
LIGHTPANDA_RENDERER = 'server_modules/lightpanda_render_extract.js'
INDEX_PARITY_SMOKE = 'tools/smoke/nexus_index_chunked_bundle_browser_smoke.js'
INDEX_PARITY_INPUTS = {INDEX_PARITY_SMOKE, *('js/modules/features/search-advanced/sa-index.records.' + x + '.js'
                       for x in ('local', 'worker', 'chunking', 'worker-context'))}
PROFILE_RUNNER = 'tools/smoke/eveos_profile_runner.mjs'
WATCHFUSION_SYNC = 'tools/qualification/scoped_watchfusion_sync.mjs'
WATCHFUSION_SYNC_LAB = 'tools/WatchFusion/tests/smoke/node/sync-lab/'
WATCHFUSION_SYNC_PATHS = frozenset('tools/watchfusion/' + path for path in (
    'public/playback-sync.js', 'public/client/precision-policy.js', 'public/client/presentation-sync.js',
    'public/client/room-playout.js', 'public/client/viewer-sync-arbiter.js', 'src/server/playout-coordinator.js',
    'src/server/presentation-routes.js', 'src/server/presentation-report-schema.js',
))
DOMAIN_RULES = (
    ('watchfusion', 'smoke:watchfusion', 'integration', ('services', 'ports', 'playwright'),
     ('tools/watchfusion/', 'js/modules/features/watchfusion/', 'css/modules/watchfusion',
      'server_modules/watchfusion_', 'tools/smoke/watchfusion_', 'tests/watchfusion_', 'extension/modules/watchfusion/',
      WATCHFUSION_SYNC.lower())),
    ('world-book', 'smoke:world-book', 'browser-owned', ('playwright', 'services', 'ports'),
     ('tools/world-book/', 'js/modules/features/world-book/', 'js/modules/features/notes/',
      'server_modules/world_book_', 'server_modules/notes_workspace', 'tools/smoke/world_book_',
      'tools/smoke/world_portal_', 'tools/smoke/notes_', 'tests/world_book_')),
    ('bookmark-intel', 'smoke:bookmark-intel', 'browser-owned', ('playwright', 'services', 'ports'),
     ('tools/bookmark-intel/', 'js/modules/features/bookmark-intel/', 'tools/smoke/bookmark_intel_',
      'server_modules/bookmark_intel_')),
    ('datapack', 'smoke:datapack-nebula-integrity', 'browser-owned', ('playwright', 'ports'),
     ('js/modules/features/datapack', 'js/modules/features/nebula', 'tools/smoke/datapack_',
      'tools/smoke/large_datapack_', 'tools/smoke/nebula_')),
    ('chat-handoff', 'smoke:chat-handoff', 'pure', (), ('tools/smoke/eveos_chat_handoff',)),
)
def _git(root, *argv, data=None):
    return subprocess.run(['git', *argv], cwd=root, input=data, capture_output=True, check=True).stdout
def comparison_base(base, root=ROOT):
    try:
        commit = _git(root, 'rev-parse', '--verify', '--end-of-options', base+'^{commit}').strip().decode('ascii')
        return _git(root, 'merge-base', commit, 'HEAD').strip().decode('ascii')
    except subprocess.CalledProcessError as error:
        raise ValueError(f'Cannot determine affected paths for Git base {base!r}') from error
def changed_files(base, root=ROOT, *, fork=None):
    try:
        fork = comparison_base(base, root) if fork is None else fork
        diff = ('diff', '--name-only', '--no-renames', '-z')
        names = set()
        for argv in ((*diff, fork, 'HEAD', '--'), (*diff, '--'),
                     (*diff, '--cached', '--'), ('ls-files', '--others', '--exclude-standard', '-z')):
            names.update(os.fsdecode(name) for name in _git(root, *argv).split(b'\0') if name)
    except subprocess.CalledProcessError as error:
        raise ValueError(f'Cannot determine affected paths for Git base {base!r}') from error
    return sorted(names)
ASSET_LITERAL = rb'["\'][a-zA-Z0-9_./-]+\.(?:js|css)\?v='
HTML_VERSION = re.compile(rb'(?m)^([ \t]*<(?:script src=|link rel="stylesheet" href=)' +
                          ASSET_LITERAL + rb')[0-9a-f]{12}(?=["\'])')
SCRIPT_VERSION = re.compile(rb'(?m)^([ \t]*' + ASSET_LITERAL + rb')[0-9a-f]{12}(?=["\'],?[ \t]*\r?$)')
ASSET_MANIFEST = re.compile(r'js/config/manifest/scripts\.parts/[0-9]{2}-[a-z0-9-]+(?:\.[a-z0-9-]+)*\.js')
def synchronized_asset_references(base, files, root=ROOT, *, fork=None):
    """Recognize only unchanged manifest structure across commit, index and working copy."""
    candidates = [p for p in files if p == 'EveOS.html' or ASSET_MANIFEST.fullmatch(p)]
    if not candidates: return set()
    fork = comparison_base(base, root) if fork is None else fork
    result = set()
    for name in candidates:
        path = root/name
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path.absolute():
                continue
            modes = [_git(root, 'ls-tree', '-z', ref, '--', name).split(b' ', 1)[0] for ref in (fork, 'HEAD')]
            indexed = _git(root, 'ls-files', '--stage', '-z', '--', name)
            if modes != [b'100644', b'100644'] or indexed.count(b'\0') != 1 or not indexed.startswith(b'100644 '):
                continue
            states = [_git(root, 'show', f'{ref}:{name}') for ref in (fork, 'HEAD', '')] + [path.read_bytes()]
            # Ignore only a complete CRLF checkout of the exact LF index blob, confirmed by Git.
            if states[-1] != states[-2] and states[-1] == states[-2].replace(b'\n', b'\r\n'):
                if b'\r' not in states[-2] and _git(root, 'hash-object', '--path='+name, '--stdin', data=states[-1]).strip() == indexed.split()[1]:
                    states[-1] = states[-2]
            pattern = HTML_VERSION if name == 'EveOS.html' else SCRIPT_VERSION
            bodies = {pattern.sub(lambda match: match[1]+b'0'*12, state) for state in states}
            if len(bodies) == 1 and len(set(states)) > 1:
                result.add(name)
        except (OSError, subprocess.CalledProcessError):
            continue
    return result
# Explicit DEX contract owners; unknown births retain fallback pending ownership review.
DEX_TOOLS = frozenset('advisory advisory_benchmark advisory_candidates advisory_js_inventory advisory_callable_sites advisory_test_vitality advisory_loader_routes asset_discovery advisory_health advisory_query advisory_reviews advisory_search advisory_source assessment awareness browser_execution_evidence bulk_assessment bulk_methods calibration catalog_observations cell_registry cell_review cell_review_policy checkout_discovery classification cohort_admission cohort_packet cohort_populations clause_bounds clause_evidence context_assessment current_asset_audit '
                      'dex discovery documentation_observations flow_evidence governed_subjects historical_qualification_evidence identity identity_issuance identity_readiness_preview index_admission interconnectivity invalidation pinned_scorecard_impact '
                      'js_measurement ledger ledger_branch_replay ledger_genesis manifest_observations markdown_fragments markdown_npm_evidence markdown_reference_evidence named_case_evidence producer_batches producer_methods qualification_capture qualification_evidence qualification_log_evidence registry relationships renewal review_pack review_pack_measurement review_workbench '
                      'role_obligations runtime_python_trace runtime_launcher runtime_continue runtime_statement_evidence scorecard snapshot structural_measurement taxonomy python_assertion_bindings python_assertion_names unittest_observations workbench named_unittest_evidence'.split())
DEX_TESTS = frozenset('admission_registry advisory checkout_discovery advisory_controls loader_route_controls boot_guide_controls producer_scope_controls assessment awareness bulk_assessment bulk_retained_execution calibration catalog_observations cell_review cell_review_policy clause_bounds clause_evidence cohort_admission current_asset_audit dex discovery documentation_cli documentation_renderer_scope fixture_written_assertions flow_evidence governed_subjects historical_qualification_evidence identity_issuance identity_readiness_preview '
                      'interconnectivity invalidation_boundaries pinned_scorecard_impact js_measurement ledger ledger_conflicts ledger_depth_three ledger_derived_lineage ledger_merge_lineage boot_registration named_unittest_outcomes producer_batches python_assertion_provenance python_execution qualification_evidence qualification_log_evidence qualification_event_bus review_pack review_pack_measurement review_workbench runtime_launcher runtime_continue runtime_statement_evidence scoped_review_read structural_measurement workbench written_effect_binding'.split())
DEX_PATHS = (frozenset('tools/dex/'+name+'.py' for name in DEX_TOOLS)
             | frozenset('tools/dex/test_'+name+'.py' for name in DEX_TESTS)
             | {'tools/dex/js_ast_sensor.cjs','tools/dex/js_callable_analysis.cjs','tools/dex/flow_sensor.cjs','tools/dex/runtime_js_runner.cjs','tools/dex/test_cache_renewal.cjs',
                'tools/smoke/quick_pins_live_first_context_smoke.js','tools/qualification/eveos_named_unittest.py',
                'tools/qualification/eveos_qualification_owned_reports.py'})
# Reviewed advisory-only ownership; no mixed or unknown path takes this route.
ADVISORY_ONLY = frozenset('tools/dex/'+name+'.py' for name in 'find leads cell_report test_find test_find_operations test_leads_python_functions test_cell_report'.split())
DEX_ROOT = 'tools/dex/'  # Discovery runs every DEX test, so any DEX change schedules it (unlisted files also take the fallback; the markdown renderer keeps its own gate).
def dex_path(path): return path in DEX_PATHS or (path.startswith(DEX_ROOT) and path.endswith(('.py', '.cjs')) and 'markdown_renderer' not in path)
def graph_impacts(base, receipt, digest, root=ROOT, *, fork=None):
    """Augment existing selection with exact, independently pinned DEX graph impacts."""
    if not isinstance(digest,str) or not re.fullmatch(r'[a-f0-9]{64}',digest):
        raise ValueError('A matching SHA-256 is required for a DEX impact receipt')
    with receipt.open('rb') as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw)>4 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('DEX impact receipt does not match its supplied digest')
    data = json.loads(raw)
    if not isinstance(data,dict):
        raise ValueError('Invalid DEX impact receipt')
    data = data.get('cells',data)
    if not isinstance(data,dict) or data.get('schema')!='eveos.dex.invalidation-plan.v1':
        raise ValueError('Unsupported DEX impact receipt')
    if _git(root,'status','--porcelain=v1','-z','--untracked-files=all'):
        raise ValueError('DEX impact receipt must match a clean candidate checkout')
    fork = comparison_base(base,root) if fork is None else fork
    refs = (fork+'^{tree}','HEAD^{tree}')
    trees = [_git(root,'rev-parse',ref).strip().decode('ascii') for ref in refs]
    if [data.get('oldTree'),data.get('newTree')] != trees:
        raise ValueError('DEX impact receipt refers to different trees')
    def paths(tree):
        return {os.fsdecode(path) for path in _git(root,'ls-tree','-rz','--name-only',tree).split(b'\0') if path}
    old_paths,new_paths = map(paths,trees)
    selected = {}
    if not isinstance(data.get('candidates'),list):
        raise ValueError('DEX impact receipt is missing its candidates')
    for row in data['candidates']:
        if not isinstance(row,dict) or not isinstance(row.get('path'),str):
            raise ValueError('DEX impact receipt contains an invalid candidate')
        path,state,reasons = row['path'],row.get('state'),row.get('reasons')
        present = ((state=='retired' and path in old_paths and path not in new_paths)
                   or (state=='reassessment-candidate' and path in new_paths))
        if (not present or not isinstance(reasons,list) or not reasons
                or not all(isinstance(reason,str) for reason in reasons) or path in selected):
            raise ValueError('DEX impact receipt contains a foreign or invalid cell')
        selected[path] = reasons
    return selected
def _local_only(path):
    return (_documentation(path)
            or path.startswith(('tools/qualification/eveos_affected_', 'tools/qualification/eveos_timed_qualification',
                                'tools/qualification/eveos_qualification_manifest', 'tools/qualification/eveos_engineering_safeguards',
                                'tools/qualification/eveos_publication_scope.py',
                                'tests/publication_', 'tools/audit/', 'tools/hooks/'))
            or path in ('tools/qualification/test_eveos_timed_qualification.py', 'tools/fixtures/test_catalog.py')
            or path in ('tools/smoke/qualification_guardrails_contract_smoke.js', PROFILE_RUNNER))
def _documentation(path):
    return path.endswith('.md') and (path.startswith(('docs/', 'tools/qualification/', 'tools/dex/', 'tools/fixtures/')) or '/' not in path)
def _profile_scripts(argv):
    output = subprocess.run([*argv, '--list-scripts'],
                            cwd=ROOT, capture_output=True, check=True, encoding='utf-8').stdout
    return json.loads(output)
def storage_fixture_impact(files, root=ROOT):
    """Trace the browser lanes' declared inputs without implying semantic closure."""
    from eveos_storage_fixture_inputs import INVENTORY, input_paths, read_inventory
    raw = (root/INVENTORY).read_bytes()
    data = read_inventory(root,lambda _:raw)
    inventory_sha = hashlib.sha256(raw).hexdigest()
    impacts = []
    catalog = read_fixture_catalog(root/'tools/fixtures/catalog.json')
    for row in catalog['fixtures']:
        if row['adapter'] != 'browser':
            continue
        coverage = {path.lower() for path in input_paths(data,row['lane'])}
        matched = sorted({path for path in files if path.lower() in coverage})
        if matched:
            impacts.append(dict(id=row['id'],inputs=matched,
                                inventorySha256=inventory_sha,closure='DIRECT_INPUTS_ONLY'))
    return impacts
def verified_development_leaves(files, fork, root=ROOT):
    """Only immutable, reproduced assertion deltas get the direct leaf invocation."""
    changed=set(files)
    found=[row for row in DEVELOPMENT_ASSERTION_LEAVES if row['entry'] in changed]
    if (not found or changed-set(row['entry'] for row in found)-DEX_PATHS
            or any(os.environ.get(k) for k in ('NODE_OPTIONS','NODE_PATH'))):
        return ()
    try:
        if subprocess.check_output(['node','--version'],cwd=root,timeout=5).strip()!=b'v24.13.0':
            return ()
        paths=sorted(set().union(*(set(row['inputs'])|{row['entry']} for row in found)))
        trees={}
        for ref in (fork,'HEAD'):
            trees[ref]={}
            for line in _git(root,'ls-tree','-r','-z',ref,'--',*paths).split(b'\x00'):
                if not line: continue
                head,name=line.split(b'\t',1)
                mode,kind,oid=head.decode('ascii').split()
                if (mode,kind)==('100644','blob'):
                    trees[ref][name.decode('utf-8')]=oid
        for row in found:
            if (trees[fork].get(row['entry']),trees['HEAD'].get(row['entry']))!=(row['before'],row['after']):
                return ()
            if any(trees[ref].get(p)!=oid for ref in (fork,'HEAD') for p,oid in row['inputs'].items()):
                return ()
        for p in paths:
            source=root/p
            if not stat.S_ISREG(source.lstat().st_mode) or source.is_symlink() or source.resolve(strict=True)!=source.absolute():
                return ()
            index=_git(root,'ls-files','--stage','-z','--',p)
            stamp=f"100644 {trees['HEAD'][p]} 0\t{p}\x00".encode()
            if index!=stamp or _git(root,'hash-object','--path='+p,p).strip().decode()!=trees['HEAD'][p]:
                return ()
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return ()
    return tuple(found)
def build_affected_plan(files, base, gate, npm, *, synchronized=(), verified_leaves=()):
    selected, classes, owned = [], set(), set()
    synchronized = set(synchronized)
    storage_impact = storage_fixture_impact(files)
    lowered = [path.lower() for path in files if path not in synchronized and not _documentation(path.lower())]
    pointer_test = 'tests/eveos_agents_pointer.test.mjs'
    if {'agents.md', 'claude.md', 'gemini.md', 'docs/agents/agents.md', pointer_test}.intersection(path.lower() for path in files):
        owned.add(pointer_test)
        classes.add('agents-pointer-contract')
        selected.append(gate('agents-pointer-contract', ['node', '--test', pointer_test], depends=('guardrails',), category='pure'))
    structural_assets = {path for path in lowered if path == 'eveos.html' or ASSET_MANIFEST.fullmatch(path)}
    if structural_assets:
        owned.update(structural_assets)
        classes.add('runtime-entrypoint-structure')
    policy_change = bool({'tools/qualification/eveos_affected_selection.py','tools/dex/current_asset_audit.py'}.intersection(lowered))
    direct = {path for path in files if not _documentation(path.lower())}
    dex = DEX_PATHS.intersection(lowered) | (direct if direct <= ADVISORY_ONLY else set())
    if policy_change or dex or any(dex_path(path) for path in lowered):
        owned.update(dex)
        classes.add('dex-contracts')
        selected.append(gate('dex-contracts', [sys.executable, *DEX_DISCOVERY_ARGS], resources=('playwright',),
                             depends=('guardrails',), category='browser-owned'))
    transport_test = 'tools/dex/test_markdown_renderer_transport.py'
    if {'tools/dex/markdown_renderer.ps1','tools/dex/markdown_renderer.py',transport_test}.intersection(lowered):
        classes.add('markdown-renderer-transport')
        # Full DEX discovery already executes this test when pwsh is available.
        if not dex or not which('pwsh'):
            selected.append(dict(gate('markdown-renderer-transport',[sys.executable,'-B',transport_test,'-q'],
                                      depends=('guardrails',),category='pure'),supplementalPure=True))
    for leaf in verified_leaves:
        if leaf not in DEVELOPMENT_ASSERTION_LEAVES or leaf['entry'] not in lowered:
            raise ValueError('Unbound development leaf proof')
        owned.add(leaf['entry'])
        classes.add('verified-static-assertion-leaf')
        selected.append(gate(leaf['label'],['node',leaf['entry']],(),('guardrails',),'pure'))
    if synchronized:
        classes.add('asset-version-only')
    def add(label, script, resources=(), category='integration'):
        selected.append({**gate(label, npm('run', '--silent', script), resources, ('guardrails',), category),
                         'script': script})
        classes.add(label)
    if LIGHTPANDA_RENDERER in direct:  # Shared guardrails exercise the CLI and the real browser callback.
        owned.add(LIGHTPANDA_RENDERER)
        add('server-security', 'smoke:server-security', (), 'pure')
    prefs, control = 'server_modules/eveos_console_prefs.py', 'server_modules/eveos_console_control.py'
    console = {prefs, control, 'tools/smoke/eveos_console_panel_smoke.py',
               'tools/smoke/eveos_stop_and_console_smoke.py'}.intersection(lowered)
    if console:
        owned.update(console)
        services = ('services', 'ports', 'playwright')
        add('control-plane', 'smoke:control-plane', services)
        if control in console:
            add('capability-surfaces', 'smoke:capability-surfaces:release', services)
        if prefs in console:
            add('search-monitor-runtime-harness', 'smoke:search-monitor-runtime-harness')
            for label in ('local-moe', 'nexus-browser'):
                add(label, 'smoke:' + label, services)
    dashboard_entries = {row[2] for row in DASHBOARD_HYDRATION_TESTS}
    dashboard_requested = dashboard_entries if DASHBOARD_HYDRATION_SOURCE in lowered else dashboard_entries.intersection(lowered)
    if dashboard_requested:
        links = [link for link in dashboard_hydration_registrations(load_package()['scripts'])
                 if link['path'] in dashboard_requested and (ROOT/link['path']).is_file()]
        classes.add('dashboard-hydration-exact-tests' if len(links)==len(dashboard_requested)
                    else 'dashboard-hydration-registration-incomplete')
        selected.extend(dict(gate(link['label'], ['node',link['path'],'--owned-file'],
            resources=('playwright',),depends=('guardrails',),category='browser-owned'),ownedBrowser=True) for link in links)
    if INDEX_PARITY_INPUTS.intersection(lowered):
        # Additional exact evidence; preserve the existing fallback for these paths.
        classes.add('nexus-index-worker-parity')
        selected.append(dict(gate('nexus-index-worker-parity', ['node',INDEX_PARITY_SMOKE],
            resources=('services','ports','playwright'),depends=('guardrails',),category='browser-owned'),ownedBrowser=True))
    snapshot_smoke = 'tools/smoke/modular_storage_snapshot_smoke.py'
    if snapshot_smoke in lowered:
        owned.add(snapshot_smoke)
        add('modular-storage-snapshot', 'smoke:modular-storage-snapshot', ('ports',))
    client_inputs = {path.lower() for path in WORLD_BOOK_CLIENT_INPUTS if '/core/' not in path}
    for label, script, category, resources, prefixes in DOMAIN_RULES:
        matches = {path for path in lowered if path.startswith(prefixes)}
        if label == 'watchfusion' and prefs in console:
            matches.add(prefs)  # The integration smoke verifies its entry in the console registry.
        if not matches: continue
        owned.update(matches)
        if label == 'world-book' and matches <= client_inputs:
            classes.add('world-book-client')
            selected.append(gate('world-book-client', ['node', WORLD_BOOK_CLIENT], depends=('guardrails',), category='pure'))
        elif label == 'watchfusion' and all(path in WATCHFUSION_SYNC_PATHS or path == WATCHFUSION_SYNC.lower()
                                           or path.startswith(WATCHFUSION_SYNC_LAB.lower())
                                           for path in matches):
            classes.add('watchfusion-sync')
            selected.append(gate('watchfusion-sync', ['node', WATCHFUSION_SYNC], depends=('guardrails',), category='pure'))
        else:
            add(label, script, resources, category)
    nebula = 'js/modules/features/search-advanced/sa-nebula-json-link.'
    if any(nebula+suffix in lowered for suffix in ('shared.js','runtime.js')):
        classes.add('nebula-json-link-contract')
        selected.append(dict(gate('nebula-json-link-contract',['node','tools/smoke/nebula_json_link_smoke.js'],
                                  depends=('guardrails',),category='pure'),supplementalPure=True))
    audioflix = [path for path in lowered if 'audioflix' in path or 'piano-auto-player/' in path
                 or path.startswith('tools/smoke/spotify_')]
    owned.update(audioflix)
    piano = [path for path in audioflix if any(token in path for token in (
        'audioflix.piano', 'audioflix_piano', 'piano-auto-player/'))]
    provider_capture = [path for path in audioflix if any(token in path for token in (
        'audioflix.provider.capture', 'audioflix_provider_capture'))]
    spotify_edge = [path for path in audioflix if any(token in path for token in (
        'spotify.edge', 'spotify_edge', 'spotify-embed-edge', 'spotify_mode_handoff'))]
    spotify_other = [path for path in audioflix if 'spotify' in path and path not in spotify_edge]
    shared_playback = [path for path in audioflix if any(token in path for token in (
        'audioflix.audio.', 'audioflix.audio.js', 'audioflix.queue.', 'audioflix.transport',
        'audioflix.internal-player', 'audioflix.ui.actions'))]
    classified = set(piano + provider_capture + spotify_edge + spotify_other + shared_playback)
    unknown_audio = [path for path in audioflix if path not in classified]
    if piano:
        add('audioflix-piano', 'smoke:audioflix-piano', ('audioflix-runtime', 'ports'))
    if provider_capture:
        add('audioflix-provider-capture', 'smoke:audioflix-provider-capture', ('audioflix-runtime', 'playwright'), 'browser-owned')
    if spotify_edge or spotify_other:
        add('audioflix-playback-policy', 'smoke:audioflix-playback-policy', ('audioflix-runtime', 'playwright'), 'browser-owned')
    if spotify_other or 'tools/smoke/helpers/quiet_child_suite.js' in lowered:
        add('audioflix-spotify-managed', 'smoke:audioflix-spotify-managed', ('audioflix-runtime', 'playwright'), 'browser-owned')
    if shared_playback or unknown_audio:
        add('audioflix-playback', 'smoke:audioflix-playback', ('audioflix-runtime', 'playwright'), 'browser-owned')
    if audioflix:
        add('audioflix-mode-requirements', 'smoke:audioflix-mode-requirements', ('audioflix-runtime',), 'pure')
    if spotify_edge or spotify_other or shared_playback or unknown_audio:
        add('spotify-mode-handoff', 'smoke:spotify-mode-handoff-regression', ('audioflix-runtime',), 'pure')
    nexus = {path for path in lowered if path.startswith('tools/nexus-browser/') or '/nexus/' in path
             or 'machine_spaces' in path}
    owned.update(nexus)
    unclassified = {path for path in lowered if path not in owned and not _local_only(path)}
    for fixture in storage_impact:
        unclassified.difference_update(path.lower() for path in fixture['inputs'])
        classes.add('native-store-fixture-input')
    shared_runtime = any(path.startswith(('server/', 'server_modules/', 'js/modules/core/', 'js/config/'))
                         or 'state-sync' in path for path in unclassified) or bool(storage_impact or structural_assets)
    profile = 'deep' if shared_runtime else 'fast' if unclassified or policy_change else 'ai-control' if nexus else None
    if profile:
        classes.add('shared-runtime' if shared_runtime else profile + '-fallback')
        if nexus and profile != 'ai-control':
            classes.add('ai-control')
        argv = ['node', PROFILE_RUNNER, '--profile', profile, '--scoped']
        if nexus and profile != 'ai-control':
            argv.extend(['--also-profile', 'ai-control'])
        base_gate = gate(profile, argv, ('services', 'ports', 'playwright', 'build-output'))
        selected = without_nested_gates(selected, _profile_scripts(argv))
        for item in selected:
            item['dependsOn'] = [profile]
    else:
        base_gate = gate('guardrails', npm('run', '--silent', 'test:guardrails:shared'),
                         ('build-output',), category='build-dependent')
        selected = without_nested_gates(selected)
    return [base_gate, *selected], {'base': base, 'changedFiles': files, 'affectedClasses': sorted(classes),
                                    'selectionPolicy': 'explicit owners and exact generated token witnesses with conservative fallback',
                                    'synchronizedAssetReferences': sorted(synchronized),
                                    'structuralRuntimeEntrypoints': sorted(path for path in files if path.lower() in structural_assets),
                                    'dexContractInputs': sorted(dex),
                                    'additionalFixtureEvidenceRequired': storage_impact,
                                    'verifiedDevelopmentLeaves': [
                                        {k:row[k] for k in ('entry','before','after','observedReads')} for row in verified_leaves],
                                    'freshGateRequired': base_gate['label'],
                                    'unclassifiedFiles': [path for path in files if path.lower() in unclassified]}
def validate_affected_selection(gate, npm):
    nebula = 'js/modules/features/search-advanced/sa-nebula-json-link.'
    transport = 'tools/dex/test_markdown_renderer_transport.py'
    cases = [
        ([LIGHTPANDA_RENDERER], ['guardrails', 'server-security']),
        (['server_modules/lightpanda_render_extract.js.bak'], ['deep']),
        ([LIGHTPANDA_RENDERER, 'server_modules/lightpanda_upgrade.py'], ['deep', 'server-security']),
        *(([path], ['guardrails', 'control-plane']) for path in
          ('tools/smoke/eveos_console_panel_smoke.py', 'tools/smoke/eveos_stop_and_console_smoke.py')),
        (['server_modules/eveos_console_prefs.py', 'tools/WatchFusion/public/playback-sync.js'],
         ['guardrails', 'control-plane', 'search-monitor-runtime-harness', 'local-moe', 'nexus-browser', 'watchfusion']),
        *(([nebula+suffix], ['fast','nebula-json-link-contract']) for suffix in ('runtime.js','shared.js')),
        ([nebula+'js'], ['fast']),
        ([nebula+'runtime.js','tools/smoke/nebula_json_link_smoke.js'], ['fast','datapack']),
        ([nebula+'shared.js','server/modules.py'], ['deep']),  # deep now covers the leaf
        ([nebula+'shared.js','server/modules.py','tools/smoke/nebula_json_link_smoke.js'], ['deep']),
        *(([path], ['fast','markdown-renderer-transport']) for path in
          ('tools/dex/markdown_renderer.ps1','tools/dex/markdown_renderer.py',transport)),
        ([transport,'tools/dex/ledger.py'], ['fast','dex-contracts']+([] if which('pwsh') else ['markdown-renderer-transport'])),
        (['tools/Piano-Auto-Player/web/piano_pcm_capture.js',
          'js/modules/features/audioflix/audioflix.piano.pcm.js'],
         ['guardrails', 'audioflix-piano', 'audioflix-mode-requirements']),
        (['js/modules/features/audioflix/audioflix.spotify.edge.js',
          'server_modules/audioflix_spotify_edge_session.py'],
         ['guardrails', 'audioflix-playback-policy', 'audioflix-mode-requirements', 'spotify-mode-handoff']),
        (['js/modules/features/audioflix/audioflix.queue.completion.js', 'server_modules/audioflix_spotify_edge_session.py'],
         ['guardrails', 'audioflix-playback', 'audioflix-mode-requirements', 'spotify-mode-handoff']),
        (['tools/smoke/helpers/quiet_child_suite.js'], ['fast', 'audioflix-spotify-managed']),
        (['server_modules/watchfusion_control.py'], ['guardrails', 'watchfusion']),
        (['tools/WatchFusion/public/playback-sync.js'], ['guardrails', 'watchfusion-sync']),
        (['tools/WatchFusion/public/playback-sync.js', 'tools/WatchFusion/src/server/room-routes.js'],
         ['guardrails', 'watchfusion']),
        (['tools/World-Book/app/server.py'], ['guardrails', 'world-book']),
        (['js/modules/features/world-book/world-book.client.js'], ['guardrails', 'world-book-client']),
        (['tools/Bookmark-Intel/server.py', 'tools/smoke/datapack_link_resolver_smoke.js'],
         ['guardrails', 'bookmark-intel', 'datapack']),
        (['tools/smoke/modular_storage_snapshot_smoke.py'], ['guardrails', 'modular-storage-snapshot']),
        (['tools/smoke/modular_storage_snapshot_smoke.py', 'unknown.js'], ['fast', 'modular-storage-snapshot']),
        (['tools/smoke/modular_storage_snapshot_smoke.py', 'server/modules.py'], ['deep']),
        *(([path], ['fast', 'nexus-index-worker-parity']) for path in sorted(INDEX_PARITY_INPUTS)),
        ([INDEX_PARITY_SMOKE, 'server/modules.py'], ['deep']),  # deep now covers the leaf
        ([DASHBOARD_HYDRATION_SOURCE], ['fast', 'dashboard-hydration-memory', 'dashboard-hydration-workspace-switch']),
        ([DASHBOARD_HYDRATION_TESTS[0][2]], ['fast', 'dashboard-hydration-memory']),
        *(([path], ['guardrails']) for path in ('docs/AUDIOFLIX-SPOTIFY-QUEUE-STABILITY.md', 'tools/fixtures/test_catalog.py')),
        *(([path], ['guardrails', 'agents-pointer-contract']) for path in
          ('AGENTS.md', 'CLAUDE.md', 'GEMINI.md', 'docs/agents/AGENTS.md', 'tests/eveos_agents_pointer.test.mjs')),
        (['AGENTS.md', 'docs/agents/AGENTS.md', 'unknown.js'], ['fast', 'agents-pointer-contract']),
        (['unknown.js', 'tools/WatchFusion/public/playback-sync.js'], ['fast']),
        (['server/modules.py', 'tools/World-Book/app/server.py', 'tools/Nexus-Browser/server.js'], ['deep']),
    ]
    for files, labels in cases:
        plan, _ = build_affected_plan(files, 'test', gate, npm)
        assert [item['label'] for item in plan] == labels
        for leaf in (g for g in plan if g['label'] == 'agents-pointer-contract'):
            assert (leaf['argv'], leaf['dependsOn'], leaf['category'], leaf['resources']) == (['node', '--test', 'tests/eveos_agents_pointer.test.mjs'], [labels[0]], 'pure', [])
        if plan[0]['label'] == 'guardrails':
            assert plan[0]['argv'][-1] == 'test:guardrails:shared'
        else:
            roots = _profile_scripts(plan[0]['argv'])
            assert roots.count('test:guardrails') == 1
            assert 'smoke:capability-surfaces' not in roots
