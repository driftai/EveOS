"""Verify gates carry a last pass while nothing they executed or read has changed (DEX footprints).

Each verify gate runs with DEX observation switched on, so its footprint (every repository file it
executed or read, by content hash, plus npm script bodies and runtime versions) is recorded under
its argv. Next time, a gate whose last result was a pass and whose footprint is unchanged returns
a reused PASS without running. A carried verify is never release eligible: `npm run verify -- --fresh`
or DEX_FULL=1 is the full recheck that runs every gate and refreshes every footprint.
"""
import json, os, shutil, sys, time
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


# Only direct, reviewed Node VM contracts are eligible inside an affected deep gate.
# Browser, service, integration, security and unknown commands always execute.
DEEP_VM = frozenset(('node', f'tools/smoke/{name}_smoke.js') for name in """
    api_cache_manager api_cache_ttl api_knowledge_grouping api_search_stale_results
    audioflix_backup_guard audioflix_settings_backup audioflix_group_hierarchy audioflix_bulk_manager
    audioflix_decode_cache audioflix_group_path_summary audioflix_scope_links audioflix_stream_scheduler audioflix_wpl
    audioflix_hotkey_lifecycle audioflix_hotkey_durability audioflix_localize_scale
    gemini_context_data_stream gemini_context_model_budget_matrix gemini_mode2_relay gemini_mode2_text_input
    gemini_reconnect_memory_gate gemini_reconnect_persistence gemini_model_registry gemini_usage_telemetry
    gemini_session_resumption gemini_instruction_state gemini_live_model_fallback
    nebula_folder_backup_links nebula_folder_import_entity_links card_prefix_category_order
    context_menu_nebula_links edit_history_scoped nebula_json_link nexus_cache_aggregator_pool
    nexus_orphan_banner_report_shape quick_pins_live_first_context sidebar_deep_group_promotion
    unidex_identifier_folder_reveal wiki_fandom_cache_richness
""".split())


def _deep_command(spec):
    if (spec['label'] != 'deep' or spec.get('category') != 'integration'
            or spec['argv'] != ['node', 'tools/smoke/eveos_profile_runner.mjs', '--profile', 'deep', '--scoped']
            or spec.get('ownedBrowser') or spec.get('observeEnvironment')
            or os.environ.get('DEX_OBSERVE') == '0'
            or any(os.environ.get(k) == '1' for k in ('EVEOS_REQUIRE_FRESH_SMOKES', 'EVEOS_SERIAL_PROFILE',
                                                      'EVEOS_PUSH_FULL_GUARDRAILS', 'DEX_FULL'))
            or any(os.environ.get(k) for k in ('NODE_OPTIONS', 'NODE_PATH', 'NODE_V8_COVERAGE',
                                               'DEX_OBSERVE_ROOT', 'EVEOS_DEX_CAPTURE_DIR'))):
        return None
    from eveos_affected_selection import _profile_scripts
    scripts = _profile_scripts(spec['argv'])
    scope = ROOT / 'tools/qualification/eveos_publication_scope.py'
    if (scope.is_file() and isinstance(scripts, list) and scripts[:1] == ['test:guardrails']
            and all(isinstance(name, str) and name.startswith('smoke:') for name in scripts[1:])):
        return [sys.executable, '-B', str(scope), '--affected-deep', '--scripts', *scripts]


def start_deep(root, scripts, commands, rows, expand, run_guards):
    """Complete the mandatory guardrail barrier before scheduling independent leaves."""
    guards = expand(['test:guardrails'])
    if scripts[:1] != ['test:guardrails'] or not guards or commands[:len(guards)] != guards:
        raise ValueError('Missing leading deep guardrails')
    started = time.monotonic()
    rc = run_guards(['test:guardrails'], fresh=True)
    rows.append(dict(id='test:guardrails', seconds=round(time.monotonic()-started, 3), exitCode=rc, execution='executed'))
    if rc:
        publish_deep_timing(root, rows)
    return rc, commands[len(guards):]


def record_deep_leaf(root, rows, label, argv, started, code):
    if code and tuple(argv) in DEEP_VM:
        # A failed batch does not persist its observations. Invalidate any older success now.
        try:
            check_reuse.mark_unstable(root, argv, code)
        except Exception as error:
            print('DEX_INVALIDATION_WARNING', label, check_reuse.invalidation_diagnostic(error), file=sys.stderr)
    rows.append(dict(id=label, seconds=round(time.monotonic()-started, 3), exitCode=code, execution='executed'))


def publish_deep_timing(root, rows):
    """Preserve per-command dispositions in the timed gate's owned child report."""
    from uuid import uuid4
    directory = os.environ.get('EVEOS_TIMED_CHILD_REPORT_DIR')
    if not directory:
        return
    target = Path(directory).absolute()
    if not target.is_relative_to(root) or target.resolve() != target:
        raise ValueError('unowned deep timing directory')
    target.mkdir(parents=True, exist_ok=True)
    report = dict(schema='eveos.quiet-child-suite.v1', name='smoke-profile-deep',
                  ok=all(item['exitCode'] == 0 for item in rows), results=sorted(rows, key=lambda r: r['id']),
                  totalSeconds=round(sum(item['seconds'] for item in rows), 3))
    with (target / f'smoke-profile-deep-{uuid4()}.json').open('x', encoding='utf-8') as out:
        json.dump(report, out)


def affected(runner, spec, evidence, **options):
    """Only ordinary affected CLI runs reach this adapter. Never carry the deep gate itself."""
    command = _deep_command(spec)
    if command:
        # The batch owns per-leaf freshness. Explicit fresh, capture and owned fast runs stay native.
        result = runner({**spec, 'argv': command}, evidence, **{**options, 'fresh_nested': False})
        result['cacheDecision'] = 'Fresh deep gate with per-command DEX decisions in nestedReports'
        return result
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
