"""Verify gates carry a last pass while nothing they executed or read has changed (DEX footprints).

Each verify gate runs with DEX observation switched on, so its footprint (every repository file it
executed or read, by content hash, plus npm script bodies and runtime versions) is recorded under
its argv. Next time, a gate whose last result was a pass and whose footprint is unchanged returns
a reused PASS without running. A carried verify is never release eligible: `npm run verify -- --fresh`
or DEX_FULL=1 is the full recheck that runs every gate and refreshes every footprint.
"""
import os, shutil, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/dex'))
import check_reuse  # noqa: E402
import execution_observations as observe  # noqa: E402

# Gates that own their own fresh evidence or forbid preloads run as before, unobserved.
UNOBSERVED = {'dex-contracts', 'fast'}


def enabled(profile, fresh):
    return profile in ('verify', 'fast', 'integration', 'nexus') and not fresh and os.environ.get('DEX_FULL') != '1'


def _acquire(result, root, argv, py, js):
    """Acquisition is advisory. Never create a pass or change a gate's exit code."""
    if result.get('status') != 'PASS' or result.get('execution') != 'executed' or not (py or js):
        return
    try:
        from js_measurement import verified_flow_parser
        parser = os.environ.get('DEX_TEST_PARSER')
        if js and not parser:
            import subprocess
            parser = subprocess.check_output(['git','config','--local','--default','','--get','eveos.dexFlowParser'],
                                             cwd=root, text=True, timeout=10).strip()
        if js and not parser:
            result['observationIssue'] = 'No pinned parser for JavaScript'
        parser = verified_flow_parser(parser) if js and parser else None
        if py or parser:
            snapshot = observe._light_snapshot(root)
            acquisition = observe.merge(root, snapshot, parser, py, js if parser else {}, ' '.join(argv))
            result['newlyObserved'] = acquisition['newlyObserved']
    except Exception as error:
        result['observationIssue'] = check_reuse.invalidation_diagnostic(error)


def affected(runner, spec, evidence, **options):
    """Observe only non-carrying, pure development checks. Never change affected reuse eligibility."""
    from eveos_qualification_manifest import DEVELOPMENT_ASSERTION_LEAVES
    commands = {row['label']: ['node', row['entry']] for row in DEVELOPMENT_ASSERTION_LEAVES}
    commands['agents-pointer-contract'] = ['node', '--test', 'tests/eveos_agents_pointer.test.mjs']
    for label, script in [('audioflix-mode-requirements','smoke:audioflix-mode-requirements'),
                          ('spotify-mode-handoff','smoke:spotify-mode-handoff-regression')]:
        commands[label] = ['npm.cmd' if os.name == 'nt' else 'npm', 'run', '--silent', script]
    if (commands.get(spec['label']) != spec['argv'] or spec['category'] != 'pure'
            or spec.get('ownedBrowser') or spec.get('observeEnvironment')
            or os.environ.get('NODE_OPTIONS') or os.environ.get('NODE_V8_COVERAGE')):
        return runner(spec, evidence, **options)
    root = str(ROOT)
    witness = check_reuse.source_witness(root)
    if witness is None:
        return runner(spec, evidence, **options)
    try:
        work, extra = observe.observation_env(root)
    except OSError as error:
        result = runner(spec, evidence, **options)
        result['observationIssue'] = check_reuse.invalidation_diagnostic(error)
        return result
    try:
        result = runner({**spec, 'observeEnvironment': extra}, evidence, **options)
        if result.get('status') == 'PASS' and check_reuse.source_witness(root) == witness:
            try:
                py, js, _ = observe.collect(root, work)
                _acquire(result, root, spec['argv'], py, js)
            except Exception as error:
                result['observationIssue'] = check_reuse.invalidation_diagnostic(error)
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(runner, spec, evidence, **options):
    argv, root = list(spec['argv']), str(ROOT)
    if spec['label'] in UNOBSERVED or spec.get('ownedBrowser'):
        return runner(spec, evidence, **options)
    scope_script = ROOT / 'tools/qualification/eveos_publication_scope.py'
    if (spec['label'] == 'guardrails' and 'test:guardrails' in argv
            and os.environ.get('DEX_OBSERVE') != '0' and scope_script.is_file()):
        routed = {**spec, 'argv': [sys.executable, '-B', str(scope_script), '--guardrails']}
        result = runner(routed, evidence, **options)
        if result.get('status') == 'PASS':
            log_path = result.get('log')
            log_text = ''
            try:
                if log_path and (ROOT / log_path).is_file():
                    log_text = (ROOT / log_path).read_text(encoding='utf-8', errors='replace')
            except OSError:
                pass
            if 'DEX_REUSED guardrails (' in log_text:
                result.update(execution='reused', evidenceDisposition='REUSED_PASS',
                              cacheDecision='DEX per-check guardrails 100% unchanged')
            else:
                result['cacheDecision'] = 'DEX per-check guardrails (incremental parallel reuse)'
        return result
    started = time.monotonic()
    prior = check_reuse.entry(root, argv)
    carry, same, changed = check_reuse.decide(root, argv, prior=prior)
    if carry:
        return {'gate': spec['label'], 'status': 'PASS', 'exitCode': 0, 'seconds': 0,
                'category': spec.get('category'), 'resources': spec.get('resources', []),
                'dependencies': spec.get('dependsOn', []), 'execution': 'reused',
                'evidenceDisposition': 'REUSED_PASS', 'cacheDecision': 'DEX footprint unchanged',
                'log': prior.get('log'), 'previousSeconds': prior.get('seconds', 0),
                'evidenceCheckSeconds': round(time.monotonic() - started, 4)}
    witness = check_reuse.source_witness(root)
    ignored_before = check_reuse.ignored_witness(root, argv) if witness is not None else None
    work, extra = observe.observation_env(root)
    try:
        result = runner({**spec, 'observeEnvironment': extra}, evidence, **options)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    try:
        if result.get('status') in ('PASS', 'FAIL'):
            code = 0 if result['status'] == 'PASS' else 1
            if witness is None or check_reuse.source_witness(root) != witness:
                result['cacheDecision'] = 'DEX source changed or witness unavailable; no reusable pass'
                try:
                    check_reuse.mark_unstable(root, argv, code)
                except Exception as error:
                    result['cacheDecision'] += f'; prior cache invalidation failed ({check_reuse.invalidation_diagnostic(error)})'
                return result
            py, js, read = observe.collect(root, work)
            if os.environ.get('DEX_OBSERVE') != '0':
                _acquire(result, root, argv, py, js)
            if not check_reuse.record_observed(root, argv, code, observe.footprint_weights(py, js, read),
                                               ignored_before, log=result.get('log'), seconds=result.get('seconds', 0)):
                result['cacheDecision'] = 'DEX input witness or cache generation changed; candidate footprint only or superseded'
                return result
    except Exception as error:
        result['cacheDecision'] = f'DEX footprint not recorded ({check_reuse.invalidation_diagnostic(error)})'
        try:
            check_reuse.mark_unstable(root, argv, result.get('exitCode', 1))
        except Exception as invalidation_error:
            result['cacheDecision'] += f'; {check_reuse.invalidation_diagnostic(invalidation_error)}'
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result['cacheDecision'] = f"DEX footprint {int(same * 100)}% unchanged; changed: {', '.join(changed[:5])}"
    return result
