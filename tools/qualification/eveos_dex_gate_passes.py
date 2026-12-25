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


def run(runner, spec, evidence, **options):
    argv, root = list(spec['argv']), str(ROOT)
    if spec['label'] in UNOBSERVED or spec.get('ownedBrowser'):
        return runner(spec, evidence, **options)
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
    result = runner({**spec, 'observeEnvironment': extra}, evidence, **options)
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
