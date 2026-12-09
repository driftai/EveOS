"""Convert qualified browser fixture reports into revision-bound statement evidence."""
from collections import defaultdict
import json
from pathlib import Path
import sys

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git

FIXTURE = 'storage-browser'
POLICY = 'tools/dex/browser_execution_evidence.py'
CATALOG = 'tools/fixtures/catalog.json'


def inventory(repo, commit, lanes):
    from cohort_populations import require_evaluator
    from snapshot import snapshot
    _,_,entries = snapshot(repo,commit)
    exact = {row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
    name = 'tools/fixtures/storage/eveos_storage_fixture_inputs.py'
    policy = require_evaluator(repo,exact,name)
    sys.path.insert(0,str(policy.parent))
    try:
        from eveos_storage_fixture_inputs import (LANES, bind_browser_inputs, browser_scripts,
                                                 check_browser_initialization, read_inventory)
    finally:
        sys.path.pop(0)
    require(isinstance(lanes,list) and 0<len(lanes)<=len(LANES) and all(isinstance(lane,str) for lane in lanes)
            and len(set(lanes))==len(lanes) and set(lanes)<=set(LANES),'Invalid browser lane inventory')
    data = read_inventory(repo,lambda path:git(repo,'show',f'{commit}:{path}'))
    scripts = {lane:browser_scripts(data,lane) for lane in lanes}
    bindings = {lane:bind_browser_inputs(repo,commit,lane,git) for lane in lanes}
    paths = {POLICY,CATALOG,*(row['path'] for value in bindings.values() for row in value['entries'])}
    def check(lane, initialization):
        check_browser_initialization(data,lane,initialization)
    return scripts,bindings,paths,check


def running_text(raw, digest):
    require(isinstance(digest,str) and HEX.fullmatch(digest),'Browser source digest is malformed')
    text = raw.decode('utf-8')
    if sha(raw)==digest:
        return text,text
    windows = text.replace('\r\n','\n').replace('\n','\r\n')
    require(sha(windows.encode('utf-8'))==digest,'Browser script bytes differ from Git source')
    return windows,text


def read(path):
    return json.loads(read_bounded(path.absolute()),object_pairs_hook=unique_fields)


def build(repo, ledger_path, parser, diagnostics, selected, out):
    from cohort_packet import external
    from review_pack_measurement import measure_review_scopes
    from runtime_statement_evidence import COLLECTOR, SCHEMA, convert_ranges, mapped, verify_receipts
    from scorecard import exact_ledger

    ledger,entries,ledger_hash = exact_ledger(repo,'HEAD',ledger_path)
    commit,tree = ledger['commit'],ledger['tree']
    suite = read(diagnostics/'summary.json')
    require(suite['status']=='PASS' and suite['sourceUnchanged'] is True
            and suite['source']==dict(commit=commit,tree=tree),'Browser qualification receipt is stale or incomplete')
    catalog_raw = git(repo,'show',f'{commit}:{CATALOG}')
    require(suite['catalogSha256']==sha(catalog_raw),'Browser catalog does not match the indexed tree')
    catalog = {item['id']:item for item in json.loads(catalog_raw)['fixtures']}
    fixtures = {name:row for name,row in suite['results'].items() if catalog.get(name,{}).get('adapter')=='browser'}
    lanes = sorted(catalog[name]['lane'] for name in fixtures)
    scripts,bindings,deps,check_initialization = inventory(repo,commit,lanes)
    native = {entry.path:entry.oid for entry in entries}
    allowed = {path for routes in scripts.values() for path in routes.values()}
    paths = sorted(set(selected)) if selected else sorted(allowed)
    require(0<len(paths)<=48 and set(paths)<=allowed,'Select 1–48 actual browser lane scripts')
    by_path = {row['path']:row for row in ledger['records'] if row['state']=='active'}
    measured = measure_review_scopes(repo,entries,ledger,dict(scopes=[
        dict(id=by_path[path]['id'],basis=True) for path in paths]),parser)
    source = {path:git(repo,'cat-file','blob',native[path]) for path in paths}
    collected = defaultdict(set)
    provenance = {}
    for name,row in sorted(fixtures.items()):
        definition = catalog[name]
        lane = definition['lane']
        require(row['status']=='PASS' and row['observations']==definition['expected'] and row['directInputs']==bindings[lane],
                'Browser lane receipt differs from its exact inputs')
        raw = read_bounded((diagnostics/name/(lane+'-browser.json')).absolute())
        require(sha(raw)==row['executionReportSha256'],'Browser execution report digest differs')
        report = json.loads(raw,object_pairs_hook=unique_fields)
        initialization = report.get('initialization')
        check_initialization(lane,initialization)
        observed = report['statementExecution']
        require(report['lane']==lane and report['status']=='QUALIFIED' and report['pageErrors']==[]
                and observed['origin']=='owned-loopback-http' and observed['schema']==1,
                'Browser execution provenance is unsupported')
        phases = observed['phases']
        require(isinstance(phases,list) and 0<len(phases)<=6 and len({p['label'] for p in phases})==len(phases),
                'Browser phases must have distinct stable labels')
        for phase in phases:
            for script in phase['rows']:
                path = script['path']
                require(scripts[lane].get(script['route'])==path,'Browser script is outside the owned route inventory')
                if path in source:
                    served,original = running_text(source[path],script['sha256'])
                    collected[path].update(convert_ranges(script['ranges'],served,original))
        provenance[lane] = dict(fixture=name,reportSha256=sha(raw),directInputsSha256=bindings[lane]['sha256'],
                               phases=[phase['label'] for phase in phases],environment=row['environment'],
                               initialization=initialization)

    cells = []
    for path in paths:
        cid = by_path[path]['id']
        data = measured[cid]['measurement']
        require(data['language']=='javascript','Browser statement source language is unsupported')
        events = [list(event) for event in sorted(collected[path])]
        cells.append(dict(id=cid,path=path,revision=native[path],sourceSha256=sha(source[path]),events=events,
                          measurementSha256=sha(canonical(data)),observed=mapped(data,events)))
    doc = dict(schema=SCHEMA,status='PASS',fixture=FIXTURE,commit=commit,tree=tree,ledgerSha256=ledger_hash,
               environment=provenance,browserLanes=lanes,cells=cells,
               dependencies={path:native[path] for path in deps|set(paths)|{COLLECTOR}},
               limitation='Direct served scripts in owned Chromium contexts. Inline aliases, generated source and other origins remain open.')
    raw = canonical(doc)
    verify_receipts(repo,entries,ledger,ledger_hash,measured,[(sha(raw),raw)])
    with external(out,repo).open('xb') as stream:
        stream.write(raw)
    print('DEX_BROWSER_EXECUTION_BOUND',len(cells),sum(len(row['observed']) for row in cells),sha(raw))
