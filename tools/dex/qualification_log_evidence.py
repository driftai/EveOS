"""Add an optional sealed-log witness without promoting report assertions."""
from io import BytesIO, TextIOWrapper
from pathlib import Path
import re

from cell_review import HEX, read_bounded, sha

MARKER=re.compile(r'^(?:[A-Z][A-Z0-9_]{5,100})(?=\s|$)')
CAPTURE=re.compile(r'DEX_QUALIFICATION_CAPTURE ([a-z0-9-]{2,64}) ([0-9a-f]{64})')


def fixture_log_readback(repo, report_path, gate, policies):
    """Compare registered tokens using the runner's line grammar and log seal."""
    pin=gate.get('logSha256')
    label=gate['gate']
    if pin is None:
        return dict(state='UNSEALED_REPORT')
    if not isinstance(pin,str) or not HEX.fullmatch(pin):
        return dict(state='CONTRADICTED_LOG_SEAL')
    if report_path is None or not re.fullmatch(r'[a-z0-9][a-z0-9-]*',label):
        return dict(state='UNAVAILABLE_GATE_LOG')
    root=Path(repo).resolve()
    report=Path(report_path).absolute()
    log=report.with_name(label+'.log')
    if (report.name!='report.json' or log.parent.parent!=root/'data/runtime/smoke-results/timed-qualification'
            or not re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z',log.parent.name)
            or str(gate.get('log')).replace(chr(92),'/')!=log.relative_to(root).as_posix()):
        return dict(state='UNAVAILABLE_GATE_LOG')
    try:
        raw=read_bounded(log)
    except (OSError, RuntimeError, ValueError):
        return dict(state='UNAVAILABLE_GATE_LOG')
    if sha(raw)!=pin:
        return dict(state='CONTRADICTED_LOG_SEAL')
    registered={name:p for name,p in policies.items() if p['gate']==label}
    tokens={p['marker'] for p in registered.values()}
    collectors={name for name,p in registered.items() if p.get('collector')}
    markers,captures=set(),set()
    with TextIOWrapper(BytesIO(raw),encoding='utf-8',errors='replace') as log_lines:
        for line in log_lines:
            if (marker:=MARKER.match(line)) and marker[0] in tokens:
                markers.add(marker[0])
            if (capture:=CAPTURE.fullmatch(line.rstrip('\r\n'))) and capture[1] in collectors:
                captures.add(capture.groups())
    expected={(row['fixture'],row['sha256']) for row in gate.get('qualificationCaptures',())}
    if markers!=set(gate['qualificationObservationMarkers']) or captures!=expected:
        return dict(state='CONTRADICTED_LOG_TOKENS',logSha256=pin)
    return dict(state='MATCHED_SEALED_GATE_LOG',logSha256=pin,captures=dict(sorted(captures)))


def fixture_report_matches(reports, readbacks, name, policy):
    """Keep reported legacy contracts and exact log correspondence in separate fields."""
    label,marker=policy['gate'],policy['marker']
    result=[]
    for pin,(gates,_,profile,_) in sorted(reports.items()):
        if marker not in gates.get(label,()):
            continue
        row=dict(sha256=pin,profile=profile)
        if witness:=readbacks[pin].get(label):
            row['fixtureLogEvidence']={key:value for key,value in witness.items() if key!='captures'}
            if capture:=witness.get('captures',{}).get(name):
                row['fixtureLogEvidence']['reportedCaptureSha256']=capture
        result.append(row)
    return result



def fixture_contract_kind(matches):
    """Preserve historical release contract semantics, not unconfirmed affected credit."""
    if any(row['profile'] in ('release','verify') or (
            row['profile']=='affected' and row.get('fixtureLogEvidence',{}).get('state')=='MATCHED_SEALED_GATE_LOG')
           for row in matches):
        return 'VALIDATED_FIXTURE_CONTRACT'
    return 'REPORTED_FIXTURE_CONTRACT_ONLY'


def partition_fixture_contracts(contracts):
    confirmed,reported={},{}
    for path,rows in contracts.items():
        for row in rows:
            target=confirmed if row['evidenceKind']=='VALIDATED_FIXTURE_CONTRACT' else reported
            target.setdefault(path,[]).append(row)
    return confirmed,reported


def affected_log_comparator(repo, earlier, current):
    """Separate the log reader's Git identity from registered execution inputs."""
    from functools import cache
    from subprocess import CalledProcessError
    from snapshot import git

    path = 'tools/dex/qualification_log_evidence.py'

    @cache
    def reader(commit):
        if repo is None or not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
            return None
        try:
            raw = git(repo, 'ls-tree', '-z', commit, '--', path)
        except (OSError, CalledProcessError):
            return None
        match = re.fullmatch(rb'(100644|100755) blob ([0-9a-f]{40})\t' + re.escape(path.encode()) + rb'\0', raw)
        return dict(mode=match[1].decode(), oid=match[2].decode()) if match else None

    def evidence_basis(contract):
        reports = contract.get('qualificationReports', ())
        if any(r['profile'] in ('release', 'verify') for r in reports):
            return 'existing'
        affected = [r.get('fixtureLogEvidence', {}) for r in reports if r['profile'] == 'affected']
        if not affected:
            return 'existing'
        return 'affected' if any(w.get('state') == 'MATCHED_SEALED_GATE_LOG' and
            isinstance(w.get('logSha256'), str) and HEX.fullmatch(w['logSha256'])
            for w in affected) else 'unverified'

    def compare(prior, now):
        before, after = map(evidence_basis, (prior, now))
        if 'unverified' in (before, after):
            return 'EVIDENCE_READER_UNVERIFIED', dict(affectedLogReaderCheck='AFFECTED_LOG_READER_UNVERIFIED')
        if before != after:
            return 'DIFFERENT_EVIDENCE_BASIS', {}
        if before == 'existing':
            return 'SAME_INPUTS', {}
        old, new = (reader(getattr(view, 'commit', None)) for view in (earlier, current))
        if old is None or new is None:
            state, check = 'EVIDENCE_READER_UNVERIFIED', 'AFFECTED_LOG_READER_UNVERIFIED'
        elif old != new:
            state, check = 'CHANGED_EVIDENCE_READER', 'AFFECTED_LOG_READER_CHANGED'
        else:
            state, check = 'SAME_INPUTS', 'EXACT_AFFECTED_LOG_READER_UNCHANGED'
        return state, dict(affectedLogReaderCheck=check, priorAffectedLogReader=old, affectedLogReader=new)
    return compare
