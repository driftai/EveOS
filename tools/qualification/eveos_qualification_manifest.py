"""Qualification Engine v3 manifest loading, parity, and fingerprint helpers."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess


ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATH = Path(__file__).with_name('eveos_qualification_manifest.v3.json')
NPM_RUN = re.compile(r'^npm(?:\.cmd)?\s+run\s+(?:--silent\s+)?([^\s]+)\s*$')
CATEGORIES = {'pure', 'build-dependent', 'service-owned', 'browser-owned', 'integration', 'exclusive'}


class ManifestError(ValueError):
    """Raised when release coverage and its manifest no longer agree."""


def _sha(value):
    if not isinstance(value, (bytes, bytearray)):
        value = str(value).encode('utf-8')
    return hashlib.sha256(value).hexdigest()


def _parts(command):
    return [part.strip() for part in re.split(r'\s*&&\s*', str(command)) if part.strip()]


def _npm_name(command):
    match = NPM_RUN.match(command.strip())
    return match.group(1) if match else None


def load_package(path=None):
    package_path = Path(path) if path else ROOT / 'package.json'
    return json.loads(package_path.read_text(encoding='utf-8'))


def parse_qualification_json(raw):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ManifestError('Duplicate qualification JSON field')
        return data
    return json.loads(raw, object_pairs_hook=unique)


def load_manifest(path=None):
    return parse_qualification_json(Path(path or MANIFEST_PATH).read_text(encoding='utf-8'))


def _top_level_scripts(command):
    names = []
    for part in _parts(command):
        name = _npm_name(part)
        if not name:
            raise ManifestError(f'legacy release contains a non-npm gate: {part}')
        names.append(name)
    return names


def _validate_graph(gates):
    by_id = {item['id']: item for item in gates}
    if len(by_id) != len(gates):
        raise ManifestError('qualification gate ids must be unique')
    for item in gates:
        missing = sorted(set(item.get('dependsOn', ())) - set(by_id))
        if missing:
            raise ManifestError(f"gate {item['id']} has missing dependencies: {', '.join(missing)}")
    visiting, visited = set(), set()

    def visit(gate_id):
        if gate_id in visiting:
            raise ManifestError(f'dependency cycle includes {gate_id}')
        if gate_id in visited:
            return
        visiting.add(gate_id)
        for dependency in by_id[gate_id].get('dependsOn', ()): visit(dependency)
        visiting.remove(gate_id); visited.add(gate_id)

    for gate_id in by_id: visit(gate_id)

    # Script parity cannot prove that generated asset inputs settle before audit.
    if 'audit-runtime-assets' in by_id:
        pending = list(by_id['audit-runtime-assets'].get('dependsOn', ()))
        ancestors = set()
        while pending:
            dependency = pending.pop()
            if dependency not in ancestors:
                ancestors.add(dependency)
                pending.extend(by_id[dependency].get('dependsOn', ()))
        if 'build-asset-versions' not in ancestors:
            raise ManifestError('audit-runtime-assets must depend on build-asset-versions')


def _walk_script(name, scripts, *, stack=(), trail=()):
    if name in stack:
        raise ManifestError(f"npm script cycle: {' -> '.join((*stack, name))}")
    if name not in scripts:
        raise ManifestError(f'npm script missing: {name}')
    records = [{'kind': 'script', 'id': name, 'trail': [*trail, name]}]
    for index, part in enumerate(_parts(scripts[name])):
        nested = _npm_name(part)
        if nested:
            records.extend(_walk_script(nested, scripts, stack=(*stack, name), trail=(*trail, name)))
        else:
            records.append({'kind': 'command', 'id': part, 'trail': [*trail, name, f'command:{index}']})
    return records


def transitive_inventory(root_scripts, scripts):
    records = []
    for name in root_scripts:
        records.extend(_walk_script(name, scripts))
    counts = {}
    for record in records:
        if record['kind'] != 'script': continue
        counts[record['id']] = counts.get(record['id'], 0) + 1
    duplicates = [{'script': name, 'count': count} for name, count in sorted(counts.items()) if count > 1]
    return records, duplicates


def without_nested_gates(specs, covered_by_profile=()):
    """Drop only gates already covered by an enclosing profile or another selected command."""
    scripts = load_package()['scripts']
    profile_rows, _ = transitive_inventory(covered_by_profile,scripts)
    covered = {row['id'] for row in profile_rows if row['kind']=='script'}
    exact_commands = {row['id'] for row in profile_rows if row['kind']=='command'}
    leaf_commands = set(exact_commands)
    if not covered_by_profile:
        leaf_commands.update(r['id'] for r in transitive_inventory(['test:guardrails:shared'],scripts)[0] if r['kind']=='command')
    for spec in specs:
        if 'script' in spec:
            rows, _ = transitive_inventory([spec['script']],scripts)
            covered.update(r['id'] for r in rows if r['kind']=='script' and r['id']!=spec['script'])
            leaf_commands.update(r['id'] for r in rows if r['kind']=='command')
        elif not spec.get('supplementalPure'):
            leaf_commands.add(' '.join(spec['argv']))
    return [spec for spec in specs if spec.get('script') not in covered
            and not (spec.get('ownedBrowser') and ' '.join(spec['argv']) in exact_commands)
            and not (spec.get('supplementalPure') and ' '.join(spec['argv']) in leaf_commands)
            and not (spec['label'] == 'world-book-client' and 'smoke:world-book' in covered)
            and not (spec['label'] == 'watchfusion-sync' and 'smoke:watchfusion' in covered)]


# Small owner declaration, not a general JavaScript resolver. Static evidence
# is current only for these exact interface and literal caller objects.
DASHBOARD_HYDRATION_SOURCE = 'js/modules/features/dashboard-hydration-memory/dashboard-hydration-memory.js'
DASHBOARD_HYDRATION_DECLARATION = ('de048a977c83b83e464c848f41b87ceee3755e4b', 440,
                                  'window.EveDashboardHydrationMemory.getDiagnostics')
DASHBOARD_HYDRATION_TESTS = (
    ('smoke:dashboard-hidden-state', 'dashboard-hydration-memory',
     'tools/smoke/dashboard_adaptive_hydration_memory_browser_smoke.js', '4a4a26b1f8400c76540d426a8f54c10f11b5d6a9', 174),
    ('smoke:dashboard-core', 'dashboard-hydration-workspace-switch',
     'tools/smoke/dashboard_adaptive_hydration_workspace_switch_browser_smoke.js', 'dc824efdd6deb4edfbf6339a59ae25d941c99d38', 148),
)



# Exact independently executable assertion-only development leaves.
# Each record binds the old and repaired assertion source, the existing
# registered parent, and the closed inputs of the reproduced Node invocation.
# These are not release gates; a changed input or unsupported attempt falls back.
DEVELOPMENT_ASSERTION_LEAVES = [
  {
    "label": "agent-nexus-surface",
    "entry": "tools/smoke/agent_nexus_surface_smoke.js",
    "before": "ad0b44eb6abe301c3f305a50d25c68e0e77689c7",
    "after": "8de71934e3497e8ae98d44a3a5ca95842dec2b38",
    "observedReads": "ae9e7bdad31024c35f4cbf645599f58f90026ea6eb7fae78d514c433a3389be0",
    "inputs": {
      "css/modules/gemini/gemini_link_surfaces.agent-nexus.css": "efc95df8b97cbb52c3f806217ec3d0d3fa2df2a1",
      "js/config/manifest/scripts.parts/13-gemini.js": "3c97dd383072bfc2b23be58e042cd6f77fa3a193",
      "js/modules/gemini/search_monitor/agentNexus.js": "2c4288207a2ec272415ff1d0f6f0b5f27e9d19e9",
      "js/modules/gemini/search_monitor/nexusBrowser.js": "74fbe07453e6f738f4a3259cc11ed49c603e0de1",
      "js/modules/gemini/search_monitor/tloChat.js": "abd0c4db941f8093a1918040def36e285baf8d54",
      "tools/smoke/agent_nexus_integration_smoke.js": "f9848ca72ba189e18282ca3d86009d51964747b7",
      "package.json": "4cc799efa0417f397c0f2de78fdb6560e09a9ce5"
    }
  },
  {
    "label": "nexus-browser-surface",
    "entry": "tools/smoke/nexus_browser_surface_smoke.js",
    "before": "395111cb251180b3aa95cc5c9503701d4acea0ad",
    "after": "d4010aa6c98dee6258d1f4a3705c70e375aec226",
    "observedReads": "608238133f9171d6f716035b2cc49424b26841f107941a298906b75a5a273344",
    "inputs": {
      "css/modules/gemini/gemini_link_surfaces.css": "0c192fdd55a556a9153169bb0d9df9b2afd3c697",
      "css/modules/gemini/gemini_link_surfaces.nexus-browser.css": "c0499e581dee9f70e645bd534531bf87fb95abe3",
      "js/config/manifest/scripts.parts/13-gemini.js": "3c97dd383072bfc2b23be58e042cd6f77fa3a193",
      "js/modules/gemini/search_monitor/agentNexus.js": "2c4288207a2ec272415ff1d0f6f0b5f27e9d19e9",
      "js/modules/gemini/search_monitor/nexusBrowser.js": "74fbe07453e6f738f4a3259cc11ed49c603e0de1",
      "tools/Nexus-Browser/public/detached-state.js": "cb9832e90db53615fcbdfff8023c035cba3b9d18",
      "tools/Nexus-Browser/public/index.html": "8542a6eef5ce4f5a62437b4516f700d404611e4a",
      "tools/smoke/nexus_browser_integration_smoke.js": "7c7134833afc96f63e8c95f092132e6088000a8f",
      "package.json": "4cc799efa0417f397c0f2de78fdb6560e09a9ce5"
    }
  },
  {
    "label": "search-monitor-ai-home",
    "entry": "tools/smoke/search_monitor_ai_home_smoke.js",
    "before": "384f85140368d1c3335ad99da7de4d28c6fce084",
    "after": "1b19c32417130ead23c093952f146ec39fe52017",
    "observedReads": "718b561cabb59fa1374852c259c036d2efeaa764ca4bf2501673d82a8c3c09a5",
    "inputs": {
      "css/modules/gemini/gemini_link_surfaces.viewport.css": "d0c3e0562b6231b25507f4e96c780a9191b3f30e",
      "js/config/manifest/scripts.parts/13-gemini.js": "3c97dd383072bfc2b23be58e042cd6f77fa3a193",
      "js/modules/gemini/gemini-init.js": "4eafbedc64c42834a38afd23e6746972ad10dea7",
      "js/modules/gemini/html_loaders/layout/mdl_wrap/mdlLayoutWrapperUILoader.js": "e70ce4c89ff85b242162a6b4a85574aec1ea063a",
      "js/modules/gemini/search_monitor/agentNexus.js": "2c4288207a2ec272415ff1d0f6f0b5f27e9d19e9",
      "js/modules/gemini/search_monitor/nexusBrowser.js": "74fbe07453e6f738f4a3259cc11ed49c603e0de1",
      "js/modules/gemini/search_monitor/searchMonitorAiHome.js": "270a8cac79d0e35ce7e63c8a1e326fb56ba7d6a9",
      "js/modules/gemini/search_monitor/searchMonitorAiHome.markup.js": "ae5a059361cae9d7d3ba5e75e94d7750c0aff23a",
      "js/modules/gemini/search_monitor/tloChat.js": "abd0c4db941f8093a1918040def36e285baf8d54",
      "tools/Local-MoE-Harness/web/app.js": "948cbfcd64f51192d3e68687d5482a61a0daf174",
      "tools/Local-MoE-Harness/web/index.html": "309994ecdeed37fe4d15cd4c413c49f0eac02286",
      "tools/smoke/local_moe_integration_smoke.js": "b249ce197c27cedc2da0c49c518efcd91217ed38",
      "package.json": "4cc799efa0417f397c0f2de78fdb6560e09a9ce5"
    }
  },
  {
    "label": "tlo-chat-surface",
    "entry": "tools/smoke/tlo_chat_surface_smoke.js",
    "before": "fd25834033c6be64ce041333ad714252aaaf675b",
    "after": "70472bddb0217945df76f7f7e61b887a8c6f43e1",
    "observedReads": "a9809cdd8f7bdf54ccf60f06d03253e19855e4945e7afe9b6515d77e18911b33",
    "inputs": {
      "css/modules/gemini/gemini_link_surfaces.tlo-chat.css": "091b09fab4c00472b360691f2a329eaac316341d",
      "js/config/manifest/scripts.parts/13-gemini.js": "3c97dd383072bfc2b23be58e042cd6f77fa3a193",
      "js/modules/gemini/search_monitor/tloChat.js": "abd0c4db941f8093a1918040def36e285baf8d54",
      "tools/smoke/agent_nexus_integration_smoke.js": "f9848ca72ba189e18282ca3d86009d51964747b7",
      "package.json": "4cc799efa0417f397c0f2de78fdb6560e09a9ce5"
    }
  }
]

def dashboard_hydration_registrations(scripts):
    for parent, label, entry, oid, line in DASHBOARD_HYDRATION_TESTS:
        command = 'node '+entry
        parts = _parts(scripts.get(parent,''))
        if parts.count(command)==1:
            yield dict(source=DASHBOARD_HYDRATION_SOURCE,export=DASHBOARD_HYDRATION_DECLARATION,
                       parent=parent,label=label,path=entry,command=command,revision=oid,line=line,
                       commandOrdinal=parts.index(command))


def validate_manifest(manifest=None, package=None):
    manifest = load_manifest() if manifest is None else manifest
    if not isinstance(manifest, dict):
        raise ManifestError('qualification manifest must be an object')
    package = package or load_package()
    scripts = package.get('scripts') or {}
    if manifest.get('schema') != 'eveos.qualification-manifest.v3':
        raise ManifestError('qualification manifest schema drifted')
    gates = manifest.get('gates') or []
    if not gates:
        raise ManifestError('qualification manifest has no release gates')
    for item in gates:
        required = {'id', 'legacyScript', 'script', 'category', 'dependsOn', 'resources',
                    'contracts', 'sourcePatterns'}
        missing = sorted(required - set(item))
        if missing:
            raise ManifestError(f"gate {item.get('id', '<unknown>')} lacks: {', '.join(missing)}")
        for field in ('dependsOn', 'resources'):
            names = item[field]
            if not isinstance(names, list) or any(not isinstance(name, str) or not name
                                                  or name != name.strip() for name in names):
                raise ManifestError(f"gate {item['id']} requires {field} as an array of non-blank names")
        if item['category'] not in CATEGORIES:
            raise ManifestError(f"gate {item['id']} has unsupported category {item['category']}")
        if item['legacyScript'] not in scripts or item['script'] not in scripts:
            raise ManifestError(f"gate {item['id']} references an unknown npm script")
    _validate_graph(gates)

    legacy_name = manifest.get('legacyScript')
    if legacy_name not in scripts:
        raise ManifestError(f'legacy release script is missing: {legacy_name}')
    expected = [item['legacyScript'] for item in gates]
    actual = _top_level_scripts(scripts[legacy_name])
    if actual != expected:
        raise ManifestError(f'legacy/manifest parity failed: expected {expected}, observed {actual}')

    legacy_records, legacy_duplicates = transitive_inventory(expected, scripts)
    optimized_roots = [item['script'] for item in gates]
    optimized_records, optimized_duplicates = transitive_inventory(optimized_roots, scripts)
    deduplications = manifest.get('deduplications', [])
    if not isinstance(deduplications, list):
        raise ManifestError('deduplications must be an array of declarations')
    for index, declaration in enumerate(deduplications):
        if not isinstance(declaration, dict):
            raise ManifestError(f'deduplications[{index}] must be a declaration object')
        for field in ('script', 'removedFromGate', 'authoritativeGate', 'optimizedScript'):
            value = declaration.get(field)
            if not isinstance(value, str) or not value or value != value.strip():
                raise ManifestError(f'deduplications[{index}] requires {field} as a non-blank name')
    allowed = {item['script']: item for item in deduplications}
    by_gate = {gate['id']: gate for gate in gates}
    changed_roots = {gate['id'] for gate in gates if gate['script'] != gate['legacyScript']}
    if (len(allowed) != len(deduplications)
            or changed_roots != {item['removedFromGate'] for item in allowed.values()}):
        raise ManifestError('optimized gate substitutions require exact deduplication declarations')
    optimized_duplicate_names = {item['script'] for item in optimized_duplicates}
    if optimized_duplicate_names:
        raise ManifestError('optimized release still repeats npm scripts: ' + ', '.join(sorted(optimized_duplicate_names)))
    legacy_counts = {item['script']: item['count'] for item in legacy_duplicates}
    optimized_counts = {}
    for record in optimized_records:
        if record['kind'] == 'script':
            optimized_counts[record['id']] = optimized_counts.get(record['id'], 0) + 1
    for name, item in allowed.items():
        if legacy_counts.get(name, 0) < 2 or optimized_counts.get(name) != 1:
            raise ManifestError(f'deduplication proof drifted for {name}')
        removal = by_gate[item['removedFromGate']]
        authority = by_gate.get(item['authoritativeGate'])
        if removal['script'] != item['optimizedScript']:
            raise ManifestError(f'deduplication replacement is not selected by {removal["id"]}')
        if authority is None or authority is removal or not any(
                row['kind'] == 'script' and row['id'] == name and row['trail'][0] == authority['script']
                for row in optimized_records):
            raise ManifestError(f'deduplication survivor is not in the authoritative gate for {name}')
        original = _parts(scripts[removal['legacyScript']])
        remaining = [part for part in original if _npm_name(part) != name]
        if len(original)-len(remaining) != 1 or ' && '.join(remaining) != scripts[item['optimizedScript']]:
            raise ManifestError(f'optimized script is not an exact one-command subtraction for {name}')

    manifest_identity = _sha(json.dumps(manifest, sort_keys=True, separators=(',', ':')))
    graph_material = {
        'roots': optimized_roots,
        'scripts': {name: scripts[name] for name in sorted({r['id'] for r in optimized_records if r['kind'] == 'script'})}
    }
    return {
        'manifest': manifest,
        'manifestIdentity': manifest_identity,
        'coverageGraphIdentity': _sha(json.dumps(graph_material, sort_keys=True, separators=(',', ':'))),
        'legacyObligations': len(expected),
        'optimizedObligations': len(optimized_roots),
        'legacyDuplicates': legacy_duplicates,
        'optimizedDuplicates': optimized_duplicates,
        'deduplications': manifest.get('deduplications', []),
    }


def gate_specs(validated=None):
    validated = validated or validate_manifest()
    gates = []
    for item in validated['manifest']['gates']:
        gates.append({
            'label': item['id'],
            'argv': ['npm.cmd' if __import__('os').name == 'nt' else 'npm', 'run', '--silent', item['script']],
            'resources': sorted(set(item['resources'])),
            'dependsOn': list(item['dependsOn']),
            'category': item['category'],
            'script': item['script'],
            'legacyScript': item['legacyScript'],
            'contracts': list(item['contracts']),
        })
    return gates


def source_fingerprint(validated=None, root=ROOT):
    """Bind a qualification to Git source, index and any visible working changes."""
    validated = validated or validate_manifest()

    def git(*args):
        return subprocess.check_output(['git', '--no-optional-locks', *args], cwd=root)

    def anchor():
        revisions = git('rev-parse', 'HEAD', 'HEAD^{tree}').decode('ascii').splitlines()
        status = git('status', '--porcelain=v1', '-z', '--untracked-files=all', '--no-renames')
        index = git('ls-files', '--stage', '-z')
        return revisions, status, _sha(index)

    revisions, status, index = anchor()
    working = {}
    for change in status.split(b'\0'):
        if not change:
            continue
        name = os.fsdecode(change[3:])
        path = root/name
        try:
            info = path.lstat()
        except FileNotFoundError:
            working[name] = {'kind': 'absent'}
            continue
        if stat.S_ISLNK(info.st_mode):
            working[name] = {'kind': 'symlink', 'sha256': _sha(os.fsencode(os.readlink(path)))}
        elif stat.S_ISREG(info.st_mode) and not getattr(info, 'st_file_attributes', 0) & 0x400:
            if path.resolve(strict=True) != path.absolute():
                raise ValueError('Changed source path crosses a link: '+name)
            digest = hashlib.sha256()
            with path.open('rb') as source:
                for block in iter(lambda: source.read(1024*1024), b''):
                    digest.update(block)
            after = path.lstat()
            if (info.st_ino, info.st_dev, info.st_size, info.st_mode, info.st_mtime_ns) != (
                    after.st_ino, after.st_dev, after.st_size, after.st_mode, after.st_mtime_ns):
                raise ValueError('Changed source moved during qualification capture: '+name)
            working[name] = {'kind': 'file', 'mode': stat.S_IMODE(info.st_mode), 'sha256': digest.hexdigest()}
        else:
            raise ValueError('Unsupported changed source type: '+name)
    if (revisions, status, index) != anchor():
        raise ValueError('Git source changed during qualification capture')
    head, tree = revisions
    material = {
        'head': head, 'tree': tree, 'indexSha256': index,
        'status': [os.fsdecode(v) for v in status.split(b'\0') if v],
        'workingChanges': working,
        'manifestIdentity': validated['manifestIdentity'],
        'coverageGraphIdentity': validated['coverageGraphIdentity'],
    }
    return _sha(json.dumps(material, sort_keys=True, separators=(',', ':'))), material


def seal_source_report(report, fingerprint, root, cache, gates, *, validated=None, evidence=None, fingerprint_fn=None):
    """Only ordinary timed execution may seal the report and retain pure passes."""
    try:
        final = (fingerprint_fn(validated) if fingerprint_fn else source_fingerprint(root=root))
        stable = final[0] == fingerprint
        problem = None if stable else 'Source changed during qualification'
    except (OSError, ValueError, subprocess.CalledProcessError):
        stable, problem = False, 'Final source witness unavailable'
    if any(gate.get('inputChangedDuringGate') is True for gate in report['gates']):
        stable, problem = False, 'Gate input changed during qualification'
    report['inputSourceStable'] = stable
    if not stable:
        report.update(releaseEligible=False, dependencyClosureComplete=False, sourceWitnessError=problem)
        if report['status'] == 'PASS':
            report['status'] = 'HELD'
    elif cache:
        by_label = {gate['label']: gate for gate in gates}
        for result in report['gates']:
            cache.retain(by_label[result['gate']], result, evidence)
    return report
