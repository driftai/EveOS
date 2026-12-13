"""Read a sealed outcome artifact only for the exact attested DEX command."""
from collections import Counter
import json
from pathlib import Path
import re
import stat
from subprocess import CalledProcessError

from cell_review import HEX, read_bounded, sha, unique_fields
from unittest_observations import sealed_unittest_summary
from runtime_python_trace import test_population

ARGV = ['python', '-B', '-m', 'tools.qualification.eveos_named_unittest',
        'discover', '-s', 'tools/dex', '-q']
ARTIFACT = 'dex-named-unittest-outcomes.json'
SCHEMA = 'eveos.dex.named-unittest-outcomes.v2'
LIMIT = 1024 * 1024


def _named_outcomes(repo, path, gate, witness):
    if (witness.get('logicalArgv') != ARGV or witness.get('selectionAttestation') != 'VERIFIED_AFFECTED_SELECTION'
            or gate.get('gate') != 'dex-contracts' or gate.get('status') != 'PASS'
            or gate.get('execution') != 'executed' or type(gate.get('exitCode')) is not int or gate['exitCode'] != 0):
        return None
    seal = gate.get('namedUnittestOutcomes')
    if (not isinstance(seal, dict) or set(seal) != {'name', 'bytes', 'sha256'}
            or seal['name'] != ARTIFACT or type(seal['bytes']) is not int or not 0 < seal['bytes'] <= LIMIT
            or not isinstance(seal['sha256'], str) or not HEX.fullmatch(seal['sha256'])):
        return None
    path = Path(path).absolute()
    parent = path.parent
    root = Path(repo).resolve()
    if (path.name != 'report.json' or parent.parent != root / 'data/runtime/smoke-results/timed-qualification'
            or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z', parent.name)
            or (parent / 'dex-contracts.log').relative_to(root).as_posix() != str(gate.get('log')).replace('\\', '/')):
        return None
    artifact = parent / 'dex-contracts.child-reports' / ARTIFACT
    try:
        meta = artifact.lstat()
        if (artifact.resolve(strict=True) != artifact or not stat.S_ISREG(meta.st_mode)
                or getattr(meta, 'st_file_attributes', 0) & 0x400 or meta.st_size != seal['bytes']):
            return None
        with artifact.open('rb') as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) != seal['bytes'] or sha(raw) != seal['sha256']:
            return None
        obj = json.loads(raw, object_pairs_hook=unique_fields)
        if (not isinstance(obj, dict) or set(obj) != {'schema', 'logicalArgv', 'testsRun', 'outcomes'}
                or obj['schema'] != SCHEMA or obj['logicalArgv'] != ARGV
                or not isinstance(obj['outcomes'], dict)):
            return None
        names = test_population(list(obj['outcomes']), obj['testsRun'])
        if not all(obj['outcomes'][name] in ('PASS', 'SKIPPED', 'EXPECTED_FAILURE') for name in names):
            return None
        log = read_bounded(parent / 'dex-contracts.log')
        if sha(log) != gate.get('logSha256'):
            return None
        counts = Counter(obj['outcomes'].values())
        if sealed_unittest_summary(log) != (obj['testsRun'], counts['SKIPPED'], counts['EXPECTED_FAILURE']):
            return None
    except (OSError, RecursionError, RuntimeError, TypeError, ValueError):
        return None
    return dict(scope='SEALED_NAMED_DEX_OUTCOMES', artifactSha256=seal['sha256'],
                testsRun=obj['testsRun'], outcomes=obj['outcomes'],
                assertionSensitivity=False, statementCoverage=False, wholeClauseCarried=False)


def _written_name_correspondence(repo, head, named):
    """Join written assertion candidates to sealed names, not executed source locations."""
    from cell_review import canonical
    from relationships import explicit_unittest_methods
    from snapshot import blob_prefixes, snapshot

    outcomes = named['outcomes']
    targets = {}
    for name in outcomes:
        if match := re.fullmatch(r'(test_[A-Za-z0-9_]+)\.([A-Za-z_][A-Za-z0-9_]*)\.(test[A-Za-z0-9_]*)', name):
            module, cls, method = match.groups()
            targets.setdefault(f'tools/dex/{module}.py', {})[(cls,method)] = name
    if not targets or len(targets)>128:
        return None
    _, _, entries = snapshot(repo,head)
    supported = [e for e in entries if e.path in targets and e.mode in ('100644','100755')]
    sources = blob_prefixes(repo,supported,limit=256*1024,prefix_lines=None)
    files, matched = [], 0
    for entry in supported:
        lines, _ = sources.get(entry.oid,(None,None))
        if lines is None:
            continue
        methods = explicit_unittest_methods('\n'.join(lines))
        multiplicity = Counter((cls,method) for cls,method,_ in methods)
        rows = [(name,line,outcomes[name]) for cls,method,line in methods if multiplicity[cls,method]==1
                and (name:=targets[entry.path].get((cls,method)))]
        if not rows:
            continue
        matched += len(rows)
        files.append(dict(path=entry.path,revision=entry.oid,mode=entry.mode,
                          matchedCases=len(rows),outcomes=dict(Counter(outcome for _,_,outcome in rows)),
                          nameLineOutcomeSha256=sha(canonical(rows))))
    return dict(scope='SEALED_NAMES_MATCH_WRITTEN_ASSERTIONS', artifactSha256=named['artifactSha256'],
                totalNames=len(outcomes),matchedNames=matched,unmatchedNames=len(outcomes)-matched,
                files=files,sourceExecutionAttested=False,assertionSensitivity=False,wholeClauseCarried=False)


def report_named_evidence(repo, head, path, gates, witness):
    from manifest_observations import asset_audit_receipt
    from unittest_observations import guardrail_named_cases

    guard, dex = gates
    evidence = guardrail_named_cases(repo, head, path, guard)
    if audit := asset_audit_receipt(repo, head, path, guard):
        evidence['assetVersionAudit'] = audit
    if named := _named_outcomes(repo, path, dex, witness):
        evidence['namedDexOutcomes'] = named
        try:
            written = _written_name_correspondence(repo,head,named)
        except (CalledProcessError, OSError, ValueError, RuntimeError):
            written = None  # Optional correspondence must not remove a valid sealed outcome.
        if written is not None:
            evidence['writtenNamedCaseCorrespondence'] = written
    return evidence
