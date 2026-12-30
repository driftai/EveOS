"""Find and refresh exact source pins that a change made stale.

DEX and qualification code pin reviewed sources by Git blob id or SHA-256.
Editing a pinned file silently degrades that evidence or fails a test until
someone finds and updates the literal. This tool does that lookup:

  python -B tools/dex/repin.py              # staged changes vs HEAD (report)
  python -B tools/dex/repin.py --worktree   # unstaged edits vs HEAD
  python -B tools/dex/repin.py --from A --to B
  python -B tools/dex/repin.py --write      # replace stale literals in place
  python -B tools/dex/repin.py --stage      # pre-commit: refresh staged pins and stage them

Only a quoted literal equal to the previous blob id or SHA-256 of a file that
changed is reported, and only when the pinning file does not already name the
new value (a kept old value next to the new one is treated as history). Pins of
unchanged files are left alone. --write edits the working tree only; review and stage the diff.
--write and --stage follow chains: a refreshed pin file that is itself pinned elsewhere is
refreshed too, until nothing is stale. --stage edits the index (and the working tree when it
matches the index), so the commit carries current pins and a later pull needs no repeat work.
A file with unstaged edits is never restaged; it is reported instead.
Refreshing a hash is not requalification. A pin file whose pins vouch for reviewed behavior
(EVIDENCE: *_evidence, *_observations, *_audit, review policy, qualification manifest) is
refreshed automatically only when every DEX test that imports it passes on the refreshed pins;
otherwise the automatic staged chain is rolled back to its exact prior index and working bytes. Recorded
qualification runs stay bound to their own commit and tree, so a refresh never revives one.
Some files bind historical reviewed generations or assertion inputs, including the catalog,
asset audit, Markdown reference and qualification manifest readers. Their existing pins
cannot be replaced by a literal swap: HELD summarises them without rewriting history. Frozen historical tuples are also never rewritten: they describe a
reviewed old snapshot, not the current source. Ordinary reports identify them;
quiet and check modes do not treat them as pending updates.
"""
import argparse, hashlib, os, re, subprocess, sys
from pathlib import Path

SCAN = ('*.py', '*.js', '*.cjs', '*.mjs', '*.json')
# Mixed historical/current evidence owners require a new reviewed generation, never a literal swap.
HELD = ('tools/dex/catalog_observations.py', 'tools/dex/test_fixture_catalog_generations.py',
        'tools/dex/current_asset_audit.py', 'tools/dex/manifest_observations.py',
        'tools/dex/markdown_reference_evidence.py', 'tools/dex/qualification_log_evidence.py', 'tools/dex/test_qualification_event_bus.py',
        'tools/qualification/eveos_qualification_manifest.py')
# Exact reviewed loader tuples must survive later manifest changes verbatim.
FROZEN = ('tools/dex/advisory_loader_routes.py',)
EVIDENCE = re.compile(r'(_evidence|_observations|_audit|review_policy|qualification_manifest)\.py$')
HEX = re.compile(r"(['\"])([0-9a-f]{64}|[0-9a-f]{40})\1")


def git(root, *args, data=None):
    return subprocess.run(['git', *args], cwd=root, input=data, capture_output=True, check=True).stdout


def revision_bytes(root, rev, path):
    """Bytes of path at rev; rev ':' is the index and None the working tree."""
    try:
        if rev is None:
            raw = (Path(root) / path).read_bytes()
            # Verify Git's clean-filter result before using working-tree bytes as a pin.
            oid = git(root, 'hash-object', '--path='+path, '--stdin', data=raw).decode().strip()
            return next((data for data in (raw, raw.replace(b'\r\n', b'\n')) if blob_id(data)==oid), None)
        return git(root, 'show', f'{rev}:{path}' if rev != ':' else f':{path}')
    except (subprocess.CalledProcessError, OSError):
        return None


def blob_id(data):
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def changed_paths(root, old, new):
    if new == ':':
        args = ['diff', '--cached', '--name-only', '--diff-filter=M', old]
    elif new is None:
        args = ['diff', '--name-only', '--diff-filter=M', old]
    else:
        args = ['diff', '--name-only', '--diff-filter=M', old, new]
    return [p for p in git(root, *args).decode().splitlines() if p]


def pin_pair(path, before, after):
    if before is None or after is None or before == after:
        return {}
    return {blob_id(before): (path, blob_id(after)),
            hashlib.sha256(before).hexdigest(): (path, hashlib.sha256(after).hexdigest())}


def pin_changes(root, old, new):
    """Map each previous blob/SHA-256 literal to (path, replacement)."""
    mapping = {}
    for path in changed_paths(root, old, new):
        before, after = revision_bytes(root, old, path), revision_bytes(root, new, path)
        mapping.update(pin_pair(path, before, after))
    return mapping


def candidates(root, mapping, new):
    """Tracked code files that contain any previous pin, via one git grep."""
    if not mapping:
        return []
    flags = ['--cached'] if new == ':' else []
    tree = [] if new in (None, ':') else [new]
    patterns = [arg for key in mapping for arg in ('-e', key)]
    result = subprocess.run(['git', 'grep', '-l', '-F', *flags, *patterns, *tree, '--', *SCAN],
                            cwd=root, capture_output=True)
    names = result.stdout.decode().splitlines()
    return [n.split(':', 1)[1] if new not in (None, ':') else n for n in names]


def scan(root, mapping, new):
    hits = []
    for name in candidates(root, mapping, new):
        data = revision_bytes(root, new, name)
        if data is None:
            continue
        text = data.decode('utf8', 'replace')
        for number, line in enumerate(text.split('\n'), 1):
            for match in HEX.finditer(line):
                if match.group(2) in mapping:
                    path, replacement = mapping[match.group(2)]
                    if replacement in text:
                        continue  # Already re-pinned, or the old value is kept on purpose as history.
                    hits.append((name, number, match.group(2), replacement, path))
    return hits


def rewrite(root, hits):
    by_file = {}
    for name, _, old, new, _ in hits:
        by_file.setdefault(name, {})[old] = new
    for name, swaps in by_file.items():
        target = Path(root) / name
        data = target.read_bytes()
        for old, new in swaps.items():
            data = data.replace(old.encode(), new.encode())
        target.write_bytes(data)
    return sorted(by_file)


def unstaged(root, name):
    return subprocess.run(['git', 'diff', '--quiet', '--', name], cwd=root).returncode != 0


def stage(root, hits, journal):
    """Rewrite pins in the index; mirror to the working tree only when it matches the index."""
    by_file, done, skipped = {}, [], []
    for name, _, old, new, _ in hits:
        by_file.setdefault(name, {})[old] = new
    for name, swaps in by_file.items():
        if unstaged(root, name):
            skipped.append(name)
            continue
        data = revision_bytes(root, ':', name)
        target = Path(root) / name
        working = target.read_bytes()
        mode = git(root, 'ls-files', '-s', '--', name).decode().split()[0]
        original = (data, working, mode)
        for old, new in swaps.items():
            data = data.replace(old.encode(), new.encode())
            working = working.replace(old.encode(), new.encode())
        oid = blob_id(data)
        if git(root, 'hash-object', '--path='+name, '--stdin', data=working).decode().strip() != oid:
            skipped.append(name)
            continue
        journal.setdefault(name, original)
        git(root, 'hash-object', '-w', '--stdin', data=data)
        git(root, 'update-index', '--cacheinfo', f'{mode},{oid},{name}')
        target.write_bytes(working)
        done.append(name)
    return sorted(done), sorted(skipped)


def live(found):
    return [hit for hit in found if hit[0] not in (*HELD, *FROZEN)]


def settle(root, old, new, hits, staged, journal):
    """Refresh both baseline pins and intermediate hashes created by earlier rounds."""
    updated, skipped, after = [], [], (':' if staged else None)
    for _ in range(8):
        previous = {h[0]: revision_bytes(root, after, h[0]) for h in hits}
        if staged:
            done, skip = stage(root, hits, journal)
            skipped += skip
        else:
            done = rewrite(root, hits)
        updated += done
        mapping = pin_changes(root, old, after)
        for name in done:
            mapping.update(pin_pair(name, previous[name], revision_bytes(root, after, name)))
        hits = [h for h in live(scan(root, mapping, after)) if h[0] not in skipped]
        if not hits or not done:
            break
    return sorted(set(updated)), sorted(set(skipped))


def owning_tests(root, name):
    module = Path(name).stem
    found = subprocess.run(['git', 'grep', '-lE', rf'^\s*(import|from)\s+{module}\b', '--', 'tools/dex/test_*.py'],
                           cwd=root, capture_output=True).stdout.decode().split()
    return sorted(set(found) - {name})


def requalified(root, name):
    """True only when the pin file has owning tests and all of them pass on the refreshed pins."""
    tests = owning_tests(root, name)
    if not tests:
        return False
    # Same import layout as the DEX suite: repository root first, then tools/dex.
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(Path(root) / 'tools/dex'),
                                                                     os.environ.get('PYTHONPATH')])))
    try:
        run = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-q', *[Path(t).stem for t in tests]],
                             cwd=root, env=env, capture_output=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return run.returncode == 0


def guard(root, staged, before):
    """One failed evidence review invalidates the uncommitted automatic chain."""
    failed = [name for name in staged if EVIDENCE.search(name) and not requalified(root, name)]
    if not failed:
        return staged, failed
    for name in staged:
        data, working, mode = before[name]
        clean = not unstaged(root, name)
        oid = git(root, 'hash-object', '-w', '--stdin', data=data).decode().strip()
        git(root, 'update-index', '--cacheinfo', f'{mode},{oid},{name}')
        if clean:
            (Path(root) / name).write_bytes(working)
        else:
            print(f'DEX_REPIN preserved concurrent working-tree edits in {name}')
    return [], failed


def asset_generation_deltas(root, new, owners):
    """Inspect the complete current tuple; a previously stale pin may not match the last diff."""
    result = {}
    for path, expected in owners.items():
        raw = revision_bytes(root, new, path)
        actual = blob_id(raw) if raw is not None else None
        if actual != expected:
            result[path] = (expected, actual)
    return result


def report_asset_transition(root, old, new):
    # Import only this checkout's existing reader, never a different checkout or a historical source.
    if new not in (None, ':') or Path(root).resolve() != Path(__file__).resolve().parents[2]:
        return
    changed = set(changed_paths(root, old, new))
    if not changed:
        return
    reader = Path(__file__).resolve().with_name('current_asset_audit.py').relative_to(Path(root).resolve()).as_posix()
    selected = revision_bytes(root, new, reader)
    if selected is None or selected != revision_bytes(root, None, reader):
        print('DEX_REPIN held asset generation: reader differs from selected source; review exact staged tuple')
        return
    from current_asset_audit import OWNERS
    if not changed.intersection({*OWNERS, reader}):
        return
    for path, (expected, actual) in asset_generation_deltas(root, new, OWNERS).items():
        print(f'DEX_REPIN held asset generation owner {path} {expected} -> {actual or "UNKNOWN"} '
              '(prepare reviewed successor, never auto-accept)')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--repo', default='.')
    parser.add_argument('--from', dest='old', default='HEAD')
    parser.add_argument('--to', dest='new')
    parser.add_argument('--worktree', action='store_true', help='compare unstaged edits instead of the index')
    parser.add_argument('--write', action='store_true', help='replace stale literals in the working tree')
    parser.add_argument('--stage', action='store_true', help='refresh staged pins in the index (pre-commit)')
    parser.add_argument('--check', action='store_true', help='exit 1 when stale pins remain')
    parser.add_argument('--quiet', action='store_true', help='print nothing when no pin is stale')
    args = parser.parse_args(argv)
    root = git(args.repo, 'rev-parse', '--show-toplevel').decode().strip()
    new = args.new if args.new else (None if args.worktree else ':')
    report_asset_transition(root, args.old, new)
    found = scan(root, pin_changes(root, args.old, new), new)
    frozen = [hit for hit in found if hit[0] in FROZEN]
    if frozen and not args.quiet:
        print(f'DEX_REPIN preserved {len(frozen)} historical pin(s) in {", ".join(sorted({h[0] for h in frozen}))}')
    hits = live(found)
    held = len(found) - len(hits) - len(frozen)
    if held:
        print(f'DEX_REPIN held {held} generation pin(s) in {", ".join(sorted({h[0] for h in found if h[0] in HELD}))}'
              ' (needs a new generation, not a swap)')
    if not hits:
        if not args.quiet:
            print('DEX_REPIN no stale pins')
        return 0
    for name, number, old, replacement, path in hits:
        print(f'DEX_REPIN {name}:{number} pins {path} {old[:12]} -> {replacement[:12]}')
    if args.write or args.stage:
        staged = args.stage and new == ':'
        before = {}
        updated, skipped = settle(root, args.old, new, hits, staged, before)
        if staged:
            updated, undone = guard(root, updated, before)
            for name in undone:
                print(f'DEX_REPIN held {name}: its evidence pins need requalification (owning tests did not pass); '
                      'automatic pin chain rolled back, review before retrying')
            if undone and args.check:
                return 1
        if updated:
            report_asset_transition(root, args.old, ':' if staged else None)
        for name in updated:
            print(f'DEX_REPIN {"staged" if args.stage else "updated"} {name}')
        for name in skipped:
            print(f'DEX_REPIN left {name}: it has unstaged edits; stage it and rerun --stage')
        return 1 if (skipped and args.check) else 0
    if not args.quiet:
        print('Run python -B tools/dex/repin.py --write after reviewing that each pinned contract still holds.')
    return 1 if args.check else 0


if __name__ == '__main__':
    sys.exit(main())
