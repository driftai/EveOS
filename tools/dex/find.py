"""dex find: advisory capability discovery for agents before they write new code.

Wraps the existing find-capability search, adds direct definition matches, ranks complete
matches first, and suggests reuse, extend or create. It never gates anything. Each query and
each recorded outcome is appended to an ignored runtime log for reuse and cost metrics.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time

LOG = 'data/runtime/dex-find/uses.jsonl'
SCHEMA = 'eveos.dex.find-use.v1'
SHORT = 4
GENERIC = frozenset('handler handlers manager helper helpers util utils data value list item items state config module index main core service'.split())
LONG = 300
DEFINITION = r'(function|def|class|const|let|var)[[:space:]]+[A-Za-z0-9_$]*{term}[A-Za-z0-9_$]*'
DEX = Path(__file__).resolve().with_name('dex.py')


def arguments(sub):
    p = sub.add_parser('find', help='Advisory: what already exists for this need? Reuse, extend or create.')
    p.add_argument('query', help='Plain description, such as "debounce a resize handler"')
    p.add_argument('--repo', type=Path, help='Repository root (default: the current checkout)')
    p.add_argument('--limit', type=int, default=5)
    p.add_argument('--json', action='store_true', help='Print the summary as JSON')
    p.add_argument('--record', choices=('reuse', 'extend', 'create'), help='Log what you did after looking')
    p.add_argument('--path', help='With --record: the file you reused or extended')
    p.add_argument('--no-log', action='store_true')


def repo_root(repo):
    if repo:
        return Path(repo).resolve()
    return Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())


def search(repo, query, limit):
    out = subprocess.check_output([sys.executable, '-B', str(DEX), 'find-capability', '--repo', str(repo),
                                   '--term', query, '--limit', str(max(limit * 3, 10))], cwd=repo)
    return json.loads(out)


def definitions(repo, terms, limit=8):
    found, seen = [], set()
    for term in terms:
        if len(term) < SHORT or term.lower() in GENERIC or not re.fullmatch(r'[A-Za-z0-9_]+', term):
            continue
        run = subprocess.run(['git', '-C', str(repo), 'grep', '-nIiE', '--max-count=1',
                              DEFINITION.format(term=term), '--', '.', ':!*.min.js'],
                             capture_output=True, text=True)
        for line in run.stdout.splitlines():
            path, number, text = line.split(':', 2)
            if path not in seen and len(text) <= LONG:
                seen.add(path)
                found.append(dict(path=path, line=int(number), text=text.strip()[:100]))
    return found[:limit]


def summarize(result, defs, limit):
    terms = result.get('terms') or []
    ordered = sorted(enumerate(result.get('results', [])), key=lambda pair: (len(pair[1].get('missingTerms', terms)), pair[0]))
    rows = []
    for _, item in ordered[:limit]:
        missing = item.get('missingTerms', terms)
        hint = 'reuse' if not missing else 'extend' if len(missing) < max(len(terms), 1) else 'related'
        counts = item.get('counts', {})
        rows.append(dict(path=item['path'], hint=hint, role=item.get('responsibility'), missing=missing,
                         consumers=counts.get('consumers', 0), tests=counts.get('tests', 0)))
    hints = {row['hint'] for row in rows}
    verdict = 'REUSE' if 'reuse' in hints else 'EXTEND' if 'extend' in hints or defs else 'CREATE'
    return dict(commit=result.get('commit'), terms=terms, verdict=verdict, rows=rows, definitions=defs)


def log(repo, record):
    target = Path(repo) / LOG
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(dict(schema=SCHEMA, at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                                         **record), sort_keys=True) + '\n')
    except OSError:
        pass


def render(query, summary):
    lines = [f'dex find: "{query}" at {str(summary["commit"])[:8]} (advisory, never a gate)']
    for number, row in enumerate(summary['rows'], 1):
        detail = f'{row["role"]}, {row["consumers"]} consumers, {row["tests"]} tests'
        lines.append(f'{number}. {row["hint"]:<7} {row["path"]}  ({detail})')
        if row['missing']:
            lines.append(f'           missing: {", ".join(row["missing"])}')
    if summary['definitions']:
        lines.append('Definitions named like your words:')
        lines += [f'   {d["path"]}:{d["line"]}  {d["text"]}' for d in summary['definitions']]
    advice = dict(REUSE='Reuse the top match if it fits.', EXTEND='Extend the closest match before writing new code.',
                  CREATE='Nothing close found. Creating new code is reasonable.')
    lines.append(f'Suggestion: {summary["verdict"]}. {advice[summary["verdict"]]}')
    lines.append(f'Afterwards: dex find "{query}" --record reuse|extend|create [--path FILE]')
    return '\n'.join(lines)


def cli(args):
    repo = repo_root(args.repo)
    if args.record:
        if not args.no_log:
            log(repo, dict(kind='outcome', query=args.query, outcome=args.record, path=args.path))
        print(f'DEX_FIND_RECORDED {args.record} {args.path or ""}'.rstrip())
        return
    started = time.monotonic()
    result = search(repo, args.query, args.limit)
    summary = summarize(result, definitions(repo, result.get('terms') or []), args.limit)
    if not args.no_log:
        log(repo, dict(kind='query', query=args.query, head=summary['commit'], verdict=summary['verdict'],
                       seconds=round(time.monotonic() - started, 2), top=[row['path'] for row in summary['rows']]))
    print(json.dumps(summary, sort_keys=True) if args.json else render(args.query, summary))
