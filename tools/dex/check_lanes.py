"""Test Vitality for checks themselves: which smokes and tests any lane still runs.

A check that no qualification gate, smoke profile or hook reaches is never run, so it rots like
dead code: its assertions drift from the code until it fails for reasons nobody sees. This reads
the lanes that exist (the qualification manifest's gates, the profile runner's profiles and the
Git hooks), follows `npm run` chains and named node/python files, and classifies every check:

  LANED            reached from a lane
  LANED_INDIRECT   exact written command already named by another lane
  FILE_REACHED_COMMAND_UNVERIFIED  same file, different or unproven invocation
  RUNNER_REFERENCE_UNVERIFIED  written references, not demonstrated invocation
  UNLANED_PASSING  runs green alone; add it to a lane or retire it if its targets are covered
  UNLANED_FAILING  rot; repair it or retire it
  UNLANED_UNRUN    no recent standalone result

Results come from an optional status TSV (script, exit code, seconds), such as a batch run.
Findings are leads for an agent, not verdicts: retiring a check needs its own review.
"""
import json, os, re, subprocess, sys
from pathlib import Path

COMMAND = 'lanes'
MANIFEST = 'tools/qualification/eveos_qualification_manifest.v3.json'
RUNNER = 'tools/smoke/eveos_profile_runner.mjs'
CHECK = re.compile(r'^(smoke|test)(:|$)')
NPM_RUN = re.compile(r'npm\s+run\s+(?:--silent\s+|-s\s+)*([A-Za-z0-9:_.\-]+)')  # hooks and workflows only
PROFILE = re.compile(r'eveos_profile_runner\.mjs[^&|;]*--profile\s+([a-z-]+)')
PREFIX = re.compile(r'--prefix\s+([^\s&|;]+)')
FILES = re.compile(r'(?:node|python3?|python)\s+(?:-B\s+|--test\s+)*((?:tools|tests)/[^\s&|;"\']+)')


def profiles(root):
    text = (Path(root) / RUNNER).read_text(encoding='utf-8')
    names = [name for _, name in re.findall(r"""^[ \t]{2}(['"]?)([a-z-]+)\1:\s*\[""", text, re.M)]
    if not names:
        raise ValueError('No recognized native smoke profiles')
    # Preserve required Windows process variables (SystemRoot is needed by
    # Node's crypto startup) without injecting observer or Node preload options.
    keys = {'PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP'}
    env = {key: value for key, value in os.environ.items() if key.upper() in keys}
    env['DEX_OBSERVE'] = '0'
    lists = {}
    for name in names:
        out = subprocess.run(['node', RUNNER, '--profile', name, '--list-scripts'], cwd=root,
                             capture_output=True, text=True, env=env)
        if out.returncode:
            raise ValueError(f'Native smoke profile {name} could not be listed (exit {out.returncode})')
        try:
            scripts = json.loads(out.stdout.strip().splitlines()[-1])
            if not isinstance(scripts, list) or not all(isinstance(script, str) for script in scripts):
                raise ValueError('Invalid profile script list')
        except (ValueError, IndexError) as exc:
            raise ValueError(f'Native smoke profile {name} returned an invalid script list') from exc
        lists[name] = scripts
    return lists


def verify_scripts(root):
    """npm scripts of the verify gate plan itself, which adds gates beyond the manifest."""
    if not (Path(root) / 'tools/qualification/eveos_timed_qualification.py').is_file():
        return set()
    out = subprocess.run([sys.executable, '-B', '-c',
                          'import json,sys; sys.path.insert(0,"tools/qualification"); '
                          'import eveos_timed_qualification as t; '
                          'print(json.dumps([g["argv"] for g in t.gate_plan("verify")[0]]))'],
                         cwd=root, capture_output=True, text=True)
    if out.returncode:
        raise ValueError(f'Native verify gate plan could not be listed (exit {out.returncode})')
    try:
        plans = json.loads(out.stdout.strip().splitlines()[-1])
        if not isinstance(plans, list) or not all(isinstance(a, list) and all(isinstance(v, str) for v in a) for a in plans):
            raise ValueError('Invalid verify plan')
    except (ValueError, IndexError) as exc:
        raise ValueError('Native verify gate plan returned an invalid list') from exc
    return {a[a.index('run') + 1:][-1] for a in plans if 'run' in a and len(a) > a.index('run') + 1}


def roots(root, scripts, lists):
    found = {'test'}
    manifest = json.loads((Path(root) / MANIFEST).read_text(encoding='utf-8'))
    found |= {g['script'] for g in manifest['gates'] if g.get('script')}
    found |= verify_scripts(root)
    for names in lists.values():  # Every declared smoke profile (fast, deep, security) is a lane.
        found |= set(names)
    for hook in (Path(root) / 'tools/hooks').glob('*'):
        if hook.is_file():
            found |= set(NPM_RUN.findall(hook.read_text(encoding='utf-8', errors='replace')))
    for workflow in (Path(root) / '.github/workflows').glob('*.y*ml'):
        found |= set(NPM_RUN.findall(workflow.read_text(encoding='utf-8', errors='replace')))
    return {name for name in found if name in scripts}


def reach(scripts, start, lists):
    """Walk npm chains with the qualification manifest's own walker; expand profile runner leaves."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'qualification'))
    from eveos_qualification_manifest import transitive_inventory
    seen, files, commands, todo = set(), set(), set(), sorted(start)
    while todo:
        name = todo.pop()
        if name in seen or name not in scripts:
            continue
        records, _ = transitive_inventory([name], scripts)
        for record in records:
            if record['kind'] == 'script':
                seen.add(record['id'])
            else:
                commands.add(record['id'].strip())
                files |= set(FILES.findall(record['id']))
                files |= {d.rstrip('/') + '/' for d in PREFIX.findall(record['id'])}
                for profile in PROFILE.findall(record['id']):
                    todo += [n for n in lists.get(profile, []) if n not in seen]
    return seen, files, commands


def covered(path, laned_files):
    return path in laned_files or any(path.startswith(d) for d in laned_files if d.endswith('/'))


def indirect(root, candidates, laned_files):
    """Find written references from laned files; they do not establish invocation."""
    names = {path: Path(path).name for path in candidates}
    patterns = [arg for name in sorted(set(names.values())) for arg in ('-e', name)]
    mentions = {path: set() for path in candidates}
    if patterns:
        out = subprocess.run(['git', 'grep', '-o', '-F', *patterns], cwd=root, capture_output=True, text=True).stdout
        by_name = {}
        for line in out.splitlines():
            where, _, word = line.partition(':')
            by_name.setdefault(word, set()).add(where)
        for path, name in names.items():
            mentions[path] = by_name.get(name, set()) - {path}
    reached, changed = set(), True
    while changed:
        changed = False
        for path in sorted(candidates - reached):
            if any(covered(f, laned_files) or f in reached for f in mentions[path]):
                reached.add(path)
                changed = True
    return reached


def results(path):
    rows = {}
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            parts = line.split('\t')
            if len(parts) >= 2 and parts[1].lstrip('-').isdigit():
                rows[parts[0]] = int(parts[1])
    return rows


def leaf_coverage(name, scripts, laned_commands):
    from eveos_qualification_manifest import transitive_inventory, ManifestError
    try:
        records, _ = transitive_inventory([name], scripts)
    except ManifestError:
        return dict(state='COMMAND_INVENTORY_UNAVAILABLE')
    leaves = [row for row in records if row['kind'] == 'command']
    unmatched = [row for row in leaves if row['id'].strip() not in laned_commands]
    missing_scripts = sorted({row['trail'][-2] for row in unmatched})
    missing_files = sorted({path for row in unmatched for path in FILES.findall(row['id'])})
    # Counts are written command matches, not observed outcomes or sequence proof.
    return dict(state='WRITTEN_COMMAND_MATCHES_ONLY', totalWrittenCommands=len(leaves),
                matchedWrittenCommands=len(leaves)-len(unmatched), unmatchedCount=len(unmatched),
                unmatchedScripts=missing_scripts, unmatchedFiles=missing_files)


def classify(root, status=None):
    scripts = json.loads((Path(root) / 'package.json').read_text(encoding='utf-8'))['scripts']
    lists = profiles(root)
    laned, laned_files, laned_commands = reach(scripts, roots(root, scripts, lists), lists)
    outcomes = results(status)
    owned = {n: set(FILES.findall(scripts[n])) for n in scripts if CHECK.match(n)}
    candidates = {f for n, files in owned.items() if n not in laned for f in files if not covered(f, laned_files)}
    via = indirect(root, candidates, laned_files)
    rows = []
    for name in sorted(owned):
        own = owned[name]
        leaves = leaf_coverage(name, scripts, laned_commands)
        if name in laned:
            state = 'LANED'
        elif scripts[name].strip() in laned_commands:
            state = 'LANED_INDIRECT'  # Exact written leaf, not just its filename.
        elif leaves.get('totalWrittenCommands') and leaves['unmatchedCount'] == 0:
            state = 'LEAF_COMMANDS_REACHED_SEQUENCE_UNVERIFIED'
        elif own and all(covered(f, laned_files) for f in own):
            state = 'FILE_REACHED_COMMAND_UNVERIFIED'
        elif own and all(covered(f, laned_files) or f in via for f in own):
            state = 'RUNNER_REFERENCE_UNVERIFIED'
        elif name not in outcomes:
            state = 'UNLANED_UNRUN'
        else:
            state = 'UNLANED_PASSING' if outcomes[name] == 0 else 'UNLANED_FAILING'
        rows.append(dict(script=name, state=state, exitCode=outcomes.get(name), files=sorted(own), leafCoverage=leaves))
    counts = {}
    for row in rows:
        counts[row['state']] = counts.get(row['state'], 0) + 1
    return dict(schema='eveos.dex.test-lanes.v1', advisory='ADVISORY_ONLY', checks=len(rows), counts=counts,
                rows=rows)


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Advisory: which smokes and tests no lane runs (rot leads)')
    cmd.add_argument('--repo', default='.')
    cmd.add_argument('--results', help='TSV of script, exit code[, seconds] from standalone runs')
    cmd.add_argument('--state', help='Only rows in this state')
    cmd.add_argument('--json', action='store_true')


def cli(args):
    data = classify(args.repo, args.results)
    if args.state:
        data['rows'] = [row for row in data['rows'] if row['state'] == args.state]
    if args.json:
        print(json.dumps(data, indent=1))
        return
    print('DEX_LANES ' + ' '.join(f'{k}={v}' for k, v in sorted(data['counts'].items())))
    for row in data['rows']:
        if args.state or row['state'] != 'LANED':
            coverage = row['leafCoverage']
            suffix = (f" ({coverage['matchedWrittenCommands']}/{coverage['totalWrittenCommands']} written commands reached)"
                      if coverage['state'] == 'WRITTEN_COMMAND_MATCHES_ONLY' else ' (command inventory unavailable)')
            print(f"{row['state']:<16} {row['script']}{suffix}")
