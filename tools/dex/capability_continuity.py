"""Capability Continuity clause for DEX-terous Test Time.

Detects lost, disconnected, or drifted EveOS capabilities directly from existing
authoritative registries (Git hooks, setup/authoring, fixture catalog, engineering
safeguards, agent capability packs, audit scripts, and product feature surfaces)
plus live clone-local activation checks (hooksPath, EveOS Internal authoring,
flow parser). Advisory only; zero shadow registries.
"""
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

INTERNAL_NAME = 'EveOS Internal'
INTERNAL_EMAIL = 'eveos-internal@example.invalid'
HOOKS_PATH = 'tools/hooks'


def _git_cfg(repo, scope, key):
    res = subprocess.run(['git', '-C', str(repo), 'config', scope, '--get', key],
                         capture_output=True, text=True)
    return res.stdout.strip() if res.returncode == 0 else ''


def _check(cap_id, category, status, path, signal, next_step, criticality='HIGH'):
    return dict(id=cap_id, category=category, status=status, path=path,
                criticality=criticality, signal=signal, nextStep=next_step)


def clone_continuity(repo, snap_paths=None):
    """Verify live clone-local operational capabilities (hooks, authoring, parser)."""
    root = Path(repo)
    has_marker = ((root / 'tools/setup/eveos_author_identity.mjs').exists()
                  or (snap_paths and 'tools/setup/eveos_author_identity.mjs' in snap_paths))
    if not has_marker or not (root / '.git').exists():
        return []
    checks = []
    hooks = _git_cfg(root, '--local', 'core.hooksPath')
    checks.append(_check(
        'clone:git-hooks-path', 'clone-local',
        'ACTIVE' if hooks == HOOKS_PATH else 'DRIFTED',
        'tools/hooks/pre-commit',
        f'Local core.hooksPath is {hooks or "(unset)"} (expected {HOOKS_PATH}).',
        'Run `npm run hooks:install` to reactivate repository Git hooks.',
        criticality='CRITICAL'))
    name = _git_cfg(root, '--local', 'user.name')
    email = _git_cfg(root, '--local', 'user.email')
    ok_author = (name == INTERNAL_NAME and email == INTERNAL_EMAIL)
    checks.append(_check(
        'clone:authoring-eveos-internal', 'clone-local',
        'ACTIVE' if ok_author else 'DRIFTED',
        'tools/setup/eveos_author_identity.mjs',
        f'Local Git author is "{name or "(unset)"} <{email or "(unset)"}>" (expected {INTERNAL_NAME} <{INTERNAL_EMAIL}>).',
        'Run `npm run hooks:install` to restore EveOS Internal default authoring.',
        criticality='CRITICAL'))
    parser = _git_cfg(root, '--local', 'eveos.dexFlowParser')
    ok_parser = bool(parser and Path(parser).is_file())
    checks.append(_check(
        'clone:dex-flow-parser', 'clone-local',
        'ACTIVE' if ok_parser else 'DRIFTED',
        'tools/dex/freshness.py',
        'Local eveos.dexFlowParser is configured and present.' if ok_parser else 'Local eveos.dexFlowParser is unset or missing.',
        'Point `git config --local eveos.dexFlowParser <path-to-acorn.js>` at the pinned parser.',
        criticality='HIGH'))
    return checks


def tracked_continuity(snap, area_stats=None):
    """Audit tracked EveOS capability surfaces against existing authoritative registries."""
    paths = set(snap.by_path)
    text = snap.text
    checks = []
    pkg_raw = text.get('package.json', '')
    try:
        scripts = json.loads(pkg_raw).get('scripts', {}) if pkg_raw else {}
    except ValueError:
        scripts = {}
    scripts_blob = '\n'.join(f'{k}: {v}' for k, v in scripts.items())
    pc = text.get('tools/hooks/pre-commit', '')
    pp = text.get('tools/hooks/pre-push', '')
    pm = text.get('tools/hooks/post-merge', '')
    qm = text.get('tools/qualification/eveos_qualification_manifest.v3.json', '')
    wiring = '\n'.join((scripts_blob, pc, pp, qm))

    # 1. Hook guards & authoring enforcement
    if 'tools/hooks/pre-commit' in paths:
        missing = [m for m in ('first_party_file_size_smoke.js', 'first_party_file_growth_guard.js',
                               'eveos_repo_hygiene_guard.mjs', 'tools/dex/dex.py admit',
                               'EveOS Internal') if m not in pc]
        checks.append(_check(
            'hook:pre-commit-guards', 'hooks', 'ACTIVE' if not missing else 'DRIFTED',
            'tools/hooks/pre-commit',
            'All mandatory pre-commit guards active.' if not missing else f'pre-commit missing guards: {", ".join(missing)}.',
            'Restore missing guard invocations in tools/hooks/pre-commit.', criticality='CRITICAL'))
    if 'tools/hooks/pre-push' in paths:
        missing = [m for m in ('eveos_publication_scope.py', 'genesis --verify', 'EveOS Internal') if m not in pp]
        checks.append(_check(
            'hook:pre-push-guards', 'hooks', 'ACTIVE' if not missing else 'DRIFTED',
            'tools/hooks/pre-push',
            'All mandatory pre-push guards active.' if not missing else f'pre-push missing guards: {", ".join(missing)}.',
            'Restore missing guard invocations in tools/hooks/pre-push.', criticality='CRITICAL'))
    if 'tools/hooks/post-merge' in paths:
        ok = 'tools/extensions/assemble.cjs' in pm
        checks.append(_check(
            'hook:post-merge-bridge', 'hooks', 'ACTIVE' if ok else 'DRIFTED',
            'tools/hooks/post-merge',
            'post-merge rebuilds EveOS Bridge extension on pull.' if ok else 'post-merge lost EveOS Bridge rebuild.',
            'Restore assemble.cjs invocation in tools/hooks/post-merge.', criticality='HIGH'))

    # 2. Setup / bootstrap / doctor continuity
    if 'tools/setup/eveos_bootstrap.mjs' in paths and 'tools/setup/eveos_author_identity.mjs' in paths:
        boot = text.get('tools/setup/eveos_bootstrap.mjs', '')
        doc = text.get('tools/setup/eveos_doctor.mjs', '')
        ok_boot = 'eveos_author_identity.mjs' in boot
        ok_doc = 'eveos_author_identity.mjs' in doc
        checks.append(_check(
            'setup:bootstrap-authoring', 'setup', 'ACTIVE' if ok_boot else 'DRIFTED',
            'tools/setup/eveos_bootstrap.mjs',
            'Bootstrap installs hooks and EveOS Internal authoring.' if ok_boot else 'Bootstrap no longer installs hooks/EveOS Internal authoring.',
            'Invoke tools/setup/eveos_author_identity.mjs --apply during bootstrap.', criticality='HIGH'))
        if 'tools/setup/eveos_doctor.mjs' in paths:
            checks.append(_check(
                'setup:doctor-authoring', 'setup', 'ACTIVE' if ok_doc else 'DRIFTED',
                'tools/setup/eveos_doctor.mjs',
                'Doctor checks hooks and EveOS Internal authoring.' if ok_doc else 'Doctor no longer checks hooks/EveOS Internal authoring.',
                'Call inspectAuthoring in tools/setup/eveos_doctor.mjs.', criticality='HIGH'))

    # 3. Smoke-registry extension coverage (.js, .mjs, .cjs, .py)
    if 'tools/audit/smoke-registry-audit.js' in paths:
        sra = text.get('tools/audit/smoke-registry-audit.js', '')
        exts = [e for e in ('.js', '.mjs', '.cjs', '.py') if e not in sra]
        checks.append(_check(
            'audit:smoke-registry-extensions', 'audits', 'ACTIVE' if not exts else 'DRIFTED',
            'tools/audit/smoke-registry-audit.js',
            'Smoke registry audits .js/.mjs/.cjs/.py entry points.' if not exts else f'Smoke registry blind to extensions: {", ".join(exts)}.',
            'Cover all four extensions in tools/audit/smoke-registry-audit.js.', criticality='HIGH'))

    # 4. Every tracked audit script must remain wired into pkg/hooks/manifest or another audit
    audit_files = sorted(p for p in paths if p.startswith('tools/audit/') and p.endswith(('.js', '.mjs', '.cjs', '.py')))
    audit_corpus = '\n'.join(text.get(p, '') for p in audit_files)
    for af in audit_files:
        name = PurePosixPath(af).name
        stem = PurePosixPath(af).stem
        wired = (name in wiring or stem in wiring or audit_corpus.count(name) > text.get(af, '').count(name)
                 or audit_corpus.count(stem) > text.get(af, '').count(stem))
        if not wired:
            checks.append(_check(
                f'audit:unwired:{stem}', 'audits', 'DRIFTED', af,
                f'Audit tool {af} is not referenced by package.json, hooks, qualification manifest, or another audit.',
                'Wire the audit into an npm script/gate or retire it cleanly.', criticality='HIGH'))

    # 5. Fixture catalog continuity (Push / Storage / Engineering fixtures)
    if 'tools/fixtures/catalog.json' in paths:
        try:
            cat = json.loads(text.get('tools/fixtures/catalog.json', '{}'))
            fixtures = cat.get('fixtures', [])
        except ValueError:
            fixtures = []
        wired_runner = 'tools/fixtures/run.py' in scripts_blob and 'tools/fixtures/run.py' in paths
        checks.append(_check(
            'fixtures:catalog-runner', 'fixtures',
            'ACTIVE' if (wired_runner and len(fixtures) > 0) else 'DRIFTED',
            'tools/fixtures/catalog.json',
            f'{len(fixtures)} catalog fixtures wired through tools/fixtures/run.py.' if wired_runner else 'Fixture catalog runner tools/fixtures/run.py is missing or unwired.',
            'Restore tools/fixtures/run.py and fixture:run/test:fixture-catalog scripts.', criticality='HIGH'))

    # 6. Engineering safeguards invariants -> authoritativeTests in package.json
    sg_path = 'tools/qualification/eveos_engineering_safeguards.v1.json'
    if sg_path in paths:
        try:
            invariants = json.loads(text.get(sg_path, '{}')).get('invariants', [])
        except ValueError:
            invariants = []
        for inv in invariants:
            missing_tests = [t for t in inv.get('authoritativeTests', ()) if t not in scripts]
            checks.append(_check(
                f"safeguard:{inv.get('id', 'unknown')}", 'safeguards',
                'ACTIVE' if not missing_tests else 'DRIFTED', sg_path,
                f"All {len(inv.get('authoritativeTests', ()))} authoritative tests wired." if not missing_tests
                else f"Missing authoritativeTests scripts: {', '.join(missing_tests)}.",
                'Restore missing authoritativeTests scripts in package.json.', criticality='CRITICAL'))

    # 7. Agent capability packs registry continuity
    reg_path = 'config/agents/capabilities/registry.json'
    if reg_path in paths:
        try:
            packs = json.loads(text.get(reg_path, '{}')).get('packs', [])
        except ValueError:
            packs = []
        ids = {p.get('id') for p in packs}
        broken = []
        for pack in packs:
            if pack.get('path') not in paths:
                broken.append(f"{pack.get('id')}:missing-file({pack.get('path')})")
            for req in pack.get('requires', ()):
                if req not in ids:
                    broken.append(f"{pack.get('id')}:missing-req({req})")
        checks.append(_check(
            'agents:capability-packs', 'agent-packs', 'ACTIVE' if not broken else 'DRIFTED', reg_path,
            f'All {len(packs)} agent capability packs resolve cleanly.' if not broken else f'Broken capability pack links: {", ".join(broken)}.',
            'Repair missing pack files or requires links in config/agents/capabilities/registry.json.', criticality='HIGH'))

    # 8. Product feature manifest wiring (js/modules/features/*)
    manifest_blob = '\n'.join(text.get(p, '') for p in paths if p.startswith('js/config/manifest/') or p == 'EveOS.html')
    feat_dirs = sorted({p.split('/')[3] for p in paths
                        if p.startswith('js/modules/features/') and len(p.split('/')) > 4 and p.endswith('.js')})
    if feat_dirs and manifest_blob:
        unwired_feats = [d for d in feat_dirs if f'features/{d}/' not in manifest_blob]
        checks.append(_check(
            'features:manifest-wiring', 'product-features', 'ACTIVE' if not unwired_feats else 'DRIFTED',
            'js/config/manifest/scripts.js',
            f'All {len(feat_dirs)} feature modules wired in manifest/EveOS.html.' if not unwired_feats
            else f'Feature directories absent from manifest: {", ".join(unwired_feats)}.',
            'Wire missing feature scripts into js/config/manifest/scripts.parts/ or retire dead modules.', criticality='HIGH'))

    # 9. DEX CLI extension wiring, per-file leaf expansion, and footprint hygiene continuity
    if 'tools/dex/cli_extensions.py' in paths:
        ext_src = text.get('tools/dex/cli_extensions.py', '')
        required_ext = ('gap_inspector', 'brief', 'cycle', 'cell_report', 'execution_observations',
                        'usefulness', 'admission', 'genesis')
        missing_ext = [m for m in required_ext if f"'{m}'" not in ext_src or f'tools/dex/{m}.py' not in paths]
        checks.append(_check(
            'dex:cli-extensions-wiring', 'dex-tooling', 'ACTIVE' if not missing_ext else 'DRIFTED',
            'tools/dex/cli_extensions.py',
            'All core DEX CLI extensions (including gap_inspector/brief/cycle) wired and present.'
            if not missing_ext else f'DEX CLI extensions missing or unwired: {", ".join(missing_ext)}.',
            'Restore missing extension modules and FAST_MAP/MODULES wiring in tools/dex/cli_extensions.py.',
            criticality='HIGH'))

    if 'tools/qualification/eveos_publication_scope.py' in paths:
        pub_src = text.get('tools/qualification/eveos_publication_scope.py', '')
        exp_src = text.get('tools/qualification/eveos_scope_expand.py', '')
        exp_present = 'tools/qualification/eveos_scope_expand.py' in paths
        missing_pub = [m for m in ('expand_test_leaf', 'carried_cases_for') if m not in pub_src]
        has_script_split = 'expand_unittest_script' in exp_src
        ok_exp = exp_present and not missing_pub and has_script_split
        checks.append(_check(
            'qualification:per-file-leaf-expansion', 'qualification', 'ACTIVE' if ok_exp else 'DRIFTED',
            'tools/qualification/eveos_publication_scope.py',
            'Publication scope expands unittest/node test globs and multi-class timed-qual scripts per leaf with per-case carry.'
            if ok_exp else f'Per-file/per-class leaf expansion drifted (helper={exp_present}, scriptSplit={has_script_split}, missing={", ".join(missing_pub) or "none"}).',
            'Keep eveos_scope_expand.py (including expand_unittest_script) wired into tools/qualification/eveos_publication_scope.py.',
            criticality='HIGH'))

    if 'tools/dex/case_reuse.py' in paths:
        cr_src = text.get('tools/dex/case_reuse.py', '')
        ok_ext = 'external_verified' in cr_src and 'redirected import search location' in cr_src
        checks.append(_check(
            'dex:case-reuse-external-import-precision', 'dex-tooling', 'ACTIVE' if ok_ext else 'DRIFTED',
            'tools/dex/case_reuse.py',
            'External site-packages/stdlib failed lookups stay verified outside-repo without poisoning footprints with git:.'
            if ok_ext else 'External-import precision guard drifted in tools/dex/case_reuse.py.',
            'Preserve external_verified outside-repo filtering and redirected symlink fail-closed checks in tools/dex/case_reuse.py.',
            criticality='HIGH'))

    if 'tools/dex/usefulness_fast.py' in paths and 'tools/dex/observe_batch.py' in paths:
        uf_src = text.get('tools/dex/usefulness_fast.py', '')
        ob_src = text.get('tools/dex/observe_batch.py', '')
        ok_fp = ('extra_dead_footprint_keys' in uf_src and 'extra_dead_footprint_keys' in ob_src
                 and 'prune_footprints' in ob_src)
        checks.append(_check(
            'dex:footprint-hygiene-and-batch', 'dex-tooling', 'ACTIVE' if ok_fp else 'DRIFTED',
            'tools/dex/observe_batch.py',
            'Automatic dead-entry footprint pruning and batch observation hygiene active.'
            if ok_fp else 'Footprint auto-pruning or extra_dead_footprint_keys hook drifted.',
            'Restore extra_dead_footprint_keys and auto-pruning wiring across observe_batch.py and usefulness_fast.py.',
            criticality='HIGH'))

    # 10. Unobserved capability subsystems (0% executed coverage in DEX observations)
    unobserved = []
    if area_stats:
        for area_name, info in sorted(area_stats.items()):
            if info.get('cells', 0) >= 10 and info.get('ran') is not None and info['ran'] == 0.0:
                unobserved.append(dict(area=area_name, cells=info['cells']))
    return checks, unobserved


def summarize(repo, snap, area_stats=None):
    """Combine tracked and live clone-local capability continuity checks."""
    tracked, unobserved = tracked_continuity(snap, area_stats=area_stats)
    local = clone_continuity(repo, snap.by_path)
    all_checks = tracked + local
    drifted = [c for c in all_checks if c['status'] != 'ACTIVE']
    total = len(all_checks)
    active = total - len(drifted)
    score = round(100.0 * active / total, 1) if total else 100.0
    return dict(
        scope='TRACKED_REGISTRIES_AND_CLONE_LOCAL_ACTIVATION',
        total=total, active=active, drifted=len(drifted),
        score=score, unobservedCount=len(unobserved),
        unobservedSubsystems=unobserved,
        issues=drifted)


def capability_loss_leads(repo, snap):
    """Return drifted capabilities as actionable leads for `dex leads`."""
    summary = summarize(repo, snap)
    leads = []
    for item in summary['issues']:
        path = item['path'] if item['path'] in snap.by_path else next(iter(sorted(snap.by_path)), item['path'])
        leads.append(dict(
            kind='capability-loss', paths=[path], status='CANDIDATE',
            criticality=item['criticality'], capabilityId=item['id'],
            capabilityCategory=item['category'],
            signal=f"[{item['id']}] {item['signal']}",
            nextStep=item['nextStep']))
    return leads


def refresh_live(repo, summary):
    """Refresh clone-local capability checks even when the cached CSV summary is reused."""
    cap = summary.get('capabilityContinuity')
    if not cap:
        return cap
    tracked_issues = [i for i in cap.get('issues', ()) if i.get('category') != 'clone-local']
    local = clone_continuity(repo)
    local_drifted = [c for c in local if c['status'] != 'ACTIVE']
    prior_local = cap.get('cloneLocalTotal')
    tracked_total = cap['total'] - (prior_local if prior_local is not None else len(local))
    total = max(0, tracked_total) + len(local)
    issues = tracked_issues + local_drifted
    active = max(0, total - len(issues))
    updated = dict(cap, total=total, active=active, drifted=len(issues), cloneLocalTotal=len(local),
                   score=round(100.0 * active / total, 1) if total else 100.0, issues=issues)
    summary['capabilityContinuity'] = updated
    return updated


def format_summary(cap):
    if not cap:
        return []
    lines = [f"DEX_CAPABILITIES active={cap['active']}/{cap['total']} drifted={cap['drifted']} "
             f"unobserved={cap['unobservedCount']} score={cap['score']}%"]
    for item in cap.get('issues', ())[:5]:
        lines.append(f"  CAPABILITY_DRIFT [{item['criticality']}] {item['id']}: {item['signal']}")
    return lines
