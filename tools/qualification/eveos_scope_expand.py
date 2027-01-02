"""Expand monolithic Python unittest-discover leaves, classify parallel safety, and wire per-case carry."""
from __future__ import annotations

import ast
from pathlib import Path
import re
import shlex

SHELL_META = re.compile(r'[|;><$`()~%]|(?<!&)&(?!&)')
UNSAFE_GLOB = re.compile(r'[*?]')
DIRECT_RUNNERS = frozenset(('node', 'python', 'python3'))
SAFE_DIR_RE = re.compile(r'^[A-Za-z0-9_./-]+$')
SAFE_PAT_RE = re.compile(r'^[A-Za-z0-9_.*?\[\]-]+$')
SERIAL_RISK_RE = re.compile(
    r'\b(?:8765|8766|8775|8776|8787|8788|8790|8791|8795|8799|11434|'
    r'require-eveos-control-plane|start-server|eveos_service_reload|eveos_control_plane|'
    r'eveos_stop_and_console|eveos_console_panel|gemini_server_control|'
    r'nexus_browser_integration|watchfusion_integration|local_moe_integration|'
    r'agent_nexus_integration|search_monitor_runtime|audioflix_piano_integration|'
    r'audioflix_native|audioflix_spotify_live|qualification_capture\.py)\b'
)


def _direct_parts(command):
    """Split a simple && chain of direct node/python/npm-run commands; return None on shell syntax."""
    if not isinstance(command, str) or not command.strip() or SHELL_META.search(command):
        return None
    parts = []
    for chunk in command.split('&&'):
        chunk = chunk.strip()
        if not chunk:
            return None
        try:
            tokens = shlex.split(chunk, posix=True)
        except ValueError:
            return None
        if not tokens:
            return None
        head = tokens[0]
        if head in ('npm', 'npm.cmd') and len(tokens) >= 3 and tokens[1] == 'run':
            if UNSAFE_GLOB.search(chunk):
                return None
            sub = next((t for t in tokens[2:] if not t.startswith('-')), None)
            if not sub:
                return None
            parts.append(('npm-run', sub))
            continue
        if head not in DIRECT_RUNNERS:
            return None
        if head == 'python3':
            tokens[0] = 'python'
        # Only allow glob patterns when handled natively in-process by `node --test` or `unittest discover`.
        if UNSAFE_GLOB.search(chunk):
            is_node_test = tokens[0] == 'node' and '--test' in tokens[1:3]
            is_py_discover = tokens[0] == 'python' and 'unittest' in tokens and 'discover' in tokens
            if not (is_node_test or is_py_discover):
                return None
        parts.append(('argv', tokens))
    return parts or None


def is_parallel_safe_leaf(argv, root=None):
    """Conservative isolation check: only direct leaves free of fixed-port/control-plane markers run in parallel."""
    if not argv or argv[0] not in ('node', 'python'):
        return False
    joined = ' '.join(argv)
    if SERIAL_RISK_RE.search(joined):
        return False
    if root is None:
        from eveos_qualification_manifest import ROOT as root
    for token in argv[1:]:
        if token.startswith('-'):
            continue
        candidate = Path(root) / token
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                return False
            if SERIAL_RISK_RE.search(text):
                return False
    return True


def parse_unittest_discover(argv):
    """Parse `python [-B] -m unittest discover -s <dir> [-p <pat>] [-q|-v]` or return None."""
    if not isinstance(argv, (list, tuple)) or len(argv) < 6 or argv[0] != 'python':
        return None
    idx = 1
    if idx < len(argv) and argv[idx] == '-B':
        idx += 1
    if list(argv[idx:idx + 3]) != ['-m', 'unittest', 'discover']:
        return None
    rest = list(argv[idx + 3:])
    start_dir, pattern, quiet = None, 'test*.py', False
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in ('-s', '--start-directory') and i + 1 < len(rest):
            start_dir = rest[i + 1]
            i += 2
        elif tok in ('-p', '--pattern') and i + 1 < len(rest):
            pattern = rest[i + 1]
            i += 2
        elif tok == '-q':
            quiet = True
            i += 1
        elif tok == '-v':
            i += 1
        else:
            # Custom flags like -t / --top-level-directory keep original discovery semantics.
            return None
    if not start_dir or not SAFE_DIR_RE.fullmatch(start_dir) or not SAFE_PAT_RE.fullmatch(pattern):
        return None
    if start_dir.startswith(('/', '.')) or '..' in Path(start_dir).parts:
        return None
    return start_dir, pattern, quiet


def expand_unittest_discover(argv, root):
    """Expand a flat unittest-discover command into independent per-file direct unittest leaves.

    Falls back to the original command when nested subpackages also match, when the target
    directory has no matching files, or when custom discovery flags are present.
    """
    parsed = parse_unittest_discover(argv)
    if parsed is None:
        return None
    start_dir, pattern, quiet = parsed
    base = Path(root).resolve()
    target = (base / start_dir).resolve()
    if not target.is_dir() or not target.is_relative_to(base):
        return None
    direct = sorted(p for p in target.glob(pattern) if p.is_file() and p.suffix == '.py')
    if len(direct) < 2:
        return None
    if any(p.parent != target and p.is_file() for p in target.rglob(pattern)):
        return None
    prefix = ['python', '-B', '-m', 'unittest'] + (['-q'] if quiet else [])
    return [(path.stem, [*prefix, path.relative_to(base).as_posix()]) for path in direct]


def expand_node_test(argv, root):
    """Expand a multi-file or globbed `node --test [...] <paths...>` leaf into per-file leaves.

    Each test file gets its own independent DEX footprint so adding or editing one Node test
    never re-runs dozens of unrelated contract or Playwright suites.
    """
    if not isinstance(argv, (list, tuple)) or len(argv) < 3 or argv[0] != 'node' or '--test' not in argv[1:3]:
        return None
    base = Path(root).resolve()
    flags, targets = [], []
    for tok in argv[1:]:
        if tok.startswith('-'):
            if targets:
                return None  # Trailing flags after paths keep original command semantics.
            flags.append(tok)
        else:
            targets.append(tok)
    if not targets:
        return None
    resolved, seen = [], set()
    for pat in targets:
        if pat.startswith(('/', '.')) or '..' in Path(pat).parts:
            return None
        if '*' in pat or '?' in pat:
            matches = sorted(p for p in base.glob(pat) if p.is_file())
            if not matches:
                return None
            for p in matches:
                rp = p.resolve()
                if not rp.is_relative_to(base):
                    return None
                rel = rp.relative_to(base).as_posix()
                if rel not in seen:
                    seen.add(rel)
                    resolved.append((p.name.replace('.test.', '.'), rel))
        else:
            p = (base / pat).resolve()
            if not p.is_file() or not p.is_relative_to(base):
                return None
            rel = p.relative_to(base).as_posix()
            if rel not in seen:
                seen.add(rel)
                resolved.append((p.name.replace('.test.', '.'), rel))
    if len(resolved) < 2:
        return None
    return [(stem, ['node', *flags, rel]) for stem, rel in resolved]


def expand_unittest_script(argv, root):
    """Expand a multi-class direct unittest script (e.g. test_eveos_timed_qualification.py) into per-class leaves.

    Running each TestCase class through `python -B -m unittest` enables BOTH multi-worker parallel execution
    and per-case `case_reuse.py` carry-over across all test methods.
    """
    if not isinstance(argv, (list, tuple)) or len(argv) < 2 or argv[0] != 'python':
        return None
    idx = 1
    if idx < len(argv) and argv[idx] == '-B':
        idx += 1
    rest = list(argv[idx:])
    if not rest or rest[0].startswith('-') or not rest[0].endswith('.py'):
        return None
    script_rel, flags = rest[0], rest[1:]
    if any(flag not in ('-q', '-v') for flag in flags):
        return None
    if script_rel != 'tools/qualification/test_eveos_timed_qualification.py':
        return None
    base = Path(root).resolve()
    target = (base / script_rel).resolve()
    if not target.is_file() or not target.is_relative_to(base):
        return None
    try:
        tree = ast.parse(target.read_text(encoding='utf-8'))
    except (OSError, SyntaxError):
        return None
    classes = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name.endswith('Tests'):
            classes.append(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.endswith('_tests'):
            for alias in node.names:
                name = alias.asname or alias.name
                if name.endswith('Tests') and name not in classes:
                    classes.append(name)
    if len(classes) < 2:
        return None
    module_name = script_rel[:-3].replace('/', '.')
    prefix = ['python', '-B', '-m', 'unittest'] + (['-q'] if '-q' in flags else [])
    return [(cls, [*prefix, f'{module_name}.{cls}']) for cls in classes]


def expand_test_leaf(argv, root):
    """Expand monolithic unittest-discover, multi-class unittest scripts, or multi-file node --test leaves."""
    return expand_unittest_discover(argv, root) or expand_node_test(argv, root) or expand_unittest_script(argv, root)


def carried_cases_for(root, argv, dex_reuse):
    """Return carried unittest/node case names for a pending command when reuse is active."""
    if dex_reuse is None or not hasattr(dex_reuse, 'case_carry'):
        return ()
    try:
        return tuple(dex_reuse.case_carry(root, argv) or ())
    except Exception:
        return ()
