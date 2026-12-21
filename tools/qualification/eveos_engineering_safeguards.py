#!/usr/bin/env python3
"""Cheap, mutation-tested protection for durable EveOS engineering invariants."""
from __future__ import annotations

import argparse
import copy
import json
from math import isfinite
from pathlib import Path
import re
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory

from eveos_qualification_manifest import ROOT, load_manifest, load_package, transitive_inventory, validate_manifest


REGISTRY_PATH = Path(__file__).with_name('eveos_engineering_safeguards.v1.json')
REPORT_ROOT = ROOT / 'data/runtime/smoke-results/timed-qualification'
ENTRYPOINT = 'python -B tools/qualification/eveos_engineering_safeguards.py --self-test'


def load_registry(path=None):
    return json.loads((Path(path) if path else REGISTRY_PATH).read_text(encoding='utf-8'))


def qualification_entry(registry):
    matches = [item for item in registry.get('invariants', [])
               if item.get('id') == 'qualification-engine-v3-release-authority']
    if len(matches) != 1: raise ValueError('registry must contain one qualification-v3 authority entry')
    return matches[0]


def validate_registry(registry):
    errors = []
    if registry.get('schema') != 'eveos.engineering-safeguards.v1':
        errors.append('registry schema must be eveos.engineering-safeguards.v1')
    if not isinstance(registry.get('version'), int) or registry.get('version', 0) < 1:
        errors.append('registry version must be a positive integer')
    ids = set()
    required = {'id', 'owner', 'authoritativeTests', 'originalProblem', 'validatedBehavior',
                'recoveryRef', 'performance', 'intentionalUpgrade'}
    for item in registry.get('invariants', []):
        missing = sorted(required-set(item))
        if missing: errors.append(f"invariant {item.get('id', '<unknown>')} lacks {', '.join(missing)}")
        if item.get('id') in ids: errors.append(f"duplicate invariant id: {item.get('id')}")
        ids.add(item.get('id'))
        if not item.get('authoritativeTests'): errors.append(f"invariant {item.get('id')} has no authoritative tests")
        if not re.fullmatch(r'[0-9a-f]{40}', str(item.get('recoveryRef', ''))):
            errors.append(f"invariant {item.get('id')} recoveryRef must be a full Git SHA")
    return errors


def current_errors(registry=None, package=None, manifest=None, *, check_git=True):
    registry, package = registry or load_registry(), package or load_package()
    manifest = load_manifest() if manifest is None else manifest
    errors = validate_registry(registry); scripts = package.get('scripts') or {}
    try: entry = qualification_entry(registry)
    except ValueError as error: return [*errors, str(error)]
    if scripts.get('verify') != 'python -B tools/qualification/eveos_timed_qualification.py --profile verify':
        errors.append('npm run verify no longer invokes the authoritative full-release engine')
    if not scripts.get('verify:legacy'):
        errors.append('npm run verify:legacy comparison oracle is missing')
    if scripts.get('smoke:engineering-safeguards-contract') != ENTRYPOINT:
        errors.append('engineering safeguards entrypoint drifted or was removed')
    try:
        records, _ = transitive_inventory(['test:guardrails'], scripts)
        registered = {record['id'] for record in records if record['kind'] == 'script'}
        for required in entry.get('authoritativeTests', []):
            if required not in registered:
                errors.append(f'test:guardrails lost authoritative regression: {required}')
        validated = validate_manifest(manifest, package)
        if validated['legacyObligations'] != entry.get('requiredObligations'):
            errors.append('release obligation count changed without updating the safeguards registry')
    except (ValueError, KeyError) as error:
        errors.append(f'qualification manifest parity failed: {error}')
    if check_git and not errors:
        recovery = entry['recoveryRef']+'^{commit}'
        exists = subprocess.run(['git', 'cat-file', '-e', recovery], cwd=ROOT,
                                capture_output=True, check=False)
        if exists.returncode != 0: errors.append('recoveryRef is not available in local Git history')
    return errors


def release_sample_errors(receipt, required_gates, manifest_identity):
    """Classify benchmark input only; this does not verify a release or its current HEAD."""
    if not isinstance(receipt, dict):
        return ['receipt is not an object']
    source = receipt.get('inputSourceMaterial')
    source_bound = (isinstance(source, dict)
                    and all(isinstance(source.get(k), str) and re.fullmatch('[0-9a-f]{40}', source[k])
                            for k in ('head', 'tree'))
                    and source.get('status') == [] and source.get('workingChanges') == {})
    counts = tuple(receipt.get(k) for k in ('expectedGates', 'observedGates', 'executedChecks', 'reusedChecks'))
    checks = [
        (receipt.get('schema') == 'eveos.timed-qualification.v3', 'receipt schema is not v3'),
        (receipt.get('profile') in ('verify', 'release') and receipt.get('qualificationScope') == 'full-release',
         'receipt is not full-release scope'),
        (receipt.get('status') == 'PASS' and receipt.get('releaseEligible') is True, 'receipt is not release eligible'),
        (receipt.get('dependencyClosureComplete') is True and receipt.get('skippedChecks') == [],
         'dependency closure is incomplete'),
        (receipt.get('dynamicResultsCached') is False, 'dynamic results were cached'),
        (all(type(n) is int for n in counts) and counts == (required_gates, required_gates, required_gates, 0),
         'receipt does not contain every required fresh obligation'),
        (receipt.get('inputSourceStable') is True and source_bound, 'receipt lacks a stable, clean source witness'),
        (receipt.get('coverageManifestIdentity') == manifest_identity, 'receipt manifest identity is stale')]
    return [message for passed, message in checks if not passed]


def recent_release_samples(root, required_gates, manifest_identity):
    # Folder names provide temporal discovery, not evidence of release scope.
    roots = [path for profile in ('verify', 'release') for path in root.glob(profile+'-*/report.json')]
    roots.sort(key=lambda path: path.parent.name.split('-', 1)[1], reverse=True)
    samples = []
    for path in roots:
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
            if release_sample_errors(report, required_gates, manifest_identity):
                continue
            seconds = report.get('elapsedSeconds')
            if type(seconds) in (int, float) and isfinite(seconds) and seconds > 0:
                samples.append(float(seconds))
        except (OSError, ValueError, TypeError, OverflowError):
            continue
        if len(samples) == 5:
            break
    return samples


def performance_warning(registry, manifest_identity):
    entry = qualification_entry(registry)
    values = recent_release_samples(REPORT_ROOT, entry['requiredObligations'], manifest_identity)
    if len(values) < 2: return None
    perf = entry['performance']; reference = min(float(perf['referenceSeconds']), statistics.median(values))
    threshold = max(float(perf['minimumWarningSeconds']), reference*float(perf['warnRatio']))
    if values[0] > threshold:
        return f'latest eligible full-release sample {values[0]:.2f}s exceeds advisory threshold {threshold:.2f}s'
    return None


def _expect_failure(label, registry, package, manifest, fragment):
    errors = current_errors(registry, package, manifest, check_git=False)
    if not any(fragment in error for error in errors):
        raise AssertionError(f'{label} mutation was not rejected: {errors}')


def self_test():
    registry, package, manifest = load_registry(), load_package(), load_manifest()
    errors = current_errors(registry, package, manifest)
    if errors: raise AssertionError('current safeguards failed: '+str(errors))

    missing = copy.deepcopy(manifest); missing['gates'].pop()
    _expect_failure('missing obligation', registry, package, missing, 'legacy/manifest parity failed:')
    broken = copy.deepcopy(manifest); broken['gates'][1]['dependsOn'] = ['absent-owner']
    _expect_failure('broken dependency', registry, package, broken,
                    'has missing dependencies: absent-owner')
    misordered_assets = copy.deepcopy(manifest)
    asset_gate = next(g for g in misordered_assets['gates'] if g['id'] == 'audit-runtime-assets')
    asset_gate['dependsOn'] = ['guardrails']
    _expect_failure('runtime asset audit before generated inputs', registry, package, misordered_assets,
                    'audit-runtime-assets must depend on build-asset-versions')
    asset_gate['dependsOn'] = ['audit-nexus-browser-port']  # The builder remains an ancestor.
    if current_errors(registry, package, misordered_assets, check_git=False):
        raise AssertionError('valid transitive asset-build dependency was rejected')
    extra_package = copy.deepcopy(package)
    extra_package['scripts']['smoke:unrelated-contract'] = 'node tools/setup/eveos_doctor.mjs'
    for label, gate_id, message in (
            ('undeclared optimized replacement', 'audit-runtime-assets', 'substitutions require exact deduplication'),
            ('deduplication replacement not selected', 'capability-surfaces', 'replacement is not selected')):
        swapped = copy.deepcopy(manifest)
        next(g for g in swapped['gates'] if g['id'] == gate_id)['script'] = 'smoke:unrelated-contract'
        _expect_failure(label, registry, extra_package, swapped, message)
    misbound = copy.deepcopy(manifest)
    misbound['deduplications'][0]['authoritativeGate'] = 'audit-runtime-assets'
    _expect_failure('wrong surviving gate', registry, package, misbound, 'survivor is not in the authoritative gate')
    for label, declarations, message in (
            ('null deduplication table', None, 'deduplications must be an array'),
            ('scalar deduplication entry', ['coverage'], 'must be a declaration object'),
            ('unhashable deduplication script', [{**manifest['deduplications'][0], 'script': ['coverage']}],
             'requires script as a non-blank name'),
            ('missing deduplication owner', [{k: v for k, v in manifest['deduplications'][0].items()
                                             if k != 'authoritativeGate'}],
             'requires authoritativeGate as a non-blank name')):
        malformed = copy.deepcopy(manifest)
        malformed['deduplications'] = declarations
        _expect_failure(label, registry, package, malformed, message)
    for malformed, message in (({}, 'qualification manifest schema drifted'),
                               ([], 'qualification manifest must be an object')):
        _expect_failure('explicit empty manifest', registry, package, malformed, message)
    reordered = copy.deepcopy(manifest)
    reordered['gates'][0], reordered['gates'][1] = reordered['gates'][1], reordered['gates'][0]
    _expect_failure('reordered obligations', registry, package, reordered, 'legacy/manifest parity failed:')
    altered = copy.deepcopy(package); altered['scripts']['verify'] = 'npm run qualify:fast:timed'
    _expect_failure('altered verify', registry, altered, manifest, 'authoritative full-release')
    bypass = copy.deepcopy(package); bypass['scripts'].pop('verify:legacy')
    _expect_failure('removed recovery oracle', registry, bypass, manifest, 'comparison oracle is missing')
    unregistered = copy.deepcopy(package)
    unregistered['scripts']['test:guardrails:shared'] = unregistered['scripts']['test:guardrails:shared'].replace(
        ' && npm run --silent smoke:engineering-safeguards-contract', '')
    _expect_failure('removed registration', registry, unregistered, manifest, 'lost authoritative regression')

    identity = validate_manifest(manifest, package)['manifestIdentity']
    required = qualification_entry(registry)['requiredObligations']
    receipt = {'schema': 'eveos.timed-qualification.v3', 'profile': 'verify', 'qualificationScope': 'full-release',
               'status': 'PASS', 'releaseEligible': True, 'dependencyClosureComplete': True, 'skippedChecks': [],
               'dynamicResultsCached': False, 'observedGates': required, 'expectedGates': required,
               'executedChecks': required, 'reusedChecks': 0, 'inputSourceStable': True,
               'inputSourceMaterial': {'head': '1'*40, 'tree': '2'*40, 'status': [], 'workingChanges': {}},
               'coverageManifestIdentity': identity, 'elapsedSeconds': 120}
    if release_sample_errors(receipt, required, identity): raise AssertionError('valid sample was rejected')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        cases = (
            ('verify-20260101T000000Z', receipt),
            ('release-20260102T000000Z', dict(receipt, profile='release', elapsedSeconds=180)),
            ('verify-20260103T000000Z', dict(receipt, profile='fast', qualificationScope='partial',
                                           releaseEligible=False, elapsedSeconds=1)),
            ('verify-20260104T000000Z', dict(receipt, inputSourceStable=False, elapsedSeconds=2)),
            ('verify-20260105T000000Z', dict(receipt, status='INTERRUPTED', elapsedSeconds=3)),
            ('verify-20260106T000000Z', dict(receipt, executedChecks=required-1, elapsedSeconds=4)),
            ('verify-20260107T000000Z', dict(receipt, coverageManifestIdentity='stale', elapsedSeconds=5)),
            ('verify-20260108T000000Z', dict(receipt, elapsedSeconds=True)),
            ('verify-20260109T000000Z', dict(receipt, status='HELD', releaseEligible=False, elapsedSeconds=6)),
            ('verify-20260110T000000Z', dict(receipt, inputSourceMaterial={'head': 'missing'}, elapsedSeconds=7)),
            ('verify-20260111T000000Z', []),
        )
        for name, report in cases:
            folder = root/name
            folder.mkdir()
            (folder/'report.json').write_text(json.dumps(report), encoding='utf-8')
        if recent_release_samples(root, required, identity) != [180.0, 120.0]:
            raise AssertionError('performance benchmark accepted an ineligible or nonnumeric report')

    upgraded_registry, upgraded_package, upgraded_manifest = (copy.deepcopy(registry), copy.deepcopy(package),
                                                               copy.deepcopy(manifest))
    upgraded_package['scripts']['smoke:future-contract'] = 'node -e "process.exit(0)"'
    upgraded_package['scripts']['verify:legacy'] += ' && npm run smoke:future-contract'
    upgraded_manifest['gates'].append({
        'id': 'future-contract', 'legacyScript': 'smoke:future-contract', 'script': 'smoke:future-contract',
        'category': 'pure', 'dependsOn': ['build-asset-versions'], 'resources': [],
        'contracts': ['intentional future invariant'], 'sourcePatterns': ['tools/qualification/']})
    qualification_entry(upgraded_registry)['requiredObligations'] = qualification_entry(registry)['requiredObligations'] + 1
    if current_errors(upgraded_registry, upgraded_package, upgraded_manifest, check_git=False):
        raise AssertionError('coherent intentional upgrade was rejected')
    print('EVEOS_ENGINEERING_SAFEGUARDS_OK cases=19 current=true intentionalUpgrade=true releaseSamples=true')
    return registry, identity


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        try: registry, manifest_identity = self_test()
        except Exception as error:
            print(f'EVEOS_ENGINEERING_SAFEGUARDS_FAIL {error}', file=sys.stderr); return 1
        warning = performance_warning(registry, manifest_identity)
        if warning: print('EVEOS_ENGINEERING_SAFEGUARDS_WARNING '+warning, file=sys.stderr)
        return 0
    errors = current_errors()
    if errors:
        print('EVEOS_ENGINEERING_SAFEGUARDS_FAIL '+json.dumps(errors), file=sys.stderr); return 1
    print('EVEOS_ENGINEERING_SAFEGUARDS_OK current=true'); return 0


if __name__ == '__main__': sys.exit(main())
