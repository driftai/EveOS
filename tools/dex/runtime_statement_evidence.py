"""Capture and verify fixture-bound producer evidence for native statement units."""
from bisect import bisect_left
from collections import defaultdict
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from runtime_python_trace import (DEX_TEST_PATTERNS as DISCOVERY_SUBSETS, capture_environment,
                                  match as match_python, verify_capture_environment)
from snapshot import git
SCHEMA = 'eveos.dex.runtime-statement-evidence.v1'
COLLECTOR = 'tools/dex/runtime_statement_evidence.py'
PYTHON = 'tools/dex/runtime_python_trace.py'
NODE = 'tools/dex/runtime_js_runner.cjs'
PYTHON_SUBSETS = {**DISCOVERY_SUBSETS, 'dex-renderer-direct-launcher':'@renderer-direct-launcher-v1', 'dex-renderer-continue-transfer':'@renderer-continue-transfer-v1'}
PYTHON_FIXTURES = {'dex-native':'tools/dex','fixture-catalog':'tools/fixtures',**dict.fromkeys(PYTHON_SUBSETS,'tools/dex')}
QUICK_PINS = 'quick-pins-live-first-context'
QUICK_PINS_VM = frozenset('js/modules/features/quick-pins/quick-pins.'+name for name in
    ('core.base.js','core.store.js','core.context.js','core.actions.js','core.js','main.presentation.js','main.collection.js','main.js'))
NODE_FIXTURES = {
    QUICK_PINS:'tools/smoke/quick_pins_live_first_context_smoke.js',
    'held-store-generation':'tools/smoke/held_store_generation_smoke.cjs',
    'active-store-generation':'tools/smoke/active_store_generation_smoke.cjs',
    'workspace-metadata-settlement':'tools/smoke/workspace_metadata_settlement_smoke.cjs',
}
NODE_LAUNCH_FAILURES = {
    'held-store-launch-refused':('held-store-generation','HELD_STORE_GENERATION_FAIL'),
    'active-store-launch-refused':('active-store-generation','ACTIVE_STORE_GENERATION_FIXTURE_FAIL'),
    'workspace-metadata-launch-refused':('workspace-metadata-settlement','WORKSPACE_METADATA_SETTLEMENT_FAIL'),
}
NODE_FIXTURES.update({name:NODE_FIXTURES[base] for name,(base,_) in NODE_LAUNCH_FAILURES.items()})
LAUNCH_FAULT = dict(fixtureExitCode=1,fixtureFault='missing-owned-browser-install')
CALLBACK_INPUTS = {'workspace-metadata-settlement': {'tools/fixtures/storage/indexeddb_contracts.cjs',
                                                    'tools/fixtures/storage/workspace_metadata_inputs.cjs',
                                                    'tools/fixtures/storage/workspace_metadata_isolation.cjs'}}
FIXTURE_INPUTS = {'active-store-generation': {'tools/fixtures/storage/statement_protocol_controls.cjs'},
                  'workspace-metadata-settlement': {'js/modules/features/scraper/storage/storage-manager.js',
                        'js/modules/features/scraper/storage/cache-core-components/cc-maintenance.js'}}
NODE_INPUTS = (
    'package.json','package-lock.json','js/modules/core/indexeddb-selection-promotion.js',
    'js/modules/core/indexeddb-store.js','js/modules/core/storage.runtime.shared.js',
    'js/modules/core/storage.runtime.backend.js','js/modules/core/storage.runtime.io.js',
    'js/modules/core/workspace-metadata-guard.js','js/modules/core/storage.load.js',
    'tools/dex/qualification_browser_capture.cjs','tools/dex/qualification_observations.json',
    'tools/fixtures/storage/statement_coverage.cjs','tools/fixtures/storage/statement_points.cjs',
    'tools/fixtures/storage/statement_callbacks.cjs',
    'tools/fixtures/storage/indexeddb_contracts.cjs',
)
def callback_sources(fixture):
    return ({NODE_FIXTURES[fixture],*CALLBACK_INPUTS.get(fixture,())}
            if fixture in NODE_FIXTURES and fixture not in NODE_LAUNCH_FAILURES else set())
def regular(entries):
    return {e.path:e for e in entries if e.mode in ('100644','100755') and e.kind=='blob'}
def fixture_files(fixture, exact):
    if fixture in PYTHON_FIXTURES:
        if fixture=='dex-renderer-continue-transfer':
            from runtime_continue import validate_inventory
            validate_inventory(exact)
        if fixture=='dex-renderer-direct-launcher':
            from runtime_launcher import validate_inventory
            validate_inventory(exact)
        prefix = PYTHON_FIXTURES[fixture]+'/'
        paths = {p for p in exact if p.startswith(prefix) and p.endswith(('.py','.cjs','.json'))}
        return paths|{COLLECTOR,PYTHON}
    require(fixture in NODE_FIXTURES,'Runtime evidence requires a registered fixture')
    if fixture==QUICK_PINS:
        require(getattr(exact.get(NODE_FIXTURES[fixture]),'oid',None)=='b06317211142116c4f833b71f556c078e447e3de','Quick Pins VM manifest owner changed')
        return {NODE_FIXTURES[fixture],COLLECTOR,NODE,*QUICK_PINS_VM}
    fixture = NODE_LAUNCH_FAILURES.get(fixture,(fixture,None))[0]
    return {NODE_FIXTURES[fixture],COLLECTOR,NODE,*NODE_INPUTS,*FIXTURE_INPUTS.get(fixture,()),
            *CALLBACK_INPUTS.get(fixture,())}
def working_source(repo, entry):
    local = repo/entry.path
    # Path equality folds case on Windows, but Git cells retain exact path spelling.
    require(str(local.resolve())==str(local) and local.is_file(),'Runtime source is redirected: '+entry.path)
    committed = git(repo,'cat-file','blob',entry.oid)
    raw = local.read_bytes()
    require(raw.replace(b'\r\n',b'\n')==committed.replace(b'\r\n',b'\n'),
            'Runtime source differs from the exact committed object: '+entry.path)
    return local,raw,committed
def utf16_size(text):
    return len(text.encode('utf-16-le'))//2
def convert_ranges(ranges, executed, committed):
    """Translate only exact source or a CRLF checkout of the same source."""
    require(executed.replace('\r\n','\n')==committed.replace('\r\n','\n'),
            'Instrumented source text differs from the statement source')
    if executed==committed:
        return sorted({tuple(pair) for pair in ranges})
    require('\r\n' not in committed,'Unsupported line-ending conversion in runtime mapping')
    offsets, start, offset = [],0,0
    while (index:=executed.find('\r\n',start))!=-1:
        offset += utf16_size(executed[start:index])
        offsets.append(offset + 1)  # Only the boundary between CR and LF has no equivalent.
        offset += 2
        start = index+2
    return sorted({(kind,start-bisect_left(offsets,start),end-bisect_left(offsets,end))
                   for kind,start,end in ranges if start not in offsets and end not in offsets})
def callback_events(records, source):
    raw = source.encode('utf-16-le')
    events = []
    spans = set()
    require(isinstance(records,list) and len(records)<=256,'Invalid page callback inventory')
    for row in records:
        start,end = row['start'],row['end']
        require(type(start) is int and type(end) is int and 0<=start<end<=len(raw)//2
                and (start,end) not in spans,'Invalid or duplicate page callback span')
        spans.add((start,end))
        piece = raw[2*start:2*end].decode('utf-16-le')
        require(sha(piece.encode('utf-8'))==row['sha256'] and source.count(piece)==1,
                'Page callback does not uniquely match its exact source')
        points = row['points']
        require(isinstance(points,list) and points and len(points)<=4096
                and all(type(p) is int and 0<=p<end-start for p in points),
                'Page statement points escape the verified callback')
        require(points==sorted(set(points)),'Duplicate or unordered page statement points')
        events.extend(['POINT',start+p,start+p+1] for p in points)
    return events
def require_callback_origins(row,source):
    replay = callback_events(row['pageCallbacks'],source)
    node = row.get('nodeEvents')
    require(isinstance(node,list) and len(node)<=50000,'Separate Node origin evidence is required for page callbacks')
    events = {tuple(event) for event in row['events']}
    require(replay and {tuple(event) for event in node+replay}==events,
            'Node and page callback origins do not cover the exact combined events')
def canonical_callbacks(records, live, committed):
    callback_events(records,live)
    exact = committed.encode('utf-16-le')
    normalized = []
    for row in records:
        start,end = row['start'],row['end']
        [(_,first,last)] = convert_ranges([('BLOCK',start,end)],live,committed)
        points = convert_ranges([('POINT',start+p,start+p+1) for p in row['points']],live,committed)
        normalized.append(dict(start=first,end=last,
            sha256=sha(exact[2*first:2*last].decode('utf-16-le').encode('utf-8')),
            points=[p-first for _,p,_ in points]))
    return normalized


def match_javascript(units, events):
    require(all(isinstance(event,list) and len(event)==3 and event[0] in ('BLOCK','ENTRY','POINT')
                and all(type(n) is int for n in event[1:]) and 0<=event[1]<event[2]
                and (event[0]!='POINT' or event[2]==event[1]+1) for event in events),
            'Invalid V8 execution range')
    ranges = {tuple(event) for event in events}
    observed = {}
    for unit in units:
        block = ('BLOCK',unit['start'],unit['end'])
        entry = ('ENTRY',*unit.get('entryFunction',[]))
        if block in ranges:
            observed[unit['ordinal']] = list(block)
        elif entry in ranges:
            observed[unit['ordinal']] = list(entry)
        elif (point:=('POINT',unit['start'],unit['start']+1)) in ranges:
            observed[unit['ordinal']] = list(point)
        elif support := next((('POINT',start,start+1) for start,_,_ in unit.get('entryExpressions',())
                              if ('POINT',start,start+1) in ranges),None):
            observed[unit['ordinal']] = list(support)
        else:
            # An exact immediate branch statement can run only after its enclosing if/try starts.
            for start,end in unit.get('immediateBranches',()):
                event = next((event for event in (('BLOCK',start,end),('POINT',start,start+1)) if event in ranges),None)
                if event is not None:
                    observed[unit['ordinal']] = list(event)
                    break
    return observed

def mapped(measurement, events):
    units = measurement['units']
    match = match_python if measurement['language']=='python' else match_javascript
    observed = match(units,events)
    require(not any(unit['observation']=='DIRECTLY_UNREACHABLE' and unit['ordinal'] in observed for unit in units),
            'Runtime statement evidence contradicts a native unreachable witness')
    return {f'statement-{key}':value for key,value in sorted(observed.items())}

def verify_receipts(repo, entries, ledger, ledger_hash, measured, receipts, *, typed_witnesses=None):
    exact = regular(entries)
    by_id = {row['id']:row for row in ledger['records'] if row['state']=='active'}
    witnesses = defaultdict(dict)
    python_matcher_verified = False
    pending_typed = []
    for digest,raw in receipts:
        require(sha(raw)==digest,'Runtime evidence pin mismatch')
        doc = json.loads(raw,object_pairs_hook=unique_fields)
        require(doc['schema']==SCHEMA and doc['status']=='PASS'
                and (doc['commit'],doc['tree'],doc['ledgerSha256'])==(ledger['commit'],ledger['tree'],ledger_hash)
                and isinstance(doc['environment'],dict) and doc['environment'],'Runtime evidence is stale or malformed')
        fixture = doc['fixture']
        if fixture in PYTHON_FIXTURES:
            verify_capture_environment(doc['environment'],PYTHON_SUBSETS.get(fixture))
        rows = doc['cells']
        require(isinstance(rows,list) and 0<len(rows)<=48 and len({row['id'] for row in rows})==len(rows),
                'Invalid runtime cell population')
        expected_language = 'python' if fixture in PYTHON_FIXTURES else 'javascript'
        capture_sources=None
        point_evidence=False
        if fixture.startswith('qualification:'):
            from qualification_evidence import capture_rows, catalog, registered_dependencies, replay_events
            name=fixture.removeprefix('qualification:')
            policy=catalog(repo,ledger['commit'])[name]
            require({row['path'] for row in rows}==set(policy['sources'])
                    and all(HEX.fullmatch(doc[key]) for key in ('qualificationCaptureSha256','qualificationReportSha256')),
                    'Qualification statement receipt does not match its registered population')
            raw_capture=doc['qualificationCaptureUtf8'].encode('utf-8')
            environment,capture_sources=capture_rows(raw_capture,name,policy,doc['qualificationCaptureSha256'])
            require(doc['environment']==environment,'Qualification capture environment changed')
            expected_language='python' if policy['collector']=='python' else 'javascript'
            point_evidence=policy['collector']=='browser' and policy.get('statementPoints') is True
            require(not point_evidence or environment.get('statementPoints') is True,
                    'Qualification receipt lacks its registered statement point provenance')
            paths=registered_dependencies(policy,exact)|{COLLECTOR}
        elif fixture=='storage-browser':
            from browser_execution_evidence import inventory
            scripts,bindings,paths,check_initialization = inventory(repo,ledger['commit'],doc['browserLanes'])
            require(doc['environment'].keys()==bindings.keys()
                    and all(doc['environment'][lane]['directInputsSha256']==binding['sha256']
                            for lane,binding in bindings.items())
                    and {row['path'] for row in rows}<={path for group in scripts.values() for path in group.values()},
                    'Browser execution receipt covers different fixtures')
            for lane,witness in doc['environment'].items():
                check_initialization(lane,witness.get('initialization'))
            paths |= {COLLECTOR}
        else:
            paths = fixture_files(fixture,exact)
            point_evidence=fixture in NODE_FIXTURES and doc['environment'].get('statementPoints')=='node-main-thread'
            if fixture==QUICK_PINS:
                require({row['path'] for row in rows}<=QUICK_PINS_VM and not point_evidence
                        and doc['environment'].get('captureMode')=='owned-node-vm', 'Quick Pins capture scope differs')
            if fixture in NODE_LAUNCH_FAILURES:
                require({row['path'] for row in rows}=={NODE_FIXTURES[fixture]} and
                        all(doc['environment'].get(key)==value for key,value in LAUNCH_FAULT.items()),
                        'Launch refusal evidence requires its exact entry and expected failure')
            else:
                require(not LAUNCH_FAULT.keys() & doc['environment'].keys(),
                        'Expected failure evidence requires a registered failure fixture')
        typed_transfer = None
        if fixture=='dex-renderer-continue-transfer':
            from runtime_continue import verify_receipt_route
            typed_transfer = verify_receipt_route(repo, exact, rows, doc['environment'])
        if fixture=='dex-renderer-direct-launcher':
            from runtime_launcher import verify_receipt_route
            verify_receipt_route(repo, exact, rows, doc['environment'])
        callbacks = {row['path'] for row in rows if 'pageCallbacks' in row}
        expected_callbacks = callback_sources(fixture) & {row['path'] for row in rows}
        if expected_callbacks or callbacks or doc['environment'].get('pageCallbacks'):
            require(point_evidence and callbacks and callbacks==expected_callbacks
                    and doc['environment'].get('pageCallbacks')=='chromium-default-world',
                    'Page callbacks require a registered direct fixture source')
        paths |= {row['path'] for row in rows}
        require(paths<=exact.keys() and doc['dependencies']=={path:exact[path].oid for path in paths},
                'Runtime fixture dependencies differ from the exact tree')
        for row in rows:
            cid,path = row['id'],row['path']
            cell = by_id.get(cid,{})
            raw_source=git(repo,'cat-file','blob',exact[path].oid)
            require((cell.get('path'),cell.get('oid'))==(path,row['revision'])
                    and row['sourceSha256']==sha(raw_source),
                    'Runtime evidence covers a different revision')
            if 'pageCallbacks' in row:
                require_callback_origins(row,raw_source.decode('utf-8-sig'))
            if capture_sources is not None:
                require(row['events']==replay_events(capture_sources[path],raw_source,policy['collector']),
                        'Runtime events differ from the pinned qualification capture')
            require(point_evidence or not any(isinstance(event,list) and event and event[0]=='POINT'
                                              for event in row['events']),
                    'Statement points require a registered fixture capture')
            if cid not in measured:
                continue
            if expected_language=='python' and not python_matcher_verified:
                from cohort_populations import require_evaluator
                matcher = exact.get(PYTHON)
                require(PYTHON in paths and matcher,'Missing exact Python statement matcher')
                require_evaluator(repo,{PYTHON:dict(mode=matcher.mode,oid=matcher.oid)},PYTHON)
                python_matcher_verified = True
            current = measured[cid]['measurement']
            require(row['measurementSha256']==sha(canonical(current)) and current['language']==expected_language
                    and len(row['events'])<=50000,'Runtime evidence uses a different statement population')
            matches = mapped(current,row['events'])
            if typed_transfer is not None:
                from runtime_continue import verify_measurement
                key = verify_measurement(current, matches)
                pending_typed.append((cid,key,dict(receiptSha256=digest,fixture=fixture,**typed_transfer)))
            require(row['observed']==matches,'Runtime statement coordinates differ from the captured events')
            for unit,value in matches.items():
                witnesses[cid].setdefault(unit,[]).append(dict(receiptSha256=digest,fixture=fixture,position=value))
    if typed_witnesses is not None:
        for cid,key,value in pending_typed:
            typed_witnesses.setdefault(cid, {}).setdefault(key, []).append(value)
    return witnesses

def read_receipts(paths, pins=None):
    require(len(paths)<=64 and (pins is None or len(paths)==len(pins)),'Invalid runtime receipt inventory')
    raw, remaining = [], 32 * 1024 * 1024
    for path in paths:
        data = read_bounded(path.absolute())
        remaining -= len(data)
        require(remaining >= 0, 'Runtime evidence exceeds the combined receipt size limit')
        raw.append(data)
    receipts = sorted((sha(content),content) for content in raw)
    require(len({digest for digest,_ in receipts})==len(receipts),'Duplicate runtime receipt')
    if pins is not None:
        require(all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in pins)
                and [digest for digest,_ in receipts]==pins,'Runtime receipt digest mismatch')
    return receipts

def python_fixture(repo, start, sources, flow_parser, log, pattern=None):
    with TemporaryDirectory(prefix='dex-python-fixture-') as directory:
        spec = Path(directory)/'request.json'
        output = spec.with_name('result.json')
        spec.write_bytes(canonical(dict(start=str(start),pattern=pattern or 'test*.py',sources=[
            (path,str(local),sha(live)) for path,(local,live,_) in sources.items()])))
        env = dict(os.environ,DEX_TEST_PARSER=str(flow_parser))
        result = subprocess.run([sys.executable,'-I','-B',str(repo/PYTHON),str(spec),str(output)],
                                cwd=repo,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                                timeout=300,check=False)
        log.write(result.stdout.decode('utf-8',errors='replace'))
        require(result.returncode==0 and output.is_file(),'Instrumented Python fixture did not pass completely')
        data = json.loads(read_bounded(output))
    return data['events'],capture_environment(data,pattern)

def statement_locations(units):
    locations = {(unit['line']-1,unit['column']) for unit in units}
    locations.update((line-1,column) for unit in units
                     for _,line,column in unit.get('entryExpressions',()))
    return sorted(locations)

def node_fixture(repo, fixture, sources, measured, log):
    with TemporaryDirectory(prefix='dex-runtime-inspector-') as directory:
        tmp = Path(directory)
        output, spec = tmp/'result.json',tmp/'request.json'
        fixture_path = NODE_FIXTURES[fixture]
        failure = NODE_LAUNCH_FAILURES.get(fixture)
        local_vm = fixture==QUICK_PINS
        page_sources = callback_sources(fixture) & sources.keys()
        spec.write_bytes(canonical(dict(fixture=str(repo/fixture_path),out=str(output),statementPoints=not local_vm,
            expectedExitCode=int(failure is not None),
            pageCallbackPaths=sorted(page_sources),
            sources=[dict(path=path,absolute=str(local),sha256=sha(live.decode('utf-8-sig').encode('utf-8')),
                          **({'virtualName':path} if local_vm else {}),
                          pointLocations=statement_locations(measured[path]['units']))
                     for path,(local,live,_) in sources.items()])))
        env = {key:value for key,value in os.environ.items() if key.upper() not in ('NODE_OPTIONS','NODE_V8_COVERAGE')}
        if failure:
            browser_home=tmp/'empty-browser-install'
            browser_home.mkdir()
            env.update(PLAYWRIGHT_BROWSERS_PATH=str(browser_home),EVEOS_STORAGE_FIXTURE_OUTPUT=str(tmp/'fixture-output'))
            env.pop('EVEOS_DEX_CAPTURE_DIR',None)
        raw = subprocess.run(['node',str(repo/NODE),str(spec)],cwd=repo,env=env,
                             stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=300,check=False)
        log.write(raw.stdout.decode('utf-8',errors='replace'))
        require(raw.returncode==int(failure is not None) and output.is_file(),'Instrumented Node fixture or Inspector failed')
        if failure:
            require(failure[1].encode() in raw.stdout and b"Executable doesn't exist" in raw.stdout,
                    'Node fixture did not fail at the registered missing-browser boundary')
        data = json.loads(read_bounded(output))
        require(data.get('statementPoints') is (not local_vm),'Unexpected Node statement point mode')
    ranges = defaultdict(list)
    for row in data['rows']:
        _,live,committed = sources[row['path']]
        translated = convert_ranges(row['ranges'],live.decode('utf-8-sig'),committed.decode('utf-8-sig'))
        ranges[row['path']].extend(translated)
    runtime = dict(node=data['node'],v8=data['v8'],**({'captureMode':'owned-node-vm'} if local_vm else
                                                    {'statementPoints':'node-main-thread'}))
    if failure:
        runtime.update(LAUNCH_FAULT)
    callbacks, node_events = {}, {}
    captured = data.get('pageCallbacksByPath',{})
    require(captured.keys()==page_sources and all(captured.values()),'Missing registered page callback observations')
    for path,record in captured.items():
        _,live,committed = sources[path]
        source = committed.decode('utf-8-sig')
        records = canonical_callbacks(record,live.decode('utf-8-sig'),source)
        node_events[path] = [list(event) for event in sorted(set(ranges[path]))]
        ranges[path].extend(map(tuple,callback_events(records,source)))
        callbacks[path] = records
    if callbacks:
        runtime['pageCallbacks'] = 'chromium-default-world'
    return {path:[list(pair) for pair in sorted(set(values))] for path,values in ranges.items()},runtime,callbacks,node_events
def acquire(repo, ledger_path, flow_parser, fixture, paths, out):
    from cohort_packet import external
    from review_pack_measurement import measure_review_scopes
    from scorecard import exact_ledger
    repo, flow_parser = repo.resolve(),flow_parser.resolve()
    ledger,entries,digest = exact_ledger(repo,'HEAD',ledger_path)
    require(not git(repo,'status','--porcelain'),'Capture requires an exact clean checkout')
    exact = regular(entries)
    selected = sorted(set(paths))
    require(0<len(selected)<=48 and set(selected)<=exact.keys(),'Unrecognized or unbounded runtime source population')
    if fixture in NODE_LAUNCH_FAILURES:
        require(selected==[NODE_FIXTURES[fixture]],'Launch refusal capture requires the registered smoke entry')
    if fixture in ('dex-renderer-direct-launcher','dex-renderer-continue-transfer'):
        from runtime_launcher import SOURCE
        require(selected==[SOURCE],'Renderer route requires its exact registered source')
    if fixture==QUICK_PINS:
        require(set(selected)<=QUICK_PINS_VM,'Quick Pins capture requires its exact owned VM sources')
    dependencies = fixture_files(fixture,exact)|set(selected)
    require(dependencies<=exact.keys(),'Registered fixture inputs are absent')
    sources = {path:working_source(repo,exact[path]) for path in selected}
    for path in dependencies-set(selected):
        working_source(repo,exact[path])
    by_path = {row['path']:row for row in ledger['records'] if row['state']=='active'}
    selected_cells = [dict(id=by_path[path]['id'],basis=True) for path in selected]
    measured = measure_review_scopes(repo,entries,ledger,dict(scopes=selected_cells),flow_parser)
    is_python = fixture in PYTHON_FIXTURES
    lang = 'python' if is_python else 'javascript'
    require(all(value['measurement']['language']==lang and value['measurement']['state']=='MEASURED'
                for value in measured.values()),'Runtime capture paths must have an exact supported statement population')
    target = external(out,repo)
    target.mkdir(parents=True,exist_ok=False)
    with (target/'fixture.log').open('x',encoding='utf-8') as log:
        if is_python:
            events,runtime = python_fixture(repo,repo/PYTHON_FIXTURES[fixture],sources,flow_parser,log,PYTHON_SUBSETS.get(fixture))
            callbacks = {}
        else:
            events,runtime,callbacks,node_events = node_fixture(repo,fixture,sources,
                {path:measured[by_path[path]['id']]['measurement'] for path in selected},log)
    require(not git(repo,'status','--porcelain') and git(repo,'rev-parse','HEAD').decode().strip()==ledger['commit'],
            'Runtime source changed during collection')
    rows = []
    for path in selected:
        _,_,raw = sources[path]
        require(working_source(repo,exact[path])==sources[path],'Runtime source bytes changed during collection')
        cid = by_path[path]['id']
        data = measured[cid]['measurement']
        observed = events.get(path,[])
        rows.append(dict(id=cid,path=path,revision=exact[path].oid,sourceSha256=sha(raw),events=observed,
                         measurementSha256=sha(canonical(data)),observed=mapped(data,observed)))
        if path in callbacks:
            rows[-1].update(pageCallbacks=callbacks[path],nodeEvents=node_events[path])
    doc = dict(schema=SCHEMA,status='PASS',commit=ledger['commit'],tree=ledger['tree'],ledgerSha256=digest,fixture=fixture,
               environment=dict(platform=platform.platform(),python=platform.python_version(),**runtime),
               dependencies={path:exact[path].oid for path in dependencies},cells=rows,
               limitation='Observed statement entry within the fixture. Unobserved sites remain unresolved.')
    raw = canonical(doc)
    verify_receipts(repo,entries,ledger,digest,measured,[(sha(raw),raw)])
    (target/'execution.json').write_bytes(raw)
    print('DEX_RUNTIME_STATEMENT_CAPTURE_PASS',sum(len(row['observed']) for row in rows),sha(raw))
