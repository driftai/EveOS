"""Cellular criticality, fragmentation, and supersession clauses for DEX-terous Test Time.

All readings here are advisory signals built strictly from existing repository snapshots,
dependency graphs, and duplicate-overlap evidence. Criticality never modifies a cell's
freshness percentage; it governs investigation priority and mutation-probe focus.
"""
from collections import defaultdict
from pathlib import PurePosixPath
import re

CRITICALITY_ORDER = {'CRITICAL': 0, 'HIGH': 1, 'STANDARD': 2, 'LOW': 3}
CRITICAL_STEMS = re.compile(
    r'(?:^|[/_.-])(?:security|auth|authz|credential|secret|recovery|backup|restore|'
    r'transaction|storage|persistence|genesis|admission|lifecycle|hygiene|guard|governor)(?:[/_.-]|$)', re.I)
HIGH_STEMS = re.compile(
    r'(?:^|[/_.-])(?:sync|arbiter|coordinator|control|bridge|runtime|launcher|supervisor|'
    r'event[-_]?bus|router|proxy|transport|scheduler)(?:[/_.-]|$)', re.I)
LOW_STEMS = re.compile(
    r'(?:^|[/_.-])(?:legacy|example|sample|template|wallpaper|particles|rain|fx)(?:[/_.-]|$)', re.I)
LOW_SUFFIXES = frozenset(('.md', '.txt', '.rst', '.css', '.svg', '.png', '.jpg', '.jpeg', '.webp',
                          '.ico', '.gif', '.woff', '.woff2', '.ttf', '.json'))
CODE_SUFFIXES = frozenset(('.py', '.js', '.mjs', '.cjs', '.ts', '.tsx'))
AUTHORITY_ROLES = ('sync', 'arbiter', 'storage', 'backup', 'restore', 'cache', 'router', 'bridge',
                   'control', 'scheduler', 'recovery', 'proxy', 'launcher', 'resolver', 'coordinator')
VERSION_SUFFIX = re.compile(r'^(?P<base>.+?)[._-]?v(?P<ver>\d+)$', re.I)
LEGACY_MARKERS = re.compile(r'(?:^|[/_.-])(?:legacy|compat|obsolete|deprecated|old)(?:[/_.-]|$)', re.I)
ATTENTION_BANDS = frozenset(('NEEDS_ACTION', 'RISK', 'PRACTICALLY_DEAD'))


def criticality(path, category=''):
    """Assign deterministic operational criticality without altering freshness scores."""
    norm = path.replace('\\', '/').lstrip('./')
    ext = PurePosixPath(norm).suffix.lower()
    if norm in ('tools/dex/genesis.json', 'tools/hooks/pre-commit', 'tools/hooks/pre-push') or norm.startswith('tools/hooks/'):
        return 'CRITICAL'
    if ext in LOW_SUFFIXES and not norm.startswith('config/'):
        return 'LOW'
    if category == 'test-candidate' or '/tests/' in '/' + norm or norm.startswith(('tests/', 'tools/smoke/')):
        return 'STANDARD'
    if LOW_STEMS.search(norm) and not norm.startswith(('server_modules/', 'tools/dex/', 'tools/qualification/')):
        return 'LOW'
    if ext in CODE_SUFFIXES or norm.startswith('config/'):
        if norm.startswith(('server/eveos-server', 'tools/dex/admission.py', 'tools/dex/living_identity.py',
                            'tools/dex/check_reuse_store.py', 'server_modules/eve_state_store')):
            return 'CRITICAL'
        if CRITICAL_STEMS.search(norm) and norm.startswith(('server/', 'server_modules/', 'js/modules/core/', 'tools/dex/', 'tools/qualification/', 'tools/audit/')):
            return 'CRITICAL'
        if norm.startswith(('server/', 'server_modules/', 'js/modules/core/', 'tools/qualification/', 'tools/dex/')) or HIGH_STEMS.search(norm):
            return 'HIGH'
    return 'STANDARD'


def criticality_summary(rows):
    """Count cells and attention items by criticality tier."""
    tiers = {tier: dict(cells=0, scored=0, needsAttention=0, dupCells=0, outdatedCells=0)
             for tier in CRITICALITY_ORDER}
    for r in rows:
        tier = r.get('criticality') or criticality(r['cell'])
        bucket = tiers.setdefault(tier, dict(cells=0, scored=0, needsAttention=0, dupCells=0, outdatedCells=0))
        bucket['cells'] += 1
        if r.get('fresh_pct') not in ('', None):
            bucket['scored'] += 1
        if r.get('band') in ATTENTION_BANDS:
            bucket['needsAttention'] += 1
        if r.get('dup_lines') not in ('', None, 0, '0'):
            bucket['dupCells'] += 1
        if r.get('outdated'):
            bucket['outdatedCells'] += 1
    return tiers


def _role_tokens(path):
    stem = PurePosixPath(path).stem.lower()
    tokens = set(re.split(r'[^a-z0-9]+', stem))
    return [role for role in AUTHORITY_ROLES if role in tokens]


def _connected(view, a, b):
    ia, ib = view.paths.get(a), view.paths.get(b)
    if ia is None or ib is None:
        return False
    return (any(e['source'] == ib for e in view.incoming[ia])
            or any(e['source'] == ia for e in view.incoming[ib]))


def _source_consumers(view, path):
    idx = view.paths.get(path)
    if idx is None:
        return 0
    return len({e['source'] for e in view.incoming[idx]
                if view.rows[e['source']]['category'] == 'source-candidate'
                and view.rows[e['source']]['path'] != path})


def _modular_family(path):
    """Group same-folder dotted modular splits (e.g. foo.js + foo.part.js) as one logical owner."""
    p = PurePosixPath(path)
    return (str(p.parent), p.stem.lower().split('.', 1)[0])


def fragmentation_leads(snap, view):
    """Detect subsystems with >=3 distinct non-test owners claiming the same authority role without layered wrapping."""
    from usefulness import area
    buckets = defaultdict(list)
    for path in sorted(snap.by_path):
        if snap.classes[path][1] != 'source-candidate':
            continue
        if PurePosixPath(path).suffix.lower() not in CODE_SUFFIXES:
            continue
        for role in _role_tokens(path):
            buckets[(area(path), role)].append(path)
    leads = []
    for (sub, role), paths in sorted(buckets.items()):
        if len(paths) < 3:
            continue
        # Only flag competing authority when cells do not cleanly import/wrap each other.
        unlinked = [p for p in paths if not any(_connected(view, p, q) for q in paths if q != p)]
        if len(unlinked) < 3:
            continue
        # Collapse same-directory dotted modular splits (450-line splits) into one representative owner.
        by_family = {}
        for p in sorted(unlinked, key=lambda item: (-_source_consumers(view, item), len(item), item)):
            by_family.setdefault(_modular_family(p), p)
        owners = list(by_family.values())
        if len(owners) < 3:
            continue
        chosen = sorted(owners, key=lambda p: (-_source_consumers(view, p), p))[:4]
        top_crit = min((criticality(p, 'source-candidate') for p in chosen), key=CRITICALITY_ORDER.__getitem__)
        leads.append(dict(
            kind='fragmentation', paths=chosen, status='CANDIDATE', criticality=top_crit,
            area=sub, authorityRole=role, competingCount=len(owners),
            signal=f"{len(owners)} unlinked '{role}' owners in {sub} claim overlapping authority without shared wrapping.",
            nextStep='Verify whether responsibilities are cleanly partitioned or should converge behind one authoritative owner.'))
    return leads


def supersession_leads(snap, evidence, view):
    """Detect versioned peers, legacy code cells, and zero-consumer overlapped cells."""
    from usefulness import area
    leads, seen = [], set()
    by_dir = defaultdict(list)
    for path in sorted(snap.by_path):
        if snap.classes[path][1] != 'source-candidate':
            continue
        if PurePosixPath(path).suffix.lower() not in CODE_SUFFIXES:
            continue
        by_dir[str(PurePosixPath(path).parent)].append(path)
    # 1. Explicit versioned peers (e.g. foo.js + foo_v2.js or foo_v1.js + foo_v2.js) in same folder.
    for folder, paths in sorted(by_dir.items()):
        groups = defaultdict(list)
        for p in paths:
            stem = PurePosixPath(p).stem
            m = VERSION_SUFFIX.match(stem)
            if m:
                groups[(m.group('base').lower(), PurePosixPath(p).suffix.lower())].append((int(m.group('ver')), p))
        for (base, ext), versioned in sorted(groups.items()):
            unversioned = [p for p in paths if PurePosixPath(p).stem.lower() == base and PurePosixPath(p).suffix.lower() == ext]
            all_vers = sorted([(0, p) for p in unversioned] + versioned)
            if len(all_vers) < 2:
                continue
            newest_ver, newest = all_vers[-1]
            for old_ver, old in all_vers[:-1]:
                if (old, newest) in seen:
                    continue
                seen.add((old, newest))
                leads.append(dict(
                    kind='supersession', paths=[old, newest], status='CANDIDATE',
                    criticality=criticality(old, 'source-candidate'), lifecycleHint='SUPERSEDED_VERSION_CANDIDATE',
                    signal=f"Older peer (v{old_ver}) coexists with newer v{newest_ver} in {folder}.",
                    nextStep='Check remaining callers of the older peer and retire or route through the newer version if superseded.'))
    # 2. Zero-consumer cell sharing >=6 duplicate windows with an active same-area peer.
    for path, facts in sorted(evidence.items()):
        if snap.classes[path][1] != 'source-candidate' or _source_consumers(view, path) > 0:
            continue
        for peer in facts.get('duplicates', {}).get('peers', ()):
            other = peer['path']
            if (peer.get('sharedWindows', 0) < 6 or snap.classes[other][1] != 'source-candidate'
                    or area(other) != area(path) or _source_consumers(view, other) == 0):
                continue
            pair = (path, other)
            if pair in seen or (other, path) in seen:
                continue
            seen.add(pair)
            leads.append(dict(
                kind='supersession', paths=[path, other], status='CANDIDATE',
                criticality=criticality(path, 'source-candidate'), lifecycleHint='SUPERSEDED_OVERLAP_CANDIDATE',
                sharedWindows=peer['sharedWindows'],
                signal=f"Zero source consumers while same-area peer {other} has active consumers ({peer['sharedWindows']} shared windows).",
                nextStep='Verify dynamic/manual entry points; if superseded by the active peer, migrate or retire cleanly.'))
    # 3. Legacy/compat/obsolete named code cells outside tests.
    for path in sorted(snap.by_path):
        if snap.classes[path][1] != 'source-candidate' or PurePosixPath(path).suffix.lower() not in CODE_SUFFIXES:
            continue
        if LEGACY_MARKERS.search(path) and not any(path in row['paths'] for row in leads):
            leads.append(dict(
                kind='supersession', paths=[path], status='CANDIDATE',
                criticality=criticality(path, 'source-candidate'), lifecycleHint='TRANSITIONAL_CANDIDATE',
                signal='Path carries a legacy/compatibility marker in active first-party source.',
                nextStep='Confirm whether migration is still active or if this transitional cell can be retired.'))
    return leads


def functional_participation(view, path):
    """Distinguish a cell's physical home from every subsystem that functionally consumes it."""
    from usefulness import area
    home = area(path)
    cid = view.paths.get(path)
    if cid is None:
        return dict(physicalArea=home, participatesIn=[home], crossSystemConsumers=[],
                    dependencyAreas=[], entryContexts=[], multiSystem=False)
    consumer_areas = sorted({
        area(src['path']) for e in view.incoming[cid]
        if (src := view.rows[e['source']])['category'] == 'source-candidate' and src['path'] != path
    })
    dep_areas = sorted({
        area(dst['path']) for e in view.outgoing[cid]
        if (dst := view.rows[e['target']])['category'] == 'source-candidate' and dst['path'] != path
    })
    entries = sorted(
        view.contexts[c]['label'] for c in getattr(view, 'memberships', {}).get(cid, ())
        if c in getattr(view, 'contexts', {}) and view.contexts[c].get('kind') != 'physical-scope'
    )
    participates = sorted({home, *consumer_areas})
    cross = [a for a in consumer_areas if a != home]
    return dict(
        physicalArea=home, participatesIn=participates, crossSystemConsumers=cross,
        dependencyAreas=dep_areas, entryContexts=entries[:8], multiSystem=len(participates) > 1)


def interconnectivity_summary(snap):
    """Fast repo-wide cross-system participation rollup from non-ambiguous source references."""
    from collections import Counter
    from usefulness import area
    names = Counter(PurePosixPath(p).name for p in snap.by_path)
    py_stems = Counter(PurePosixPath(p).stem for p in snap.by_path if p.endswith('.py'))
    multi, pair_counts, cross_links = [], Counter(), 0
    for path in sorted(snap.by_path):
        if snap.classes[path][1] != 'source-candidate':
            continue
        pobj = PurePosixPath(path)
        name, stem, ext = pobj.name, pobj.stem, pobj.suffix.lower()
        if names[name] > 1:
            continue
        py_mod = ext == '.py' and len(stem) >= 6 and py_stems[stem] == 1
        home = area(path)
        other = set()
        for ref in snap.referrers.get(path, ()):
            if (ref == path or snap.classes[ref][1] != 'source-candidate'
                    or ref.startswith('js/config/manifest/')):
                continue
            ref_area = area(ref)
            if ref_area == home:
                continue
            txt = snap.text.get(ref, '')
            py_hit = py_mod and ref.endswith('.py') and (
                f'import {stem}' in txt or f'from {stem}' in txt or f'.{stem} import' in txt)
            if name in txt or py_hit:
                other.add(ref_area)
        if other:
            ordered = sorted(other)
            cross_links += len(ordered)
            for a in ordered:
                pair_counts[(home, a)] += 1
            multi.append(dict(path=path, area=home, participatesIn=sorted({home, *ordered}),
                              crossSystemCount=len(ordered)))
    multi.sort(key=lambda item: (-item['crossSystemCount'], item['path']))
    top_pairs = [dict(owner=a, consumer=b, sharedCells=n)
                 for (a, b), n in sorted(pair_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
    return dict(
        scope='EXACT_NON_AMBIGUOUS_SOURCE_BASENAME_AND_PYTHON_IMPORTS',
        multiSystemCells=len(multi), crossAreaLinks=cross_links,
        topSharedCells=multi[:10], topCoupledPairs=top_pairs)


def latest_area_probes(probe_dir, target_per_area=15):
    """Select the newest full-target (>=target_per_area) probe wave per area so superseded pre-fix waves do not dilute current catch rates."""
    import json
    from pathlib import Path
    folder = Path(probe_dir)
    if not folder.exists():
        return {}
    files = sorted(folder.glob('*.jsonl'), key=lambda p: (p.stat().st_mtime_ns, p.name))
    per_file = []
    areas = set()
    for path in files:
        by_area = defaultdict(dict)
        with path.open(encoding='utf-8') as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                if row.get('verdict') in ('KILLED', 'SURVIVED'):
                    by_area[row['area']][(row['path'], row['ordinal'])] = (row['area'], row['verdict'])
        if by_area:
            per_file.append(by_area)
            areas.update(by_area)
    latest = {}
    for area_name in sorted(areas):
        picked = {}
        for by_area in reversed(per_file):
            rows = by_area.get(area_name)
            if not rows:
                continue
            for key, val in rows.items():
                picked.setdefault(key, val)
            if len(picked) >= target_per_area:
                break
        latest.update(picked)
    return latest


def calibration_readiness(killed_by_area, total_by_area, target_per_area=15):
    """Per-area mutation probe calibration readiness against the target sample size."""
    by_area = {}
    calibrated, under = [], []
    for name in sorted(total_by_area):
        n = int(total_by_area[name])
        k = int(killed_by_area.get(name, 0))
        if n <= 0:
            continue
        ready = n >= target_per_area
        by_area[name] = dict(measured=n, killed=k, rate=round(k / n, 3), calibrated=ready)
        if ready:
            calibrated.append(name)
        else:
            under.append(dict(area=name, measured=n, killed=k, needed=target_per_area - n))
    under.sort(key=lambda r: (r['needed'], r['area']))
    return dict(
        targetPerArea=target_per_area, probedAreas=len(by_area),
        calibratedAreas=len(calibrated), areasAtTarget=calibrated,
        underCalibrated=under[:10], byArea=by_area)


def format_clauses(summary):
    """Render compact advisory interconnectivity and calibration readiness lines."""
    lines = []
    inter = summary.get('interconnectivity')
    if inter:
        top = ', '.join(f"{p['owner']}->{p['consumer']}({p['sharedCells']})" for p in inter.get('topCoupledPairs', ())[:3])
        lines.append(f"DEX_INTERCONNECTIVITY multiSystemCells={inter['multiSystemCells']} "
                     f"crossAreaLinks={inter['crossAreaLinks']}" + (f" topCoupling=[{top}]" if top else ''))
    cal = (summary.get('probeEvidence') or {}).get('calibrationReadiness')
    if cal and cal.get('probedAreas'):
        lines.append(f"DEX_CALIBRATION areasAtTarget={cal['calibratedAreas']}/{cal['probedAreas']} "
                     f"(target>={cal['targetPerArea']}/area)")
    return lines


def format_cell_profile(profile, line_cap=450):
    """Render concise human-readable lines for `dex cells --cell <path>`."""
    lines = [
        f"DEX_CELL {profile['cell']} | id={profile['dexId']} | area={profile['area']} | criticality={profile['criticality']} | band={profile['band']}",
        f"  size={profile['lines']}/{line_cap} lines | fresh={profile['freshPct']}% ({profile['evidence']}/{profile['basis']}) "
        f"| sites={profile['sites']} ran={profile['ranPct']}% guarded={profile['guardedPct']}%",
        f"  probabilistic={profile['probabilisticPct']}% | dupLines={profile['dupLines']} unusedDefs={profile['unusedDefs']} "
        f"outdated={profile['outdated'] or 'no'} spread={profile['spread']} | consumers={profile['consumers']} tests={profile['tests']}",
    ]
    for label, key_name in (('participatesIn', 'participatesIn'), ('crossSystem', 'crossSystemConsumers'),
                            ('entryContexts', 'entryContexts'), ('dupPeers', 'dupPeers'),
                            ('testLeads', 'candidateTests'), ('staleDocRefs', 'docStale')):
        if profile.get(key_name):
            lines.append(f"  {label}: {', '.join(profile[key_name][:6])}")
    return lines
