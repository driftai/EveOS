"""Revision-bound statement units and one-sided findings for a review queue."""
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys

from awareness import LIMIT, read_reason
from cell_review import canonical, require, sha
from classification import classify
from flow_evidence import bounded, empty, python_sites
from js_measurement import EXTENSIONS, PARSER_SHA, decode_bound_response
from snapshot import batch_blobs


SCHEMA = 'eveos.dex.review-statement-units.v1'
MAX_UNITS = 4096
SENSOR = Path(__file__).with_name('flow_sensor.cjs')
ANALYZER_FILES = ('review_pack.py', 'review_pack_measurement.py', 'flow_evidence.py',
                  'flow_sensor.cjs', 'js_measurement.py', 'awareness.py', 'classification.py',
                  'cell_review.py', 'snapshot.py')


def analyzer_hash(data):
    return sha(data.replace(b'\r\n', b'\n'))


class StatementUnits:
    def __init__(self, parser):
        self.parser = parser.resolve()
        require(sha(self.parser.read_bytes()) == PARSER_SHA, 'Parser hash mismatch')
        self.env = {key: value for key, value in os.environ.items()
                    if key.upper() not in ('NODE_OPTIONS', 'NODE_PATH')}
        self.identity = dict(schema=SCHEMA, parserSha256=PARSER_SHA, maxUnitsPerCell=MAX_UNITS,
                             analyzerLineEndings='LF',
                             python=list(sys.version_info[:3]),
                             node=subprocess.check_output(['node', '--version'], env=self.env, timeout=10).decode('ascii').strip(),
                             analyzers={name: analyzer_hash(SENSOR.with_name(name).read_bytes()) for name in ANALYZER_FILES})
        self.jobs = []
        self.results = {}

    def add(self, entry, raw):
        extension = PurePosixPath(entry.path).suffix.lower()
        if extension not in EXTENSIONS | {'.py'}:
            self.results[entry.path] = self._report(None, empty('NOT_APPLICABLE'), 'unsupported-language')
            return
        language = 'python' if extension == '.py' else 'javascript'
        reason = read_reason(entry, {'category': classify(entry)[1]})
        if reason or raw is None:
            self.results[entry.path] = self._report(language, empty('NOT_MEASURED'), reason or 'source-unavailable')
            return
        try:
            if b'\0' in raw:
                raise UnicodeError('Binary blob')
            source = raw.decode('utf-8-sig')
        except UnicodeError:
            self.results[entry.path] = self._report(language, empty('NOT_MEASURED'), 'nontext')
            return
        if language == 'python':
            self.results[entry.path] = self._report(language, python_sites(source, include_units=True))
        else:
            self.jobs.append((entry.path, dict(source=source, extension=extension, includeUnits=True,
                                               boundSourcePath=entry.path)))

    def finish(self):
        if self.jobs:
            requests = [canonical(request) for _, request in self.jobs]
            result = subprocess.run(['node', str(SENSOR), str(self.parser), PARSER_SHA], check=True,
                                    input=b''.join(requests),
                                    capture_output=True, env=self.env, timeout=60)
            lines = result.stdout.splitlines()
            require(len(lines) == len(requests), 'Statement sensor output count mismatch')
            reports = {}
            for (path, _), request, line in zip(self.jobs, requests, lines):
                row = decode_bound_response(request, line, 'Statement sensor output binding mismatch: '+path)
                reports[path] = self._report('javascript', row)
            self.results.update(reports)
        return self.results

    @staticmethod
    def _report(language, result, limitation=None):
        flow = bounded(result)
        units = result.get('units', [])
        require(len(units) == flow['sites'], 'Statement inventory count mismatch')
        if len(units) > MAX_UNITS:
            return StatementUnits._report(language, empty('NOT_MEASURED'), 'statement-unit-budget')
        index = {canonical({key:value for key,value in unit.items() if key!='entryExpression'}): ordinal
                 for ordinal, unit in enumerate(units, 1)}
        require(len(index) == len(units), 'Duplicate statement coordinates')
        unreachable = set()
        for witness in flow['witnesses']:
            unit = {key: value for key, value in witness.items() if key not in ('terminatorLine', 'terminatorKind')}
            require(canonical(unit) in index, 'Statement witness outside inventory')
            unreachable.add(index[canonical(unit)])
        require(len(unreachable) == flow['provenUnreachableSites'], 'Duplicate statement witness')
        coordinates = {'python':'utf-8-byte-columns', 'javascript':'utf-16-code-unit-offsets'}
        return dict(scope=flow['scope'], state=flow['state'], language=language, limitation=limitation,
                    coordinates=coordinates.get(language), sourceEncoding='utf-8-sig' if language else None,
                    wholeClauseDenominatorVerified=False, sites=flow['sites'],
                    units=[dict(ordinal=ordinal, **unit, observation='DIRECTLY_UNREACHABLE' if ordinal in unreachable else 'UNRESOLVED')
                           for ordinal, unit in enumerate(units, 1)],
                    provenUnreachableSites=flow['provenUnreachableSites'], unknownSites=flow['unknownSites'],
                    witnesses=flow['witnesses'])


def measure_review_scopes(repo, entries, ledger, scope, parser):
    """Recompute requested units from the pinned Git tree, never from the working copy."""
    scoped = {row['id'] for row in scope['scopes'] if row.get('basis') is not None}
    if not scoped:
        return {}
    require(parser is not None, 'A pinned flow parser is required for source-derived scope')
    analyzer = StatementUnits(parser)
    by_path = {entry.path: entry for entry in entries}
    pinned = {}
    for name in analyzer.identity['analyzers']:
        entry = by_path.get('tools/dex/'+name)
        require(entry is not None and entry.mode == '100644' and entry.kind == 'blob'
                and entry.size is not None, 'Statement analyzer does not match reviewed tree: '+name)
        pinned[name] = entry
    digests = batch_blobs(repo, pinned.values(), max(entry.size for entry in pinned.values()),
                          lambda _entry, raw: analyzer_hash(raw))
    for name, entry in pinned.items():
        require(digests.get(entry.oid) == analyzer.identity['analyzers'][name],
                'Statement analyzer does not match reviewed tree: '+name)
    paths = {record['id']: record['path'] for record in ledger['records'] if record['state'] == 'active'}
    require(scoped <= paths.keys(), 'Source-derived scope includes foreign identity')
    require(len(scoped) <= 64, 'Source-derived scope verification is bounded to 64 cells per review')
    eligible = {}
    for cid in sorted(scoped):
        entry = by_path[paths[cid]]
        if read_reason(entry, {'category': classify(entry)[1]}):
            analyzer.add(entry, None)
        else:
            eligible.setdefault(entry.oid, []).append(entry)

    def bind(first, raw):
        for entry in eligible[first.oid]:
            require(len(raw) == entry.size, 'Scope source object size mismatch')
            analyzer.add(entry, raw)

    if eligible:
        visited = batch_blobs(repo, (group[0] for group in eligible.values()), LIMIT, bind)
        require(visited.keys() == eligible.keys(), 'Scope source object size mismatch')
    results = analyzer.finish()
    fingerprint = sha(canonical(analyzer.identity))
    return {cid: dict(analyzerSha256=fingerprint, measurement=results[paths[cid]]) for cid in scoped}
