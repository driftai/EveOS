"""Normalize independent captures and bind observations to exact Git source bytes."""

from heapq import heappop, heappush
import hashlib
from pathlib import Path


def positive_ranges(spans):
    """The narrowest active V8 range wins within a capture, not across captures."""
    ordered = sorted((start, end, count) for start, end, count in spans if start < end)
    if len(ordered) <= 1:
        return [row for row in ordered if row[2] > 0]
    edges = sorted({edge for start, end, _ in ordered for edge in (start, end)})
    active, result, i = [], [], 0
    for at, after in zip(edges, edges[1:]):
        while i < len(ordered) and ordered[i][0] <= at:
            start, end, count = ordered[i]
            heappush(active, (end - start, -count, end))
            i += 1
        while active and active[0][2] <= at:
            heappop(active)
        if active and active[0][1] < 0:
            result.append((at, after, -active[0][1]))
    return result


def source_matches_observation(root, snap, path, js):
    """Reject changed bytes; translate V8 offsets only for exact CRLF-equivalent source."""
    try:
        raw = (Path(root) / path).read_bytes()
    except OSError:
        return False
    matches = lambda data: hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() == snap.by_path[path].oid
    if matches(raw):
        return True
    normalized = raw.replace(b'\r\n', b'\n')
    if not matches(normalized):
        return False
    if path in js:
        from runtime_statement_evidence import convert_ranges
        translated = convert_ranges([(c, s, e) for s, e, c in js[path]],
                                    raw.decode('utf-8-sig'), normalized.decode('utf-8-sig'))
        js[path] = [(s, e, c) for c, s, e in translated]
    return True
