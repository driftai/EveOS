"""Discover bounded EveOS manifest roles from their exact consumer contracts."""

from collections import Counter
from html.parser import HTMLParser
import re

from snapshot import blob_prefixes

POLICY = 'tools/dex/manifest_observations.py'
ENTRY_PAGE = 'EveOS.html'
CHUNK_LOADER = 'js/config/manifest/scripts.js'
ASSET_OWNER = 'js/config/manifest.js'
PARTS_INIT = 'window.EveModuleManifestParts = window.EveModuleManifestParts || {};'
CHUNKS_INIT = 'window.EveModuleManifestScriptChunks = window.EveModuleManifestScriptChunks || [];'
CHUNK_START = PARTS_INIT + '\n' + CHUNKS_INIT + '\nwindow.EveModuleManifestScriptChunks.push('
STYLES_START = PARTS_INIT + '\nwindow.EveModuleManifestParts.styles = '
CHUNK_ASSEMBLY = (PARTS_INIT,CHUNKS_INIT,
    'window.EveModuleManifestParts.scripts = window.EveModuleManifestScriptChunks.reduce((allScripts, chunk) => {',
    'if (Array.isArray(chunk)) {','allScripts.push(...chunk);','}','return allScripts;','}, []);')
ASSET_ASSEMBLY = (PARTS_INIT,'window.EveModuleManifest = {',
    'scripts: Array.isArray(window.EveModuleManifestParts.scripts) ? [...window.EveModuleManifestParts.scripts] : [],',
    'styles: Array.isArray(window.EveModuleManifestParts.styles) ? [...window.EveModuleManifestParts.styles] : []','};')
REGULAR = ('100644','100755')
LITERAL = re.compile(r"""\s*(["'])([A-Za-z0-9_./ -]+\.(?:js|mjs|css)(?:\?v=[0-9a-f]{12})?)\1\s*(,|$)""")
ITEM = re.compile(r"""\s*(["'])([^"'\\\r\n]+)\1\s*(,|$)""")
HTTPS = re.compile(r'https://[a-zA-Z0-9.-]+(?::[0-9]+)?/[A-Za-z0-9_.~/%@+/-]+')
READERS = {
    'script-chunk': ('js/script-loader.js','3adba367c01f013853812550d253dac127a8b62a'),
    'stylesheet-catalog': ('js/style-loader.js','6575d8c3a0b95f63414033f1ffcc1284a32f2a9b'),
}
FLAG_INITIALIZER = ('(function () {','window.EveModuleManifestParts.scraperPartsReady = true;','})();')
INERT_SCRIPT_PARENTS = frozenset({'template','noscript','textarea','title','xmp','iframe','noembed','noframes','plaintext'})


class ScriptSources(HTMLParser):
    def __init__(self, lines):
        super().__init__()
        self.sources = []
        self.inert = []
        self.feed('\n'.join(lines))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in INERT_SCRIPT_PARENTS:
            self.inert.append(tag)
        if tag=='script' and not self.inert:
            valid = len(attrs)==1 and attrs[0][0]=='src'
            sources = [(value.split('?',1)[0],valid) for key,value in attrs if key=='src' and value]
            self.sources.extend(sources or [(None,False)])

    def handle_endtag(self, tag):
        if self.inert and self.inert[-1]==tag and tag!='plaintext':
            self.inert.pop()


def declaration_lines(lines):
    lines = [line.strip() for line in lines or () if line.strip() and not line.lstrip().startswith('//')]
    if lines and re.fullmatch(r'/\*[^*]*\*/',lines[0]):
        lines.pop(0)
    return tuple(lines)


def literal_assets(text, exact, extensions, *, external=False):
    if not text.startswith('[') or not text.endswith(']'):
        return ()
    assets,offset = [],0
    body = text[1:-1].strip()
    while offset<len(body):
        match = ITEM.match(body,offset)
        if not match:
            return ()
        literal = match[2]
        if external and HTTPS.fullmatch(literal):
            assets.append(literal)
            offset = match.end()
            continue
        target = literal.split('?',1)[0]
        if (not LITERAL.fullmatch(match[1]+literal+match[1]) or not target.endswith(extensions)
                or exact.get(target,{}).get('mode') not in REGULAR):
            return ()
        assets.append(target)
        offset = match.end()
    if len(assets)>512 or len(set(assets))!=len(assets):
        return ()
    return tuple(assets)


def declarations(exact, documents):
    if not documents.get(ENTRY_PAGE):
        return {}
    scripts = ScriptSources(documents[ENTRY_PAGE]).sources
    counts = {}
    for index,(path,valid) in enumerate(scripts):
        counts.setdefault(path,[]).append(index if valid else None)
    owners = ((ASSET_OWNER,ASSET_ASSEMBLY),(CHUNK_LOADER,CHUNK_ASSEMBLY))
    indexes = {path:row[0] for path,grammar in owners if len(row:=counts.get(path,[]))==1
               and row[0] is not None and declaration_lines(documents.get(path))==grammar}
    if ASSET_OWNER not in indexes:
        return {}
    observed = {}
    for path,lines in documents.items():
        if not lines or len(positions:=counts.get(path,[]))!=1 or positions[0] is None:
            continue
        if positions[0]>=indexes[ASSET_OWNER]:
            continue
        text = '\n'.join(declaration_lines(lines))
        if text.startswith(CHUNK_START) and text.endswith(');') and positions[0]<indexes.get(CHUNK_LOADER,-1)<indexes[ASSET_OWNER]:
            kind,owners = 'script-chunk',(CHUNK_LOADER,ASSET_OWNER)
            assets = literal_assets(text[len(CHUNK_START):-2],exact,('.js','.mjs'))
        elif text.startswith(STYLES_START) and text.endswith(';'):
            kind,owners = 'stylesheet-catalog',(ASSET_OWNER,)
            assets = literal_assets(text[len(STYLES_START):-1],exact,('.css',))
        else:
            continue
        if assets:
            observed[path] = dict(kind=kind,owners=owners,assets=assets)
    for path in [path for path,row in observed.items() if row['kind']=='stylesheet-catalog']:
        if sum(declaration_lines(lines)[:2]==declaration_lines(documents[path])[:2] for lines in documents.values())!=1:
            observed.pop(path,None)
    return observed


def boot_population(exact, documents, known):
    """Establish literal peer ownership within the inline-free assembly segment."""
    if not known:
        return {}
    registered = ScriptSources(documents[ENTRY_PAGE]).sources
    counts = Counter(path for path,_ in registered)
    names = [path for path,valid in registered if valid]
    chunk_inputs = names[:names.index(CHUNK_LOADER)] if CHUNK_LOADER in names else ()
    start = min(i for i,(path,_) in enumerate(registered) if path in known)
    end = next(i for i,(path,valid) in enumerate(registered) if path==ASSET_OWNER and valid)
    declarations, script_chunks, opaque = {}, {}, []
    for path,valid in registered[start:end]:
        if not valid or counts[path]!=1:
            opaque.append(path or 'inline-script')
            continue
        if path in known:
            declarations[path] = known[path]['assets']
            if known[path]['kind']=='script-chunk':
                script_chunks[path] = declarations[path]
            continue
        lines = declaration_lines(documents.get(path))
        text = '\n'.join(lines)
        if path==CHUNK_LOADER and lines==CHUNK_ASSEMBLY:
            continue
        if lines==(PARTS_INIT,CHUNKS_INIT,*FLAG_INITIALIZER):
            continue
        if text.startswith(CHUNK_START) and text.endswith(');') and path in chunk_inputs:
            assets = literal_assets(text[len(CHUNK_START):-2],exact,('.js','.mjs'),external=True)
            if assets:
                declarations[path] = assets
                script_chunks[path] = assets
                continue
        opaque.append(path)
    multiplicity = Counter(asset for assets in declarations.values() for asset in assets)
    dependencies = sorted({path for path,_ in registered[start:end] if path in exact})
    readers = {}
    for kind,(path,reviewed_oid) in READERS.items():
        if (counts[path]==1 and (path,True) in registered[end+1:]
                and exact.get(path,{}).get('oid')==reviewed_oid):
            readers[kind] = path
    # This is a written route, not a complete inventory of executable entry points.
    direct = {path:i+1 for i,(path,valid) in enumerate(registered[:start])
              if valid and counts[path]==1 and path.endswith('.js') and exact.get(path,{}).get('mode') in REGULAR}
    later = {asset:chunk for chunk,assets in script_chunks.items() for asset in assets
             if not counts[asset] and asset in exact and multiplicity[asset]==1}
    return dict(dependencies=dependencies,opaque=opaque,earlyScripts=direct,laterScripts=later,
                mixedScriptDeclarations={path:assets for path,assets in script_chunks.items() if path not in known},
                assetOwners={asset:[path for path,assets in declarations.items() if asset in assets]
                             for asset,count in multiplicity.items() if count>1},
                peerDeclarations=len(declarations),readers=readers)


def written_placement_subjects(path, groups, source, view, make_observation, producer_policy):
    """Expose verified positional prerequisites for bounded duplicate candidates, not substitutability."""
    from cohort_packet import ROLE_EVIDENCE_LIMIT

    if not groups or not hasattr(source,'asset_inventory'):
        return {},()
    boot = source.asset_inventory[1]
    reader = boot.get('readers',{}).get('script-chunk')
    if not reader or boot['opaque']:
        return {},()
    early,later = boot['earlyScripts'],boot['laterScripts']
    if path not in early and path not in later:
        return {},()
    peers = {view.rows[cid]['path'] for group in groups for cid in group['members']}
    pairs = [(path,peer) if path in early else (peer,path) for peer in sorted(peers)
             if peer in (later if path in early else early)]
    dependencies={POLICY,ENTRY_PAGE,ASSET_OWNER,reader,path,producer_policy,*boot['dependencies']}
    subjects={}
    for number,(first,second) in enumerate(pairs[:8],1):
        inputs=dependencies|{first,second}
        if len(inputs)>ROLE_EVIDENCE_LIMIT:
            break
        dependencies=inputs
        subjects[f'written-placement-{number}']=(ENTRY_PAGE,
            f'Placement pair {number}: compare the direct script tag with the pinned later manifest-loader route.',
            make_observation('PASS',f'{first} appears as direct script entry {early[first]}; '
                f'{second} is declared in {later[second]} for the later {reader} route. '
                'The later route cannot supply the earlier position; actual execution, caller needs and other routes are separate.'))
    return subjects,tuple(sorted(dependencies)) if subjects else ()


def inventory(repo, entries, exact, *, include_boot=False):
    index = {entry.path:entry for entry in entries if entry.mode in REGULAR}
    entry = index.get(ENTRY_PAGE)
    if entry is None:
        return ({},{}) if include_boot else {}
    cap = 256 * 1024
    text = blob_prefixes(repo,[entry],limit=cap,prefix_lines=None)
    lines = text.get(entry.oid,(None,))[0]
    if lines is None:
        return ({},{}) if include_boot else {}
    declared = {path for path,_ in ScriptSources(lines).sources if path is not None}
    inputs = [index[path] for path in sorted(declared & index.keys()) if path.endswith(('.js','.mjs'))]
    values = blob_prefixes(repo,inputs,limit=cap,prefix_lines=None)
    documents = {row.path:values.get(row.oid,(None,))[0] for row in inputs}
    documents[ENTRY_PAGE]=lines
    known = declarations(exact,documents)
    return (known,boot_population(exact,documents,known)) if include_boot else known


def asset_use_candidates(path, exact, known, boot):
    """Invert only established written declarations; no loading or use is inferred."""
    for owner, declaration in sorted(known.items()):
        assets=declaration['assets']
        if path not in assets or path not in exact:
            continue
        reader=boot.get('readers',{}).get(declaration['kind'])
        dependencies=(ENTRY_PAGE,owner,*declaration['owners'],POLICY)+((reader,) if reader else ())
        yield dict(scope='WRITTEN_BOOT_ASSET_DECLARATION',asset=path,assetObject=exact[path],
                   bootPage=ENTRY_PAGE,declaration=owner,ordinal=assets.index(path)+1,reader=reader,
                   duplicateDeclaredOwners=boot.get('assetOwners',{}).get(path,[]),
                   dependencies={item:exact[item] for item in dependencies},
                   runtimeLoadingEstablished=False,wholeClauseCarried=False)
    reader=boot.get('readers',{}).get('script-chunk')
    mixed=boot.get('laterScripts',{}).get(path)
    assets=boot.get('mixedScriptDeclarations',{}).get(mixed,())
    if reader and not boot.get('opaque') and path in exact and path in assets:
        dependencies={path,ENTRY_PAGE,mixed,CHUNK_LOADER,ASSET_OWNER,POLICY,reader,*boot['dependencies']}
        yield dict(scope='WRITTEN_BOOT_ASSET_DECLARATION',asset=path,assetObject=exact[path],
                   bootPage=ENTRY_PAGE,declaration=mixed,ordinal=assets.index(path)+1,reader=reader,
                   declarationKind='MIXED_LITERAL_CHUNK_LOCAL_TARGET',duplicateDeclaredOwners=[],
                   dependencies={item:exact[item] for item in sorted(dependencies)},
                   runtimeLoadingEstablished=False,wholeClauseCarried=False)


def written_asset_use_subjects(path, source, observation):
    """Turn an exact written route into a bounded Dead File subject, never current use."""
    if not hasattr(source,'asset_inventory'):
        return {},()
    known,boot=source.asset_inventory
    if not boot or boot.get('opaque'):
        return {},()
    subjects,dependencies={},set()
    for witness in asset_use_candidates(path,source.exact,known,boot):
        if not witness['reader'] or witness['duplicateDeclaredOwners']:
            continue
        required=dependencies|set(witness['dependencies'])|set(boot['dependencies'])|{path}
        if len(required)>48:
            break
        dependencies=required
        subject=f'written-boot-role-{len(subjects)+1}'
        owner=witness['declaration']
        subjects[subject]=(owner,'Verify the exact tracked target in the written boot declaration and reader route.',
            observation('PASS',f"{owner} declares this tracked target at literal position {witness['ordinal']} for "
                               f"{witness['reader']}. Execution, usefulness and complete consumers remain unverified."))
    return subjects,tuple(sorted(dependencies))


_QUALIFICATION_EXECUTION = ('tools/qualification/eveos_timed_qualification_execution.py',
                            'ee5de262478b18b46dbb7fc72ba110932b0809e7')
_CATALOG_EXECUTION = {
    'tools/fixtures/catalog.json': (
        'f2fb036835bb4ea3a635b5e23272ce0d52ee5040', 'finite-adapter-dispatch',
        "The fixture runner validates a finite adapter set, then dispatches its own implementation and applies lane or policy settings.",
        (('tools/fixtures/run.py','bee25ac074670f6bff93414828fca71a87616d51'),)),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        '24a8e53d5d029cb4a65776f19b34668a447b96e2', 'npm-script-selection',
        "The manifest owner validates gate script names against package scripts and turns them into npm argv; the timed runner owns execution.",
        (('tools/qualification/eveos_qualification_manifest.py','9e2651922ec97b4bcd6254cbb7bd71da9aac935a'),
         ('package.json','4cc799efa0417f397c0f2de78fdb6560e09a9ce5'),_QUALIFICATION_EXECUTION)),
    'tools/dex/qualification_observations.json': (
        '13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0', 'fixture-entry-and-capture-policy',
        "The capture owner requires exact entry agreement and an allowed collector; the browser and timed readers bind sources and capture expectations.",
        (('tools/dex/qualification_capture.py','ce88a74673b3741dddd74f3d1a8e53d49a20d7ab'),
         ('tools/dex/qualification_browser_capture.cjs','126dbae6aec48e9121d68fdae3d9e468f366dfca'),
         _QUALIFICATION_EXECUTION)),
}

# Each subject labels one directly evidenced consumer role, not the catalog's
# total field denominator. Qualified peers may interpret the same field differently.
_CATALOG_FIELDS = {
    'tools/fixtures/catalog.json': (
        (0,'execution-selection','adapter, lane, policy, count',
         'Select supported runner branches and inputs to their owned implementations.'),
        (0,'selection-filters','profiles, capabilities, cost',
         'Select fixture groups or enforce heavy-run opt-in.'),
        (0,'expected-outcome','expected',
         'Check browser, selection, profile and crash observation counts.'),
    ),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        (0,'command-selection','gates[].script, gates[].legacyScript',
         'Resolve registered npm commands; legacyScript also participates in legacy parity checking.'),
        (0,'gate-order-and-resources','gates[].dependsOn, gates[].resources, gates[].category',
         'Validate the dependency graph and project scheduling inputs into gate specifications.'),
        (0,'required-field-presence','gates[].sourcePatterns',
         'Require presence during manifest validation; interpretation of its values remains unestablished.'),
    ),
    'tools/dex/qualification_observations.json': (
        (0,'invocation-agreement','entry, collector','Require agreement with the invoked entry and supported Python/Node collector.'),
        (0,'python-capture-configuration','compilerAnnotations','Select the compiler annotation flag for Python tracing.'),
        (1,'browser-capture-configuration','statementPoints','Request browser statement-point evidence only when explicitly true.'),
        (2,'timed-capture-expectation','gate, marker','Select registrations for a gate and derive expected markers, not receipt evidence.'),
    ),
}


def manifest_file_subjects(path, kind, source, observation):
    if kind=='dead-file':
        return written_asset_use_subjects(path,source,observation)
    if kind!='dead-code' or path not in _CATALOG_EXECUTION or not hasattr(source,'exact'):
        return {},()
    revision,role,reason,consumers=_CATALOG_EXECUTION[path]
    if not all(source.exact.get(anchor)==dict(mode='100644',oid=oid)
               for anchor,oid in ((path,revision),*consumers)):
        return {},()
    subjects = {
        'declared-execution-boundary':(
            consumers[0][0], 'Check how the exact configuration participates in selecting or observing execution.',
            observation('PASS',f"Bounded consumer contract ({role}): {reason}")),
        'remaining-executable-applicability':(
            path, 'Establish the executable population, including any other interpreters or expression-bearing fields.',
            observation('UNKNOWN','The scoped dispatch evidence neither measures runtime statements nor proves there are no other consumers.')),
    }
    for owner,key,fields,usage in _CATALOG_FIELDS[path]:
        subjects[key]=(consumers[owner][0], f"Check the bounded reader responsibility for {fields}.",
                       observation('PASS',usage))
    return subjects,(POLICY,*(anchor for anchor,_ in consumers))


# Reviewed owners of the read-only command, version applicability and graph.
# A changed owner needs review before the same attribution can be made.
AUDIT_RUNNER = 'tools/qualification/eveos_timed_qualification_execution.py'
AUDIT_INPUTS = {
    'package.json':'4cc799efa0417f397c0f2de78fdb6560e09a9ce5',
    'tools/audit/runtime-asset-graph.js':'6cfdf7657bafd89cc0d37b0e43ff7e606f71ea85',
    'tools/audit/sync-runtime-asset-versions.js':'d43094b358f5ccb8a8fb5ba206714beae8b9ed03',
    AUDIT_RUNNER:'128ab1d18da91f81f141322ca51e181c8b67f1f7',
}

# Query only the graph owner. Never execute the version audit here.
GRAPH_QUERY = """
const a = require('./tools/audit/runtime-asset-graph.js');
const paths = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const {graph, reachable} = a.buildReachabilityGraph();
const rows = paths.map(p => [p, a.collectAssetLiterals(a.read(p)).map(l =>
    [l.valueStart, l.value, a.resolveReference(p, l.value)])]);
process.stdout.write(JSON.stringify({graph:[...graph], reachable:[...reachable], rows}));
"""


def sealed_asset_count(raw, digest):
    from cell_review import require, sha
    require(sha(raw)==digest, 'Shared guardrails log digest differs')
    markers=[line for line in raw.splitlines() if b'RUNTIME_ASSET_VERSIONS_' in line]
    match=len(markers)==1 and re.fullmatch(rb'RUNTIME_ASSET_VERSIONS_OK \(([1-9][0-9]{0,7}) assets checked\)',markers[0])
    require(match,'Expected one exact asset-version success marker')
    return int(match[1])


def checked_relationships(data, known, objects, count):
    from pathlib import PurePosixPath
    from cell_review import canonical, require, sha
    graph, reachable, rows = data['graph'], set(data['reachable']), data['rows']
    nodes={path for path,_ in graph}
    require(len(nodes)==len(graph)==count and nodes<=reachable<=objects.keys()
            and all(set(edges)<=reachable for _,edges in graph),'Asset graph extent differs')
    require(known and len(rows)==len(known) and {p for p,_ in rows}==known.keys()<=nodes,
            'Declaration inventory differs from checked graph')
    def digest(items):
        return sha(canonical(items).rstrip(b'\n'))
    declarations=[]
    edges=dict(graph)
    for path, literals in rows:
        targets=[target for _,_,target in literals]
        require(targets and tuple(targets)==tuple(known[path]['assets']) and sorted(set(targets))==edges[path]
                and all(t in reachable and PurePosixPath(t).suffix.lower() in ('.js','.mjs','.css') for t in targets),
                'Declaration references differ from versioned graph targets')
        checked=[[offset,value,target,objects[target]] for offset,value,target in literals]
        declarations.append(dict(path=path,revision=objects[path],checked=len(checked),
                                 relationshipsSha256=digest(checked)))
    return dict(transformed=count,reachable=len(reachable),declarations=declarations,
                graphSha256=digest([[p,objects[p],refs] for p,refs in sorted(graph)]),
                checked=sum(d['checked'] for d in declarations),skipped=0)


def asset_audit_receipt(repo, head, report_path, guard):
    """Only called after verified affected selection, on the installed clean snapshot."""
    import os
    import subprocess
    import json
    from cell_review import canonical, read_bounded, require
    from snapshot import git, snapshot
    if guard.get('qualificationNpmScript')!='test:guardrails:shared' or 'logSha256' not in guard:
        return None
    command=guard.get('commandEvidence',{})
    argv=['npm.cmd' if os.name=='nt' else 'npm','run','--silent','test:guardrails:shared']
    if 'commandEvidence' in guard and command!={'logicalArgv':argv}:
        return None
    log=report_path.absolute().with_name('guardrails.log')
    root=repo.resolve()
    if (report_path.name!='report.json' or log.parent.parent!=root/'data/runtime/smoke-results/timed-qualification'
            or not log.parent.name.startswith('affected-') or not log.exists()):
        return None
    require(guard.get('log')==str(log.relative_to(root)),'Guardrails log belongs to another run')
    count=sealed_asset_count(read_bounded(log),guard['logSha256'])
    commit,_,entries=snapshot(root)
    objects={e.path:e.oid for e in entries if e.mode in ('100644','100755')}
    inputs=dict(AUDIT_INPUTS,**{AUDIT_RUNNER:'ce37ebed6980c9abef73eba2af13c3ec996464c2'}) if command else AUDIT_INPUTS
    if commit!=head or any(objects.get(p)!=oid for p,oid in inputs.items()):
        return None
    for p in inputs:
        require(read_bounded(root/p).replace(b'\r\n',b'\n')==git(root,'show',head+':'+p).replace(b'\r\n',b'\n'),
                'Asset audit owner differs from Git')
    scripts=json.loads(git(root,'show',head+':package.json'))['scripts']
    require(scripts['test:guardrails:shared'].split(' && ').count('npm run --silent audit:asset-versions')==1
            and scripts['audit:asset-versions']=='node tools/audit/sync-runtime-asset-versions.js',
            'Shared audit command differs')
    known=inventory(root,entries,{e.path:dict(mode=e.mode,oid=e.oid) for e in entries})
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','NODE_'))}
    data=json.loads(subprocess.check_output(['node','-e',GRAPH_QUERY],input=canonical(sorted(known)),
                                            cwd=root,env=env,timeout=60))
    require(git(root,'rev-parse','HEAD').strip()==head.encode() and not git(root,'status','--porcelain','-z'),
            'Source changed during asset attribution')
    return dict(scope='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY',executions=1,logSha256=guard['logSha256'],
                commandAttestation='BOUND_EXECUTED_ARGV' if command else 'UNKNOWN_HISTORICAL_ARGV',
                inputs=inputs,**checked_relationships(data,known,objects,count))
