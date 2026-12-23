"""Probabilistic Dead Code freshness: an ESTIMATE beside the proven reading, never a verdict.

The proven reading in freshness.py stays exact and rare. This estimate weights every statement
site by the best evidence it has, and says how much of the file rests on direct evidence (evidenceLevel, which is coverage,
not a calibrated confidence):

- proven useful (ran, and a smoke fails when its effect is removed): WEIGHTS['useful']
- proven dead (directly unreachable): WEIGHTS['dead']
- observed execution but not proven useful: WEIGHTS['observed']
- no direct evidence: the file prior, from how other tracked files reference it, lowered
  for Python files by the share of top-level definitions nothing else names.

The weights are calibratable priors, not measurements. Whenever a file also has a proven
reading, the estimate's error against it is reported so the priors can be tuned.
"""
import posixpath
import re
from collections import defaultdict
from pathlib import PurePosixPath
from classification import test_helper_candidate

WEIGHTS = dict(useful=1.0, dead=0.0, observed=0.9)
PRIORS = dict(referenced=0.75, template=0.6, manual_tool=0.55, compat_alias=0.6, unwired_test=0.5, unreferenced=0.2)
# Calibrated 2026-12-20 on 20 hand-labelled files: runnable tests no lane names and copy-out
# templates were scored dead. An unwired test is alive but orphaned (Test Vitality, NEEDS_ACTION).
TEMPLATE_MARKERS = ('.example.', '.template.', '.sample.')
# Calibration round 2 (15 low estimates): operator tools run by hand (diagnostics, generators,
# recovery checks) were scored dead. A written standalone entry point or scripts directory
# outside legacy supports the existing manual-tool prior, as does a recognized written invocation.
# Mere documentation mentions supply maintenance context, not a manual-tool prior.
TOOL_ROOTS = ('tools/', 'scripts/')
# Round 3 (Dots Nova wiring the 80 lane-less tests): a helper inside a test folder is not a
# test, and a runner (run-all.mjs) or anything kept in a scripts/ folder is run by hand.
RUNNER_NAME = re.compile(r'^(run[-_]|.*runner)', re.I)
# A file named by a written test route counts as referenced, not necessarily executed.
UNUSED_PENALTY = 0.5
# Evidence coverage, not confidence: how much of the estimate rests on direct site evidence.
# A calibrated confidence needs proven readings to compare against; see calibration.
EVIDENCE = ((50.0, 'STRONG'), (10.0, 'PARTIAL'), (0.0, 'THIN'))


def band(percent):
    return ('FULLY_FRESH' if percent >= 100 else 'MAINTAINABLE' if percent >= 55 else
            'NEEDS_ACTION' if percent >= 50 else 'RISK' if percent > 20 else 'PRACTICALLY_DEAD')


def documented_invocations(snap, paths, manual):
    """Written command/runner candidates, not proof that an operator uses the cell."""
    from documentation_observations import PYTHON_COMMAND
    from markdown_fragments import document_lines

    selected, found = set(paths), defaultdict(set)
    docs = {doc for path in selected for doc in snap.referrers.get(path, ())
            if PurePosixPath(doc).suffix.lower() in ('.md', '.rst', '.txt')}
    for path in selected:
        found[path].update(lane.partition(':')[2] for lane in manual.get(path, ()))
    # Parse each candidate document once; reuse the existing bounded Python command syntax.
    for doc in sorted(docs):
        for _, line in document_lines(snap.text.get(doc, '').splitlines(), command_examples=True):
            if '<!--' in line:
                continue
            for span in [line.strip(), *re.findall(r'(?<![\\\x60])\x60([^\x60]+)\x60(?!\x60)', line)]:
                if not (match := PYTHON_COMMAND.fullmatch(span)) or any(
                        token in span for token in ('&&', '||', ';', '|', '\x00')):
                    continue
                literal = match['path']
                # Nested tool guides use document-relative commands just as documented lanes do.
                candidates = {literal, posixpath.normpath(posixpath.join(posixpath.dirname(doc), literal))}
                targets = candidates & snap.by_path.keys()
                if len(targets) == 1 and (path := next(iter(targets))) in selected:
                    found[path].add(doc)
    return {path: sorted(documents) for path, documents in found.items()}


def prior(reference, evidence, path='', category=''):
    reference = reference or {}
    lane_state = reference.get('testRunner', {}).get('state')
    documented = bool(reference.get('documentedInvocationDocuments'))
    if not reference.get('laneCovered') and reference.get('referencingFiles', 0) - reference.get('documentationFiles', 0) <= 0:
        if any(marker in path.rsplit('/', 1)[-1] for marker in TEMPLATE_MARKERS):
            return PRIORS['template'], 'template'
        if reference.get('reexportOnly'):
            return PRIORS['compat_alias'], 'compatibility-alias'
        name = path.rsplit('/', 1)[-1]
        stem = name.rsplit('.', 1)[0]
        legacy = '/legacy/' in '/' + path
        helper = test_helper_candidate(path)
        if category == 'test-candidate' and RUNNER_NAME.match(stem) and not legacy:
            return PRIORS['manual_tool'], 'manual-runner'
        if category == 'test-candidate' and not helper:
            basis = {'UNKNOWN': 'test-lane-unverified',
                     'MANUAL_ONLY': 'documented-manual-test' if documented else 'test-lane-unverified'}.get(
                lane_state, 'test-without-registered-lane')
            return PRIORS['unwired_test'], basis
        in_tools = path.startswith(TOOL_ROOTS) or '/scripts/' in path or '/tools/' in path
        script_dir = path.startswith('scripts/') or '/scripts/' in path
        if in_tools and not legacy and not helper and (script_dir or reference.get('entryPoint') or documented):
            return PRIORS['manual_tool'], 'manual-tool'
    code_refs = reference.get('referencingFiles', 0) - reference.get('documentationFiles', 0)
    if reference.get('laneCovered'):
        code_refs = max(code_refs, 1)
    # A review or usage example is not an independent consumer. Keep the existing
    # unreferenced prior; expose the written invocation separately as a role candidate.
    base = PRIORS['referenced'] if code_refs > 0 else PRIORS['unreferenced']
    defined, unused = evidence.get('topLevelDefinitions') or 0, evidence.get('unusedCandidateCount') or 0
    if defined and unused:
        base *= 1 - UNUSED_PENALTY * min(unused, defined) / defined
    if reference.get('laneCovered'):
        return base, 'written-test-route-candidate'
    if category == 'test-candidate' and code_refs > 0 and lane_state in ('UNKNOWN', 'MANUAL_ONLY'):
        return base, 'referenced-test-lane-unverified'
    return base, ('referenced' if code_refs > 0 else 'documentation-invocation-only' if documented else
                  'documentation-mention-only' if reference.get('documentationFiles', 0) else 'unreferenced')


def estimate(row, reference):
    sites = row['sites']
    useful, dead = row['useful'], row['dead']
    # A runtime hit on a statically unreachable site is unresolved evidence.
    observed = max(row['observed'] - useful - len(row.get('conflicts', ())), 0)
    unknown = max(sites - useful - dead - observed, 0)
    base, basis = prior(reference, row.get('evidence', {}), row.get('path', ''), row.get('category', ''))
    alive = useful * WEIGHTS['useful'] + dead * WEIGHTS['dead'] + observed * WEIGHTS['observed'] + unknown * base
    percent = round(alive * 100 / sites, 2)
    direct = round((useful + dead + observed) * 100 / sites, 2)
    result = dict(kind='ESTIMATE', percent=percent, band=band(percent), directShare=direct,
                  evidenceLevel=next(label for floor, label in EVIDENCE if direct >= floor), prior=round(base, 4),
                  priorBasis=basis)
    if row.get('exact') is not None:
        result['errorVsExact'] = round(percent - row['exact'], 2)
    return result


def annotate(rows, references):
    """Add an estimate to every row with statement sites; return the summary for the report."""
    distribution, levels, errors = {}, {}, []
    resolved, prior_error = 0, 0.0
    for row in rows:
        if not row['sites']:
            continue
        row['estimate'] = estimate(row, references.get(row['path']))
        distribution[row['estimate']['band']] = distribution.get(row['estimate']['band'], 0) + 1
        levels[row['estimate']['evidenceLevel']] = levels.get(row['estimate']['evidenceLevel'], 0) + 1
        # Score the prior without feeding it the direct answers being checked.
        base = row['estimate']['prior']
        resolved += row['useful'] + row['dead']
        prior_error += (1 - base) * row['useful'] + base * row['dead']
        if 'errorVsExact' in row['estimate']:
            errors.append(abs(row['estimate']['errorVsExact']))
    return dict(kind='ESTIMATE', weights=WEIGHTS, priors=PRIORS, distribution=distribution, evidenceLevel=levels,
                priorCalibration=dict(resolvedSites=resolved,
                                      meanAbsoluteError=round(100 * prior_error / resolved, 2) if resolved else None),
                calibration=dict(provenReadings=len(errors),
                                 meanAbsoluteError=round(sum(errors) / len(errors), 2) if errors else None))
