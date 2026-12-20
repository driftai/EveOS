"""Discover bounded EveOS manifest roles from their exact consumer contracts."""

from collections import Counter
from html.parser import HTMLParser
import re

from snapshot import blob_prefixes
from asset_discovery import manifest_vm_file_uses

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
        self.unsupported = False
        self.feed('\n'.join(lines))
        self.close()
        # Do not infer a repository route through URL resolution or platform aliases.
        paths = {p for p,_ in self.sources if p}
        if self.unsupported or len(paths)!=len({p.casefold() for p in paths}):
            self.unsupported = True
            self.sources = [(p,False) for p,_ in self.sources]

    def handle_starttag(self, tag, attrs):
        if tag in INERT_SCRIPT_PARENTS:
            self.inert.append(tag)
        if self.inert:
            return
        if tag=='base' and any(key=='href' for key,_ in attrs):
            self.unsupported = True
        if tag=='script':
            valid = len(attrs)==1 and attrs[0][0]=='src'
            sources = [(value.split('?',1)[0],valid) for key,value in attrs if key=='src' and value]
            for path,_ in sources:
                if not re.fullmatch(r'[A-Za-z0-9_./-]+',path) or any(
                        part.endswith('.') or not part for part in path.split('/')):
                    self.unsupported = True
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


def assembly_positions(scripts, documents):
    counts = {}
    for index,(path,valid) in enumerate(scripts):
        counts.setdefault(path,[]).append(index if valid else None)
    owners = ((ASSET_OWNER,ASSET_ASSEMBLY),(CHUNK_LOADER,CHUNK_ASSEMBLY))
    return counts,{path:row[0] for path,grammar in owners if len(row:=counts.get(path,[]))==1
                   and row[0] is not None and declaration_lines(documents.get(path))==grammar}


def declarations(exact, documents, *, scripts=None):
    if scripts is None:
        scripts = ScriptSources(documents.get(ENTRY_PAGE) or ()).sources
    counts,indexes = assembly_positions(scripts,documents)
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
        if sum('\n'.join(declaration_lines(documents.get(owner))).startswith(STYLES_START) for owner,_ in scripts[:indexes[ASSET_OWNER]])!=1:
            observed.pop(path,None)
    return observed


def boot_population(exact, documents, known, *, registered=None):
    """Establish literal peer ownership within the inline-free assembly segment."""
    if registered is None:
        registered = ScriptSources(documents.get(ENTRY_PAGE) or ()).sources
    slots,indexes = assembly_positions(registered,documents)
    if ASSET_OWNER not in indexes:
        return {}
    counts = Counter({path:len(positions) for path,positions in slots.items()})
    end,loader = indexes[ASSET_OWNER],indexes.get(CHUNK_LOADER,-1)
    chunk_inputs = {path for path,valid in registered[:loader] if valid} if 0<=loader<end else set()
    parts = CHUNK_LOADER.removesuffix('.js') + '.parts/'
    # Registration determines the candidate segment even when no declaration parses.
    candidates = [i for i,(path,_) in enumerate(registered[:end]) if path in known or
                  path and path.startswith(parts) and '/' not in path[len(parts):] and path.endswith('.js')]
    if not candidates: return {}
    start = min(candidates)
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
                orderedDeclarations=list(declarations),
                mixedScriptDeclarations={path:assets for path,assets in script_chunks.items() if path not in known},
                assetOwners={asset:[path for path,assets in declarations.items() if asset in assets]
                             for asset,count in multiplicity.items() if count>1},
                peerDeclarations=len(declarations),readers=readers)


def asset_reader_boundary(known, population):
    reader=population['readers'].get(known['kind'])
    overlap={asset:population['assetOwners'][asset] for asset in known['assets'] if asset in population['assetOwners']}
    return reader,overlap,bool(reader and not overlap and not population['opaque'])


def inventory(repo, entries, exact, *, include_boot=False):
    index = {entry.path:entry for entry in entries if entry.mode in REGULAR}
    def read(rows):
        return blob_prefixes(repo,rows,limit=256*1024,prefix_lines=None)
    entry = index.get(ENTRY_PAGE)
    lines = read([entry]).get(entry.oid,(None,))[0] if entry else None
    if lines is None:
        return ({},{}) if include_boot else {}
    scripts = ScriptSources(lines).sources
    declared = {path for path,_ in scripts if path is not None}
    inputs = [index[path] for path in sorted(declared & index.keys()) if path.endswith(('.js','.mjs'))]
    values = read(inputs)
    documents = {row.path:values.get(row.oid,(None,))[0] for row in inputs}
    documents[ENTRY_PAGE]=lines
    known = declarations(exact,documents,scripts=scripts)
    return (known,boot_population(exact,documents,known,registered=scripts)) if include_boot else known


def asset_use_candidates(path, exact, known, boot):
    """Invert only established written declarations; no loading or use is inferred."""
    if path not in exact:
        return
    peers=boot.get('dependencies',())
    def witness(owner,assets,reader,dependencies,**extra):
        inputs={ENTRY_PAGE,owner,POLICY,*peers,*dependencies}
        if reader:
            inputs.add(reader)
        return dict(scope='WRITTEN_BOOT_ASSET_DECLARATION',asset=path,assetObject=exact[path],
                    bootPage=ENTRY_PAGE,declaration=owner,ordinal=assets.index(path)+1,reader=reader,
                    duplicateDeclaredOwners=boot.get('assetOwners',{}).get(path,[]),
                    ownershipPopulation='OPAQUE' if boot.get('opaque') else 'LITERAL_PEERS' if peers else 'UNKNOWN',
                    dependencies={item:exact[item] for item in sorted(inputs)},
                    runtimeLoadingEstablished=False,wholeClauseCarried=False,**extra)

    readers=boot.get('readers',{})
    for owner,row in sorted(known.items()):
        if path in row['assets']:
            yield witness(owner,row['assets'],readers.get(row['kind']),row['owners'])
    mixed=boot.get('laterScripts',{}).get(path)
    assets=boot.get('mixedScriptDeclarations',{}).get(mixed,())
    if readers.get('script-chunk') and not boot.get('opaque') and path in assets:
        yield witness(mixed,assets,readers['script-chunk'],(path,CHUNK_LOADER,ASSET_OWNER),
                      declarationKind='MIXED_LITERAL_CHUNK_LOCAL_TARGET')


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


def manifest_file_subjects(path, kind, source, observation):
    if kind=='dead-file':
        return written_asset_use_subjects(path,source,observation)
    from markdown_npm_evidence import profile_subjects
    if (profile:=profile_subjects(path,kind,source,observation))[0]:
        return profile
    if kind=='outdated-code':
        if path=='tools/fixtures/catalog.json':
            from catalog_observations import fixture_retention_subjects
            return fixture_retention_subjects(path,source,observation)
        from markdown_reference_evidence import qualification_history_subjects
        return qualification_history_subjects(path,source,observation)
    from catalog_observations import catalog_subjects, field_subjects
    if kind=='contract-divergence':
        return field_subjects(path,source,observation)
    subjects,inputs=catalog_subjects(path,kind,source,observation)
    return subjects,(*inputs,POLICY) if inputs else ()

# Reviewed owners of the read-only command, version applicability and graph.
# A changed owner needs review before the same attribution can be made.
AUDIT_RUNNER = 'tools/qualification/eveos_timed_qualification_execution.py'
AUDIT_INPUTS = {
    'package.json':'4cc799efa0417f397c0f2de78fdb6560e09a9ce5',
    'tools/audit/runtime-asset-graph.js':'6cfdf7657bafd89cc0d37b0e43ff7e606f71ea85',
    'tools/audit/sync-runtime-asset-versions.js':'d43094b358f5ccb8a8fb5ba206714beae8b9ed03',
    AUDIT_RUNNER:'128ab1d18da91f81f141322ca51e181c8b67f1f7',
}
VM_AUDIT_INPUTS = {
    'tools/audit/runtime-asset-graph.js':'ca105fd161b8cd5b7c82077e6e924b19e79a9c02',
    'tools/audit/sync-runtime-asset-versions.js':'da5a76c78f7142bfb8348e66ee456251344724f7',
}
COMMAND_INPUTS = {**AUDIT_INPUTS,AUDIT_RUNNER:'45975f74aab981e784fdb28f54894508f80c0c08'}
COMMAND_VM_INPUTS = {**COMMAND_INPUTS,**VM_AUDIT_INPUTS}
NAMED_VM_INPUTS = {**AUDIT_INPUTS,**VM_AUDIT_INPUTS,
    AUDIT_RUNNER:'7b09da3ac3a808af28855c5306c835461e5ccb01',
    'tools/qualification/eveos_named_unittest.py':'44863e83e08fb103a9067bfff4e52f0f11798396'}
# Strict configuration intake adds exact loader and fixture-catalog dependencies.
STRICT_VM_COMMON = {**NAMED_VM_INPUTS,AUDIT_RUNNER:'520d81764c804a5c63d7f1e15a021264efaf7199',
    'tools/dex/qualification_observations.json':'731fcfc0f2e72a2016f122188db958babedcfc72'}
QUAL_MANIFEST = 'tools/qualification/eveos_qualification_manifest.py'
STRICT_LANDED_VM = {**STRICT_VM_COMMON,QUAL_MANIFEST:'f2e028b6efeb5510efe53dcffb545db042ca99bd'}
STRICT_BATCH_VM = {**STRICT_VM_COMMON,QUAL_MANIFEST:'771423c35a7ee1ef6c4f329f63afb447f0e0f3dd',
    'tools/qualification/eveos_named_unittest.py':'8e6895bc381686635644c1e24f8cdfe93422324e'}
BOOT_PREREQUISITE_VM = {**STRICT_BATCH_VM,
    'tools/audit/runtime-asset-graph.js':'73ecb796e33a3a4d7ef1f29f2ff66cb58b9145f0',
    'tools/audit/sync-runtime-asset-versions.js':'1fde3b8228274dcc740dc40a911d418fe6088a9c'}
VM_AUDITS = (NAMED_VM_INPUTS,COMMAND_VM_INPUTS,STRICT_LANDED_VM,STRICT_BATCH_VM,BOOT_PREREQUISITE_VM)
BOUND_AUDITS = (*VM_AUDITS,COMMAND_INPUTS)
VM_MARKER = b'RUNTIME_ASSET_MANIFEST_VM_V1 '
VM_TAIL = (CHUNK_LOADER,'js/config/manifest/styles.js',ASSET_OWNER)
VM_PART = re.compile(r'js/config/manifest/scripts\.parts/[^/]+\.js')
def checked_vm_evaluation(raw, objects, page):
    from cell_review import require
    import json
    markers = [line for line in raw.splitlines() if line.startswith(VM_MARKER)]
    if not markers:
        return None
    require(len(markers)==1 and len(markers[0])<=8192,'Ambiguous native manifest VM marker')
    rows = json.loads(markers[0][len(VM_MARKER):])
    require(isinstance(rows,list) and 3<len(rows)<=64 and all(isinstance(row,list) and len(row)==2
            and all(isinstance(x,str) for x in row) for row in rows),'Invalid native manifest VM payload')
    names = [path for path,_ in rows]
    parts = {path for path in objects if VM_PART.fullmatch(path)}
    require(len(names)==len(set(names)) and tuple(names[-3:])==VM_TAIL and set(names[:-3])==parts
            and all(objects.get(path)==oid for path,oid in rows),'Native manifest VM source identity or population differs')
    parsed = ScriptSources(page)
    written = [path for path,valid in parsed.sources if valid and path in parts]
    ambiguous = parsed.unsupported or any(p in parts and not valid for p,valid in parsed.sources)
    state = ('UNSUPPORTED_WRITTEN_REGISTRATION' if ambiguous else
             'DIFFERENT_WRITTEN_POPULATION' if len(written)!=len(parts) or set(written)!=parts else
             'MATCH' if names[:-3]==written else 'DIFFERENT_WRITTEN_ORDER')
    return dict(scope='NATIVE_ASSET_AUDIT_VM_SOURCE_ONLY',binding='EXACT_EVALUATED_GIT_BLOB',
                orderedSources=[dict(path=path,revision=oid) for path,oid in rows],
                writtenBrowser=dict(status=state,revision=objects[ENTRY_PAGE],orderedParts=written),
                statementTrace=False,operandTrace=False,browserExecution=False)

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
def bound_asset_audit_inputs(objects, *, command):
    return next((pins for pins in (BOUND_AUDITS if command else (AUDIT_INPUTS,))
                 if all(objects.get(p)==oid for p,oid in pins.items())),None)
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
    raw_log=read_bounded(log)
    count=sealed_asset_count(raw_log,guard['logSha256'])
    commit,_,entries=snapshot(root)
    objects={e.path:e.oid for e in entries if e.mode in ('100644','100755')}
    inputs=bound_asset_audit_inputs(objects,command=bool(command))
    if commit!=head or inputs is None:
        return None
    uses_vm=inputs in VM_AUDITS
    for p in inputs:
        require(read_bounded(root/p).replace(b'\r\n',b'\n')==git(root,'show',head+':'+p).replace(b'\r\n',b'\n'),
                'Asset audit owner differs from Git')
    scripts=json.loads(git(root,'show',head+':package.json'))['scripts']
    require(scripts['test:guardrails:shared'].split(' && ').count('npm run --silent audit:asset-versions')==1
            and scripts['audit:asset-versions']=='node tools/audit/sync-runtime-asset-versions.js',
            'Shared audit command differs')
    phase=checked_vm_evaluation(raw_log,objects,git(root,'show',head+':'+ENTRY_PAGE).decode('utf-8-sig').splitlines()) if uses_vm else None
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','NODE_'))}
    unavailable=False
    try:
        known=inventory(root,entries,{e.path:dict(mode=e.mode,oid=e.oid) for e in entries})
        data=json.loads(subprocess.check_output(['node','-e',GRAPH_QUERY],input=canonical(sorted(known)),cwd=root,env=env,timeout=60))
    except (OSError, subprocess.SubprocessError, UnicodeError, json.JSONDecodeError):
        unavailable=True  # Optional relationship enrichment, never a seal or source-stability waiver.
    require(git(root,'rev-parse','HEAD').strip()==head.encode() and not git(root,'status','--porcelain','-z'),
            'Source changed during asset attribution')
    if unavailable:
        return dict(scope='SHARED_ASSET_MANIFEST_VM_ONLY',manifestVmEvaluation=phase,assetRelationshipsEstablished=False,
                    logSha256=guard['logSha256'],inputs=dict(inputs),commandAttestation='BOUND_EXECUTED_ARGV') if phase else None
    return dict(**({'manifestVmEvaluation':phase} if phase else {}),scope='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY',executions=1,logSha256=guard['logSha256'],
                commandAttestation='BOUND_EXECUTED_ARGV' if command else 'UNKNOWN_HISTORICAL_ARGV',
                inputs=dict(inputs),**checked_relationships(data,known,objects,count))
