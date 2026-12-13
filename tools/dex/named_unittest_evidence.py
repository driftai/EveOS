"""Read a sealed outcome artifact only for the exact attested DEX command."""
from collections import Counter
import json
from pathlib import Path
import re
import stat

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


def report_named_evidence(repo, head, path, gates, witness):
    from manifest_observations import asset_audit_receipt
    from unittest_observations import guardrail_named_cases

    guard, dex = gates
    evidence = guardrail_named_cases(repo, head, path, guard)
    if audit := asset_audit_receipt(repo, head, path, guard):
        evidence['assetVersionAudit'] = audit
    if named := _named_outcomes(repo, path, dex, witness):
        evidence['namedDexOutcomes'] = named
    return evidence
