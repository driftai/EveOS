"""Bounded static asset discovery. Evidence is candidate, not execution proof."""
import json
import posixpath
import re
from html.parser import HTMLParser
from pathlib import PurePosixPath

EXT = r'(?:js\.part|mjs|cjs|js|tsx|ts|jsx|css|html|json|svg|png|jpe?g|webp|ico|woff2?|wasm|py|part)'
ASSET = re.compile(r'^[\w./@+% -]{1,300}\.'+EXT+r'$', re.I)
QUOTED = re.compile(r'''(["'`])([^"'`\r\n]{1,400})\1''')
CSS = re.compile(r'''(?:@import\s+(?:url\(\s*)?|url\(\s*)(?:["']?)([^"'\s);]{1,400})''', re.I)
ROOT_PREFIXES = ('js/', 'css/', 'server/', 'tools/', 'config/', 'extension/')
TEXT_EXT = {'.html','.css','.js','.mjs','.cjs','.ts','.tsx','.jsx','.json','.part'}


_WATCHFUSION_BUNDLE_OWNER = 'tools/WatchFusion/src/server/static-files.js'
_WATCHFUSION_CONFIG = 'tools/WatchFusion/src/server/config.js'
_WATCHFUSION_PUBLIC = 'tools/WatchFusion/public/'
_WATCHFUSION_ROOT_BINDING = 'c0a59417df2efbe1dfa469dbb3fe88c900b4fbaa'
# Review the owner excluding only its literal list: the exact shell binds the
# public root, reads the listed names, joins in order and serves /app.js.
_WATCHFUSION_BUNDLE_SHELL = '339173ce582f0b75d1995164e5907f78bfe80bfd61cd922cbd69a33ca1d0bc81'
_WATCHFUSION_LIST = re.compile(rb'^  const clientFiles = \[\n(.*?)^  \];\n', re.M | re.S)
_WATCHFUSION_ITEM = re.compile(rb"    '((?:[a-z0-9-]+/)*[a-z0-9-]+\.js)'(,?)")


def watchfusion_bundle_inputs(repo, rows):
    """Read the reviewed owner's ordered declaration, not execution evidence."""
    from hashlib import sha256
    from subprocess import CalledProcessError
    from snapshot import git

    owner, config = rows.get(_WATCHFUSION_BUNDLE_OWNER), rows.get(_WATCHFUSION_CONFIG)
    if not owner or not config or owner['mode'] != '100644' or config['mode'] != '100644':
        return None
    if config['oid'] != _WATCHFUSION_ROOT_BINDING:
        return None
    try:
        if int(git(repo, 'cat-file', '-s', owner['oid'])) > 32768:
            return None
        raw = git(repo, 'cat-file', 'blob', owner['oid'])
    except (CalledProcessError, OSError, ValueError):
        return None
    found = tuple(_WATCHFUSION_LIST.finditer(raw))
    if len(found) != 1:
        return None
    match, = found
    shell = raw[:match.start(1)] + b'<<reviewed-public-client-list>>\n' + raw[match.end(1):]
    if sha256(shell).hexdigest() != _WATCHFUSION_BUNDLE_SHELL:
        return None
    lines = match[1].splitlines()
    if not 1 <= len(lines) <= 128:
        return None
    names = []
    for index, line in enumerate(lines, 1):
        hit = _WATCHFUSION_ITEM.fullmatch(line)
        if not hit or index < len(lines) and hit[2] != b',':
            return None
        names.append(_WATCHFUSION_PUBLIC + hit[1].decode('ascii'))
    if len(names) != len(set(names)) or any(rows.get(path, {}).get('mode') != '100644' for path in names):
        return None
    folded = {path.casefold() for path in (*names, _WATCHFUSION_BUNDLE_OWNER, _WATCHFUSION_CONFIG)}
    if sum(path.casefold() in folded for path in rows) != len(folded):
        return None
    return names


def watchfusion_bundle_advice(repo, rows, limit, *, owner=None, changed=None):
    if owner is not None and owner != _WATCHFUSION_BUNDLE_OWNER:
        return {}
    if changed is not None and not any(path.startswith(_WATCHFUSION_PUBLIC)
            or path in (_WATCHFUSION_BUNDLE_OWNER, _WATCHFUSION_CONFIG) for path in changed):
        return {}
    names = watchfusion_bundle_inputs(repo, rows)
    if names is None:
        return {}
    indexed = list(enumerate(names, 1))
    selection = 'FULL_CURRENT_DECLARATION'
    if changed is not None and _WATCHFUSION_BUNDLE_OWNER not in changed:
        indexed = [(index, path) for index, path in indexed if path in changed]
        selection = 'CHANGED_CURRENT_INPUT_PATHS'
    if not indexed:
        return {}
    items = [dict(ordinal=i,path=p) for i,p in indexed[:limit]]
    comparison = {}
    if changed is not None:
        comparison['changedDeclaredInputPathCount'] = sum(path in changed for path in names)
        for item in items:
            item['pathChanged'] = item['path'] in changed
    return dict(watchFusionBundle=dict(
        owner=_WATCHFUSION_BUNDLE_OWNER, basis='DECLARED_CLIENT_INPUTS_ONLY', execution='NOT_ESTABLISHED',
        selection=selection, declaredInputCount=len(names), items=items,
        omitted=max(0,len(indexed)-limit), **comparison))


def clean(value):
    value=value.strip()
    if not value or value.startswith(('//','#')) or ':' in value or '\\' in value or '${' in value:
        return None
    value=re.split(r'[?#]',value,maxsplit=1)[0]
    return value if ASSET.fullmatch(value) else None


def resolve_asset(source, value, paths):
    value=clean(value)
    if value is None:return (),False
    parent=posixpath.dirname(source)
    if value.startswith('/'):
        # Origin root is often a tool's public directory, not repository root.
        options=[value.lstrip('/')]
        if '/public/' in source:options.append(source.split('/public/',1)[0]+'/public/'+value.lstrip('/'))
    elif value.startswith(('./','../')):
        options=[posixpath.join(parent,value)]
    else:
        options=[posixpath.join(parent,value)]
        if value.startswith(ROOT_PREFIXES):options.append(value)
        if source.startswith('tools/World-Book/app/'):
            options.append('tools/World-Book/app/'+value)
    found=tuple(sorted({p for x in options if (p:=posixpath.normpath(x)) in paths and p!=source}))
    return found,True


class Tags(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.refs=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        keys={'script':('src',),'link':('href',),'iframe':('src',),'img':('src',),'source':('src',),'object':('data',),'embed':('src',),'video':('src','poster'),'audio':('src',)}.get(tag,())
        for key in keys:
            if a.get(key):self.refs.append((a[key],'html-asset'))
    handle_startendtag=handle_starttag


def json_strings(value):
    stack=[value]
    while stack:
        x=stack.pop()
        if isinstance(x,str):yield x
        elif isinstance(x,dict):stack.extend(x.values())
        elif isinstance(x,list):stack.extend(x)


def extract(path,text,paths):
    suffix=PurePosixPath(path).suffix.lower()
    refs=set();flags=set();links=set()
    if suffix not in TEXT_EXT:return links,flags
    if suffix=='.html':
        parser=Tags();parser.feed(text);parser.close();refs.update(parser.refs)
    if suffix=='.css':refs.update((m[1],'css-asset') for m in CSS.finditer(re.sub(r'/\*.*?\*/','',text,flags=re.S)))
    if suffix=='.json':
        try:value=json.loads(text)
        except (ValueError,RecursionError):flags.add('json-parse-unavailable')
        else:
            # A package script is not evidence of runtime membership. Keep it separate.
            if PurePosixPath(path).name=='package.json' and isinstance(value,dict):
                value={k:v for k,v in value.items() if k in ('main','module','browser','exports','bin')}
            refs.update((v,'json-asset') for v in json_strings(value))
    elif suffix in {'.js','.mjs','.cjs','.ts','.tsx','.jsx','.part','.html'}:
        refs.update((m[2],'quoted-asset') for m in QUOTED.finditer(text))
    for value,kind in refs:
        found,eligible=resolve_asset(path,value,paths)
        if len(found)>1:flags.add('ambiguous-asset-reference');continue
        if found:links.add((found[0],kind))
        elif eligible:flags.add('unresolved-asset-candidate')
    return links,flags



def declaration_gaps(targets, rows, nodes):
    from collections import Counter
    counts = Counter()
    for cid in targets:
        facts = rows[cid]['advisory']
        if 'definitionOverlap' not in facts:
            state = nodes[cid]['coverage']
            counts[facts.get('definitionState','UNKNOWN') if state=='candidate-analysis' else state] += 1
    return dict(counts)


def declaration_members(repo, rows, paths, entries):
    """Require exact replay, including external slots, early loads and bucket order."""
    from advisory_search import written_loader_routes
    from cell_review import canonical

    expected = written_loader_routes(repo, list(entries.values()))
    if not expected:
        return None
    routes, members = {}, {}
    for cid,row in rows.items():
        route = row['advisory'].get('writtenLoaderRoute')
        if route is None:
            continue
        entry = entries.get(row['path'])
        if (not entry or entry.oid!=row['revision'] or row.get('mode')!=entry.mode
                or row.get('id')!=cid or paths.get(row['path'])!=cid
                or canonical(route)!=canonical(expected.get((entry.path,entry.oid)))):
            return None
        routes[cid] = route
        if route['role']=='declaration':
            members[cid] = []
    if len(routes)!=len(expected):
        return None
    for cid,route in routes.items():
        if route['role']=='local-target':
            members[paths[route['owner']]].append(cid)
    for targets in members.values():
        targets.sort(key=lambda i:routes[i]['manifestOrdinal'])
    return routes,members


def crossed_registrations(prior, successor, present):
    """One inversion witness per affected registration, even for unchanged middle ranks."""
    ranks = {p:i for i,p in enumerate(successor)}
    survivors = [p for p in prior if p in ranks]
    crossed = {}
    # In predecessor order a larger prior rank or a smaller subsequent rank
    # identifies a crossing. Ignore insertions and omissions when comparing.
    for order, direction in ((survivors,1),(reversed(survivors),-1)):
        extreme = None
        for path in order:
            if extreme is None or direction*ranks[path] > direction*ranks[extreme]:
                extreme = path
            else:
                crossed.setdefault(path,extreme)
    return [dict(path=p,state='RELATIVE_ORDER_CHANGED',trackedRegularFile=p in present,
                 crossedPath=crossed[p],successorRank=ranks[p]+1,crossedSuccessorRank=ranks[crossed[p]]+1)
            for p in survivors if p in crossed]


def projected_manifest_order(phase, routes):
    """Compare written payload ranges with a static projection of sealed VM source order."""
    from manifest_observations import VM_TAIL, VM_PART, READERS

    page = phase.get('writtenBrowser',{})
    if (phase.get('scope')!='NATIVE_ASSET_AUDIT_VM_SOURCE_ONLY'
            or phase.get('binding')!='EXACT_EVALUATED_GIT_BLOB'
            or page.get('status') not in ('MATCH','DIFFERENT_WRITTEN_ORDER')):
        return {}
    sequence = [(s['path'],s['revision']) for s in phase['orderedSources']]
    if tuple(p for p,_ in sequence[-3:])!=VM_TAIL:
        return {}
    parts = sequence[:-3]
    written = page['orderedParts']
    paths = [p for p,_ in parts]
    if (len(set(paths))!=len(paths) or len(written)!=len(paths) or set(written)!=set(paths)
            or any(not VM_PART.fullmatch(p) for p in paths)
            or (paths==written)!=(page['status']=='MATCH')):
        return {}
    # Only this exact initialization-only file may have no declaration span.
    flag = ('js/config/manifest/scripts.parts/11-scraper.js','f124a30b2cc1457a9b374d838632634dac857f09')
    spans = {key:row for key,row in routes.items() if row['role']=='declaration'
             and row['reader']==READERS['script-chunk'][0]}
    if not spans or set(spans)!=set(parts)-{flag}:
        return {}
    by_path = {p:row for (p,_),row in spans.items()}
    ordered = [p for p in written if p in by_path]
    evaluated = [p for p in paths if p in by_path]
    assembly = by_path[ordered[0]]['assemblySha256']
    end = 0
    widths = {}
    for p in ordered:
        row = by_path[p]
        if (row['scope']!='WRITTEN_LOADER_ROUTE_ONLY' or row['assemblySha256']!=assembly
                or row['firstOrdinal']!=end+1 or row['lastOrdinal']<=end):
            return {}
        widths[p] = row['lastOrdinal']-end
        end = row['lastOrdinal']
    crossed = {r['path']:r['crossedPath'] for r in crossed_registrations(ordered,evaluated,set(ordered))}
    result = {}
    offset = 0
    for p in evaluated:
        row = by_path[p]
        result[p] = dict(scope='STATIC_DECLARATION_RANGES_ONLY',assemblySha256=assembly,
                         pageRevision=page['revision'],writtenFirst=row['firstOrdinal'],
                         projectedFirst=offset+1,literalCount=widths[p],crossedPeer=crossed.get(p),
                         actualVmPayloadObserved=False,browserExecutionEstablished=False)
        offset += widths[p]
    return result


def written_boot_registration_delta(before, after, expected, present):
    """Compare a pinned predecessor's plain registrations, not runtime policy."""
    from collections import defaultdict
    from manifest_observations import ASSET_OWNER, CHUNK_LOADER, ScriptSources, VM_PART, VM_TAIL

    def positions(lines):
        result = defaultdict(list)
        page = ScriptSources(lines)
        for index, (path, plain) in enumerate(page.sources):
            if path:
                result[path].append(index if plain else None)
        return result,page.unsupported

    def single(rows, path):
        found = rows[path]
        return found[0] if len(found)==1 else None

    (old, prior_unsupported), (new, unsupported) = positions(before), positions(after)
    refusing = dict(state='PREDECESSOR_WRITTEN_POPULATION_UNESTABLISHED',wholeAssessmentCarried=False)
    if prior_unsupported or not expected or not set(VM_TAIL)<=expected or any(single(old,p) is None for p in expected):
        return refusing
    limits={p:CHUNK_LOADER if p not in VM_TAIL else ASSET_OWNER
            for p in expected if p!=ASSET_OWNER}
    if any(single(old,p)>=single(old,owner) for p,owner in limits.items()):
        return refusing
    old_order=sorted(expected,key=lambda p:single(old,p))
    successor_order=sorted((p for p in expected if single(new,p) is not None),
                           key=lambda p:single(new,p))
    issues=[]
    additions=[]
    new_parts={p for p in present.union(new) if p not in expected and VM_PART.fullmatch(p)}
    for path in [*old_order,*sorted(new_parts)]:
        slots=new[path]
        owner=CHUNK_LOADER if path in new_parts else limits.get(path)
        state=('UNSUPPORTED_WRITTEN_PAGE' if unsupported else
               'REMOVED_WRITTEN_REGISTRATION' if not slots else
               'AMBIGUOUS_WRITTEN_REGISTRATION' if len(slots)!=1 else
               'UNSUPPORTED_WRITTEN_REGISTRATION' if slots[0] is None else
               'TARGET_NOT_TRACKED_REGULAR_FILE' if path not in present else
               'ASSEMBLY_BOUNDARY_UNESTABLISHED' if owner and single(new,owner) is None else
               'AFTER_ASSEMBLY_BOUNDARY' if owner and slots[0]>=single(new,owner) else None)
        if path in new_parts:
            added_state = 'MISSING_WRITTEN_REGISTRATION' if state=='REMOVED_WRITTEN_REGISTRATION' else state
            additions.append(dict(path=path,state=added_state or 'NEW_WRITTEN_REGISTRATION',
                                  trackedRegularFile=path in present,
                                  ordinal=slots[0]+1 if single(new,path) is not None else None))
        elif state:
            issues.append(dict(path=path,state=state,trackedRegularFile=path in present))
    crossings=crossed_registrations(old_order,successor_order,present)
    return dict(state='WRITTEN_REGISTRATIONS_COMPARED',expectedCount=len(expected),
                plainSuccessorCount=len(successor_order),validPlacementCount=len(expected)-len(issues),
                relativeOrderChanged=bool(crossings),orderChanges=crossings,
                findings=issues,successorAdditions=additions,wholeAssessmentCarried=False,runtimeExecutionEstablished=False)


def written_boot_registration_continuity(repo, before, after):
    """Optional advisory: successor cannot erase the predecessor expectation."""
    from manifest_observations import ASSET_OWNER, CHUNK_LOADER, ENTRY_PAGE, ScriptSources, VM_PART, VM_TAIL
    from snapshot import git

    def objects(commit):
        raw=git(repo,'ls-tree','-rz',commit,'--',ENTRY_PAGE,'js/config/manifest/scripts.parts',*VM_TAIL)
        return {path:(mode,oid) for head,path in
                (line.split('\t',1) for line in raw.decode().split('\0') if line)
                for mode,kind,oid in [head.split()] if kind=='blob' and mode in ('100644','100755')}

    old,new=objects(before),objects(after)
    if ENTRY_PAGE not in old:
        return dict(state='NO_PREDECESSOR_BOOT_PAGE',wholeAssessmentCarried=False)
    if old==new:
        return dict(state='BOUND_WRITTEN_INPUTS_UNCHANGED',wholeAssessmentCarried=False)
    roster={p for p in old if p in VM_TAIL or VM_PART.fullmatch(p)}
    def read(pin):
        oid=pin[1]
        if int(git(repo,'cat-file','-s',oid))>256*1024:
            return None
        try:
            return git(repo,'cat-file','blob',oid).decode('utf-8').splitlines()
        except UnicodeDecodeError:
            return None
    prior=read(old[ENTRY_PAGE])
    current=read(new[ENTRY_PAGE]) if ENTRY_PAGE in new else []
    if not prior or current is None:
        return dict(state='WRITTEN_BOOT_PAGE_UNAVAILABLE',wholeAssessmentCarried=False)

    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator
    evaluators=('tools/dex/advisory_query.py','tools/dex/asset_discovery.py','tools/dex/manifest_observations.py')
    try:
        records = git(repo,'ls-tree','-z',after,'--',*evaluators).decode().split('\0')
        pins = {path:dict(mode=mode,oid=oid) for head,path in
                (item.split('\t',1) for item in records if item)
                for mode,kind,oid in [head.split()] if kind=='blob'}
        for name in evaluators:
            require_evaluator(repo,pins,name)
    except PopulationEvaluatorUnavailable:
        return dict(state='EXACT_BOOT_EVALUATOR_UNAVAILABLE',wholeAssessmentCarried=False)
    from cell_review import canonical, sha
    delta=written_boot_registration_delta(prior,current,roster,set(new))
    ordinals={path:i for i,(path,valid) in enumerate(ScriptSources(prior).sources,1) if valid}
    if ENTRY_PAGE not in new:
        delta['state']='SUCCESSOR_BOOT_PAGE_UNAVAILABLE'
        for finding in (*delta.get('findings',()),*delta.get('successorAdditions',())):
            finding['state']='ENTRY_PAGE_NOT_TRACKED_REGULAR_FILE'
    for finding in (*delta.get('findings',()),*delta.get('orderChanges',())):
        path=finding['path']
        consumer=ENTRY_PAGE if path==ASSET_OWNER else ASSET_OWNER if path in VM_TAIL else CHUNK_LOADER
        relationship=dict(kind='WRITTEN_BOOT_REGISTRATION',page=ENTRY_PAGE,pageRevision=old[ENTRY_PAGE][1],
                          target=path,targetRevision=old[path][1],consumer=consumer,consumerRevision=old[consumer][1],
                          ordinal=ordinals[path])
        if peer:=finding.get('crossedPath'):
            relationship.update(crossedPath=peer,crossedRevision=old[peer][1],crossedOrdinal=ordinals[peer])
        finding['predecessorRelationship']=relationship
        finding['predecessorRelationshipSha256']=sha(canonical(relationship))
    def revision(name):
        return new[name][1] if name in new else None

    for addition in delta.get('successorAdditions',()):
        path=addition['path']
        relation=dict(kind='NEW_BOOT_PART_CANDIDATE',page=ENTRY_PAGE,pageRevision=revision(ENTRY_PAGE),
                      target=path,targetRevision=revision(path),ordinal=addition['ordinal'],
                      consumer=CHUNK_LOADER,consumerRevision=revision(CHUNK_LOADER))
        addition['successorRelationship']=relation
        addition['successorRelationshipSha256']=sha(canonical(relation))
    return dict(delta,predecessorPageRevision=old[ENTRY_PAGE][1],successorPageRevision=revision(ENTRY_PAGE),
                evaluatorPins=pins)


def boot_registration_reassessments(delta, earlier, current, verified_events):
    """Target an existing active cell without treating draft retirement as approval."""
    from manifest_observations import ENTRY_PAGE

    pending=[]
    for finding in (*delta.get('findings',()),*delta.get('orderChanges',()),*delta.get('successorAdditions',())):
        before=earlier.paths.get(finding['path'])
        target=current.paths.get(finding['path']) or current.paths.get(ENTRY_PAGE)
        if target is None or not (finding.get('predecessorRelationshipSha256') or finding.get('successorRelationshipSha256')):
            continue
        events=verified_events.get(before,())
        finding['cellLifecycleContext']=('VERIFIED_DRAFT_CELL_RETIREMENT' if 'retire' in events else
                                         'NO_BOUND_CELL_RETIREMENT')
        finding['relationshipRetirementAuthorityEstablished']=False
        finding['reassessmentCell']=target
        pending.append((target,current.rows[target]['path'],('written-boot-registration-recheck',
                         'written-boot-registration:'+finding['state'])))
    return tuple(pending)


def manifest_vm_file_uses(engineering, routes=None):
    result = {}
    for pin, evidence in sorted(engineering.items()):
        phase = evidence.get('assetVersionAudit', {}).get('manifestVmEvaluation', {})
        ranges = projected_manifest_order(phase,routes) if routes else {}
        for number, item in enumerate(phase.get('orderedSources', ()), 1):
            row = dict(reportSha256=pin, evaluationOrdinal=number, scope=phase['scope'])
            if item['path'] in ranges:
                row['rangeComparison'] = ranges[item['path']]
            result.setdefault((item['path'],item['revision']),[]).append(row)
    return result
