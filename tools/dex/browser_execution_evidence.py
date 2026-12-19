"""Convert qualified browser fixture reports into revision-bound statement evidence."""
from collections import defaultdict
from importlib.util import module_from_spec, spec_from_file_location
import json
import re
from subprocess import CalledProcessError
from pathlib import Path

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git

FIXTURE = 'storage-browser'
POLICY = 'tools/dex/browser_execution_evidence.py'
CATALOG = 'tools/fixtures/catalog.json'
DRIVER = 'tools/fixtures/storage/drive.py'


def inventory(repo, commit, lanes):
    from cohort_populations import POLICY as POPULATIONS, require_evaluator, storage_inventory
    from snapshot import snapshot
    _,_,entries = snapshot(repo,commit)
    exact = {row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
    for path in (POLICY,POPULATIONS):
        require_evaluator(repo,exact,path)
    fixture,data = storage_inventory(repo,exact)
    require(isinstance(lanes,list) and 0<len(lanes)<=len(fixture.LANES) and all(isinstance(lane,str) for lane in lanes)
            and len(set(lanes))==len(lanes) and set(lanes)<=set(fixture.LANES),'Invalid browser lane inventory')
    scripts = {lane:fixture.browser_scripts(data,lane) for lane in lanes}
    bindings = {lane:fixture.bind_browser_inputs(repo,commit,lane,git) for lane in lanes}
    paths = {POLICY,POPULATIONS,CATALOG,*(row['path'] for value in bindings.values() for row in value['entries'])}
    def check(lane, initialization):
        fixture.check_browser_initialization(data,lane,initialization)
    return scripts,bindings,paths,check


def fixture_intake_identity(repo, commit):
    """Distinguish a new interpretation from one by snapshot-exact tooling."""
    from cohort_populations import POLICY as POPULATIONS, PopulationEvaluatorUnavailable, ROUTE_POLICY, require_evaluator

    paths = (POLICY, POPULATIONS, ROUTE_POLICY, 'tools/dex/scorecard.py')
    exact = {}
    for entry in git(repo,'ls-tree','-r','-z',commit,'--',*paths).split(b'\0'):
        if entry:
            header, name = entry.split(b'\t',1)
            mode, kind, oid = header.decode('ascii').split()
            if kind=='blob':
                exact[name.decode('utf-8')] = dict(mode=mode,oid=oid)
    base = Path(__file__).resolve().parents[2]
    rows = {}
    for path in paths:
        try:
            require_evaluator(repo,exact,path)
            matches = True
        except PopulationEvaluatorUnavailable:
            matches = False
        rows[path] = dict(runningSha256=sha((base/path).read_bytes().replace(b'\r\n',b'\n')),
                          assessedObject=exact.get(path),matchesAssessedSnapshot=matches)
    exact_intake = all(row['matchesAssessedSnapshot'] for row in rows.values())
    return dict(scope='SNAPSHOT_EXACT_INTERPRETATION' if exact_intake else 'CROSS_REVISION_INTERPRETATION_ONLY',
                boundEvaluatorScope='NAMED_DIRECT_EVALUATORS_ONLY',digestNormalization='LF',evaluators=rows)


def native_request_containment(repo, binding, report):
    """Revalidate optional browser-only proof through its existing source owners."""
    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator, storage_inventory

    lane = 'selection-native'
    require(report.get('lane') == binding.get('lane') == lane, 'Unexpected native request containment lane')
    exact = {row['path']: row for row in binding['entries']}
    try:
        path = require_evaluator(repo, exact, DRIVER)
        fixture, registered = storage_inventory(repo, exact)
    except PopulationEvaluatorUnavailable:
        return dict(scope='UNVERIFIED_EXACT_FIXTURE_OWNER_UNAVAILABLE')
    spec = spec_from_file_location('dex_exact_storage_browser_driver', path)
    driver = module_from_spec(spec)
    spec.loader.exec_module(driver)
    try:
        fixture.check_browser_initialization(registered, lane, report['initialization'])
        driver.check_native_request_containment(report)
    except (KeyError, TypeError, AttributeError, RuntimeError) as error:
        raise ValueError('Invalid native request containment witness') from error
    phases = [dict(label=phase['label'], continued=phase['continued'], blocked=phase['blocked'])
              for phase in report['requestContainment']['phases']]
    return dict(scope='INTERCEPTED_BROWSER_HTTP_ONLY', driverObject=exact[DRIVER]['oid'], phases=phases)


def native_initial_script_responses(repo, binding, report):
    """Revalidate initial response body digests, separately from CDP and containment."""
    from cohort_populations import BROWSER_RUNNER, PopulationEvaluatorUnavailable, require_evaluator, storage_inventory

    lane = 'selection-native'
    require(report.get('lane') == binding.get('lane') == lane, 'Unexpected initial served script lane')
    responses = report.get('initialScriptResponses')
    if responses is None:
        return dict(scope='UNAVAILABLE_NO_INITIAL_SCRIPT_RESPONSES')
    exact = {row['path']: row for row in binding['entries']}
    try:
        require_evaluator(repo, exact, BROWSER_RUNNER)
        fixture, registered = storage_inventory(repo, exact)
    except PopulationEvaluatorUnavailable:
        return dict(scope='UNVERIFIED_EXACT_FIXTURE_OWNER_UNAVAILABLE')
    initialization = report.get('initialization')
    try:
        fixture.check_browser_initialization(registered, lane, initialization)
    except (TypeError, RuntimeError) as error:
        raise ValueError('Invalid initial served script initialization witness') from error
    routes = fixture.browser_scripts(registered, lane)
    require(isinstance(responses,list) and len(responses)==len(routes)
            and all(isinstance(row,dict) for row in responses)
            and [row.get('route') for row in responses]==initialization['scriptOrder'],
            'Initial served script responses do not match the exact initialization order')
    computed, signature_routes = {}, []
    for row in responses:
        path = routes[row['route']]
        item = exact.get(path)
        require(row.get('path')==path and item and item.get('mode') in ('100644','100755')
                and {'route','path','sha256'}<=row.keys()<={'route','path','sha256','chromiumStrippedUtf8Signature'}
                and ('chromiumStrippedUtf8Signature' not in row or row['chromiumStrippedUtf8Signature'] is True),
                'Initial served script response has an unsupported binding')
        oid = item['oid']
        if oid not in computed:
            source = git(repo,'cat-file','blob',oid)
            computed[oid] = sha(source), source.startswith(b'\xef\xbb\xbf')
        digest, has_signature = computed[oid]
        wire_signature = row.get('chromiumStrippedUtf8Signature') is True
        require(row['sha256']==digest and (not wire_signature or has_signature),
                'Initial served script digest does not match the exact historical source')
        if wire_signature:
            signature_routes.append(row['route'])
    return dict(scope='INITIAL_BROWSER_SCRIPT_RESPONSES_ONLY', routeCount=len(responses),
                browserExposedDigestCount=len(responses)-len(signature_routes),
                reportedSignatureWireReadRoutes=signature_routes, orderBasis='REPORTED_DOM_SCRIPT_ORDER',
                responseSha256=sha(canonical(responses)),
                captureOwnerObject=exact[BROWSER_RUNNER]['oid'])


def named_outcomes(raw, lane, expected_names, expected_count, *, containment=None, initial_responses=None):
    """Present reported case names in their phases, not as semantic coverage."""
    report = json.loads(raw,object_pairs_hook=unique_fields)
    require(isinstance(report,dict) and report.get('lane')==lane and report.get('pageErrors')==[],
            'Browser outcome lane or error status differs')
    phases = {'main':report}
    for phase in ('reload','secondTab'):
        if report.get(phase) is not None:
            phases[phase] = report[phase]
    hydration = report.get('hydration',{})
    require(isinstance(hydration,dict) and hydration.keys()<={'reload','secondTab'},
            'Unknown browser hydration phase')
    phases.update(('hydration:'+phase,record) for phase,record in sorted(hydration.items()))
    named = {}
    for phase,record in phases.items():
        require(isinstance(record,dict) and record.get('status')=='QUALIFIED'
                and isinstance(record.get('rows'),list) and record['rows']
                and all(isinstance(row,dict) and row.get('pass') is True
                        and isinstance(row.get('name'),str) and row['name'] for row in record['rows']),
                'Incomplete browser outcome phase: '+phase)
        named[phase] = [row['name'] for row in record['rows']]
        require(len(set(named[phase]))==len(named[phase]),'Duplicate browser outcome within '+phase)
    # Native selection declares restart cases in the same registry as warm cases.
    registered = named['main'] + (named.get('reload',[]) if lane=='selection-native' else [])
    require(registered==expected_names and sum(map(len,named.values()))==expected_count,
            'Browser outcome names or observation count differ')
    result = dict(phases=named, scope='REPORTED_CASES_ONLY')
    if 'requestContainment' in report and containment is not None:
        result['requestContainment'] = containment(report)
    if 'initialScriptResponses' in report and initial_responses is not None:
        result['initialScriptResponses'] = initial_responses(report)
    return result



def signature_source_pair(source, observation):
    """Verify a single reported BOM representation pair, never a statement map."""
    marker = b'\xef\xbb\xbf'
    require(source.startswith(marker) and not source[3:].startswith(marker),
            'Initial CDP source needs exactly one UTF-8 signature')
    decoded = source[3:].decode('utf-8', errors='strict')
    length = len(decoded.encode('utf-16-le'))//2
    require(length>0 and observation.get('leadingUtf8Signature') is True,
            'Invalid initial CDP source representation')
    wire_digest, text_digest = sha(source), sha(source[3:])
    wire, browser, cdp = (observation.get(key) for key in
                          ('independentSameUrlWire','browserResponse','cdp'))
    require(isinstance(wire,dict) and wire == dict(status=200,media='text/javascript; charset=utf-8',
            size=len(source),sha256=wire_digest) and
            observation.get('rawSha256')==wire_digest and observation.get('rawBytes')==len(source),
            'Initial CDP source raw wire identity disagrees with Git')
    require(isinstance(browser,dict) and browser == dict(status=200,resourceType='script',
            sameMainFrame=True,digest=text_digest,bytes=len(source)-3) and
            observation.get('decodedSha256')==text_digest,
            'Initial CDP source browser response identity disagrees with Git decoded text')
    require(isinstance(cdp,dict) and set(cdp)=={'sha256','scriptId','executionContextId','mainDefaultContext',
            'start','end','sourceMap','utf16Length','parsedLength','relation'}
            and cdp['sha256']==text_digest and cdp['relation']=='EXACT_SINGLE_LEADING_BOM_REMOVAL'
            and cdp['utf16Length']==cdp['parsedLength']==length
            and cdp['mainDefaultContext'] is True and cdp['sourceMap'] is False and cdp['start']==[0,0]
            and isinstance(cdp['scriptId'],str) and cdp['scriptId'].isascii() and cdp['scriptId'].isdigit()
            and 0<len(cdp['scriptId'])<=24 and type(cdp['executionContextId']) is int and cdp['executionContextId']>0,
            'Initial CDP source script/context or decoded identity differs')
    # End coordinates use UTF-16 positions, including CR/LF and JavaScript separators.
    lines = re.split(r'\r\n|[\r\n\u2028\u2029]',decoded)
    require(cdp['end']==[len(lines)-1,len(lines[-1].encode('utf-16-le'))//2],
            'Initial CDP source end coordinates differ')
    return dict(rawWireSha256=wire_digest,rawWireBytes=len(source),wireBasis='INDEPENDENT_SAME_URL_GET',
                browserExposedSha256=text_digest,cdpSha256=cdp['sha256'],cdpUtf16Length=length,
                reportedDefaultMainContext=dict(scriptId=cdp['scriptId'],executionContextId=cdp['executionContextId']),
                relation='EXACT_SINGLE_LEADING_BOM_REMOVAL')


def initial_route_projection(repo, ledger_path, receipt, expected):
    """Read the exact retained initial-load observation, not a fixture PASS or statement receipt."""
    from cohort_populations import storage_inventory
    from scorecard import exact_ledger
    data = read_bounded(receipt.absolute())
    require(sha(data)==expected,'Initial CDP receipt pin mismatch')
    record = json.loads(data,object_pairs_hook=unique_fields)
    require(isinstance(record,dict) and isinstance(record.get('commit'),str)
            and len(record['commit']) in (40,64) and all(c in '0123456789abcdef' for c in record['commit'])
            and record.get('fixture')=='selection-native' and all(record.get(k) is False for k in
                ('probeInvoked','production','historicalRepair','independentDecision')),
            'Initial CDP receipt is not an isolated first-load observation')
    ledger, entries, ledger_hash = exact_ledger(repo,record['commit'],ledger_path)
    require(record.get('tree')==ledger['tree'],'Initial CDP receipt tree differs')
    exact = {row.path:dict(mode=row.mode,oid=row.oid) for row in entries if row.kind=='blob'}
    fixture, manifest = storage_inventory(repo,exact)
    lane = record['fixture']
    binding = fixture.bind_browser_inputs(repo,ledger['commit'],lane,git)
    require(record.get('exactFixtureInputs')==binding,'Initial CDP fixture binding differs')
    o = record.get('observation')
    require(isinstance(o,dict) and o.get('origin')=='owned-loopback-http' and o.get('phase')=='initial-load-only'
            and o.get('blockedRequestMethods')==[],'Initial CDP receipt origin is unsupported')
    route = o.get('route')
    path = fixture.browser_scripts(manifest,lane).get(route) if isinstance(route,str) else None
    require(path and record.get('path')==path and exact[path]['oid']==record.get('gitObject'),
            'Initial CDP route or source object differs')
    readiness = o.get('readiness')
    phases = fixture.browser_script_phases(manifest,lane)
    require(isinstance(readiness,dict) and readiness.get('orderedScripts')==[r for phase in phases for r in phase],
            'Initial CDP receipt script order differs')
    env = o.get('environment')
    require(isinstance(env,dict) and env.get('playwright')=='1.58.2' and env.get('protocol')=='1.3'
            and all(isinstance(env.get(k),str) and env[k].startswith(v) for k,v in
                    (('node','v'),('chromium','HeadlessChrome/'))),'Initial CDP environment is unsupported')
    witness = signature_source_pair(git(repo,'cat-file','blob',exact[path]['oid']),o)
    runner = record.get('diagnosticJavascript')
    require(isinstance(runner,str) and sha(runner.encode())==record.get('diagnosticJavascriptSha256'),
            'Initial CDP receipt diagnostic identity differs')
    execution = o.get('execution')
    require(isinstance(execution,dict) and execution.get('scope')=='same-script-id-initial-coverage-offsets-only'
            and execution.get('statementCredit') is False and isinstance(execution.get('maintainedRangeFilter'),list),
            'Unsupported initial CDP execution claim')
    top = execution.get('topLevel')
    reported = (execution.get('credit') is True and isinstance(top,dict) and set(top)=={'startOffset','endOffset','count'}
                and all(type(v) is int for v in top.values()) and
                top['startOffset']==0 and top['endOffset']==witness['cdpUtf16Length'] and top['count']>0)
    # The retained format reports the one ID after filtering; no separate raw profiler event replay.
    return dict(schema='eveos.dex.initial-cdp-route-projection.v1', scope='INITIAL_ISOLATED_ROUTE_ONLY',
                receiptSha256=expected,commit=ledger['commit'],tree=ledger['tree'],ledgerSha256=ledger_hash,
                intake=fixture_intake_identity(repo,ledger['commit']),fixtureInputsSha256=binding['sha256'],
                diagnosticJavascriptSha256=record['diagnosticJavascriptSha256'],
                route=route,path=path,gitObject=exact[path]['oid'],sourceIdentities=witness,
                topLevel=dict(state='REPORTED_SAME_SCRIPT_TOP_LEVEL' if reported else 'UNKNOWN',
                              observation=top if reported else None,rawProfilerIdentityReplay=False),
                evidenceAuthority='CALLER_PINNED_REPORT_ONLY',independentReviewVerified=False,
                statementWitnesses=[],fixtureQualification=False,historicalRepair=False,admission=False)


def historical_browser_fixtures(repo, earlier, current, receipt=None, presence=()):
    """Compare historical direct inputs, not environments, runtime or review."""
    from cohort_populations import storage_inventory
    from scorecard import fixture_observations
    from snapshot import snapshot

    original = earlier.summary.get('producerFixtureEvidence') or {}
    result = dict(state='ORIGIN_NOT_VERIFIED',observations=[],executionCarried=False,qualificationCarried=False,
                  statementCreditCarried=False,independentReviewCarried=False,
                  transitiveEquivalence='NOT_ESTABLISHED',environmentEquivalence='NOT_ESTABLISHED')
    if not original.get('fixtures'):
        result['state'] = 'NO_HISTORICAL_BROWSER_FIXTURE'
        return result
    if not receipt or receipt[1]!=original.get('receiptSha256'):
        return result

    def source(commit):
        _,_,entries=snapshot(repo,commit)
        exact={row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
        catalog=json.loads(git(repo,'show',f'{commit}:{CATALOG}'),object_pairs_hook=unique_fields)
        fixtures={row['id']:row for row in catalog['fixtures']}
        require(len(fixtures)==len(catalog['fixtures']),'Ambiguous historical comparison fixture registration')
        return exact,fixtures

    try:
        _, verified=fixture_observations(repo,dict(commit=earlier.commit,tree=earlier.tree),receipt)
        fields=('fixture','observations','receiptSha256','inputSha256','browserReportSha256')
        pins=lambda fixture:tuple(fixture.get(key) for key in fields)
        require(sorted(map(pins,verified['fixtures']))==sorted(map(pins,original['fixtures'])),
                'Historical fixture origin differs from its scorecard')
        old,definitions=source(earlier.commit)
        new,registrations=source(current.commit)
        old_owner,_=storage_inventory(repo,old)
    except (KeyError,TypeError,ValueError,OSError,CalledProcessError):
        return result
    result['state'] = 'HISTORICAL_DIRECT_INPUT_COMPARISON'
    for observed in verified['fixtures']:
        name=observed['fixture']
        definition=definitions[name]
        bound=old_owner.bind_browser_inputs(repo,earlier.commit,definition['lane'],git)
        require(bound['sha256']==observed['inputSha256'],'Historical direct input pin differs')
        paths={entry['path'] for entry in bound['entries']}
        changed=sorted(path for path in paths if old[path]!=new.get(path))
        interruption=sorted(paths.intersection(presence))
        registration=('REMOVED' if name not in registrations else
                      'EXACT_MATCH' if registrations[name]==definition else 'CHANGED')
        state='HISTORICAL_DIRECT_INPUTS_UNVERIFIED'
        if registration!='EXACT_MATCH' or changed:
            state='HISTORICAL_CHANGED_PREMISES'
        else:
            try:
                owner,_=storage_inventory(repo,new)
                current_binding=owner.bind_browser_inputs(repo,current.commit,definition['lane'],git)
                if current_binding==bound:
                    state=('HISTORICAL_INPUT_INTERRUPTION' if interruption else
                           'HISTORICAL_MATCHING_DIRECT_INPUTS')
                else:
                    changed=sorted(paths.symmetric_difference(row['path'] for row in current_binding['entries']))
                    state='HISTORICAL_CHANGED_PREMISES'
            except (KeyError,TypeError,ValueError,OSError,CalledProcessError):
                pass
        result['observations'].append(dict(state=state,fixture=name,receiptSha256=observed['receiptSha256'],
            executionCommit=earlier.commit,comparisonCommit=current.commit,historicalCases=observed['observations'],
            directInputCount=len(paths),originalInputSha256=bound['sha256'],registration=registration,
            originalRegistrationSha256=sha(canonical(definition)),
            currentRegistrationSha256=sha(canonical(registrations[name])) if name in registrations else None,
            changedDirectInputs=changed,knownInterruptedInputs=interruption,
            uninterruptedLineage='NOT_ESTABLISHED'))
    return result


def bind_initial_route(repo, ledger, receipt, expected, out):
    from cohort_packet import external
    require(HEX.fullmatch(expected),'Initial CDP receipt requires an exact SHA-256')
    projection = initial_route_projection(repo,ledger,receipt,expected)
    raw = canonical(projection)
    with external(out,repo).open('xb') as stream:
        stream.write(raw)
    print('DEX_INITIAL_CDP_ROUTE_BOUND',projection['route'],projection['topLevel']['state'],sha(raw))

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
