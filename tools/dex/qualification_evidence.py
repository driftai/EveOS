"""Bind fresh qualification outcomes and selected instrumented fixtures to exact cells."""
from collections import defaultdict
import json
from pathlib import Path

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git

CATALOG='tools/dex/qualification_observations.json'
ADAPTER='tools/dex/qualification_evidence.py'
RUNNER='tools/qualification/eveos_timed_qualification_execution.py'


def catalog(repo, commit):
    raw=git(repo,'show',f'{commit}:{CATALOG}')
    policy=json.loads(raw,object_pairs_hook=unique_fields)
    require(policy['schema']=='eveos.dex.qualification-observations.v1','Unknown native qualification observation policy')
    return policy['fixtures']


def registered_dependencies(policy, exact):
    paths={CATALOG,ADAPTER,RUNNER,'package.json','tools/qualification/eveos_qualification_manifest.v3.json',
           policy['entry'],*policy['sources'],*policy['dependencies']}
    if policy.get('dependencyPrefix'):
        paths.update(path for path in exact if path.startswith(policy['dependencyPrefix']) and path.endswith('.py'))
    if policy.get('collector') in {'node','python'}:
        paths.update(('tools/dex/qualification_capture.py','tools/dex/runtime_js_runner.cjs','tools/dex/runtime_python_trace.py'))
    return paths


def gate_results(repo, ledger, binding):
    from cohort_packet import RELEASE_MANIFEST, qualified_release
    path,pin=binding
    raw=read_bounded(path.absolute())
    require(HEX.fullmatch(pin) and sha(raw)==pin,'Qualification evidence digest differs')
    head,tree=ledger['commit'],ledger['tree']
    manifest=json.loads(git(repo,'show',f'{head}:{RELEASE_MANIFEST}'))
    qualified_release(raw,head,tree,manifest)
    report=json.loads(raw,object_pairs_hook=unique_fields)
    observed, captures={},{}
    for row in report['gates']:
        gate=row['gate']
        markers=row.get('qualificationObservationMarkers',[])
        require(isinstance(markers,list) and all(isinstance(item,str) and len(item)<=100 for item in markers),
                'Invalid qualification observation markers')
        observed[gate]=set(markers)
        for entry in row.get('qualificationCaptures',[]):
            name,digest=entry['fixture'],entry['sha256']
            require(name not in captures and HEX.fullmatch(digest),'Repeated or invalid native qualification capture')
            captures[name]=gate,digest
    return observed,captures


def contract_observations(repo, entries, ledger, binding):
    if not binding:
        return {},{}
    exact={row.path:row for row in entries}
    policies=catalog(repo,ledger['commit'])
    gates,captures=gate_results(repo,ledger,binding)
    observations=defaultdict(list)
    for name,policy in sorted(policies.items()):
        if policy['marker'] not in gates.get(policy['gate'],set()):
            continue
        dependencies=registered_dependencies(policy,exact)
        require(dependencies<=exact.keys(),'Native qualification contract inputs are absent')
        record=dict(fixture=name,gate=policy['gate'],entry=policy['entry'],marker=policy['marker'],scope=policy['scope'],
            evidenceKind='VALIDATED_FIXTURE_CONTRACT',releaseSha256=binding[1],dependenciesSha256=sha(canonical(
                {path:exact[path].oid for path in dependencies})))
        for path in policy['sources']:
            observations[path].append(dict(record,revision=exact[path].oid))
    return observations,captures


def bind(repo, ledger_path, parser, report, report_sha256, capture_root, out):
    from cohort_packet import external
    from runtime_statement_evidence import COLLECTOR, SCHEMA, convert_ranges, mapped, regular, verify_receipts, working_source
    from review_pack_measurement import measure_review_scopes
    from scorecard import exact_ledger
    repo=repo.resolve()
    ledger,entries,ledger_digest=exact_ledger(repo,'HEAD',ledger_path)
    require(not git(repo,'status','--porcelain'),'Qualification binding requires a clean source checkout')
    exact=regular(entries)
    cells={row['path']:row for row in ledger['records'] if row['state']=='active'}
    gates,captures=gate_results(repo,ledger,(report,report_sha256))
    policies=catalog(repo,ledger['commit'])
    require(captures and captures.keys()<=policies.keys(),'No registered qualification captures')
    root=capture_root.resolve(strict=True)
    output=external(out,repo)
    output.mkdir(parents=True,exist_ok=False)
    total=0
    for name,(gate,digest) in sorted(captures.items()):
        policy=policies[name]
        require(gate==policy['gate'] and policy['marker'] in gates[gate] and policy.get('collector'),
                'Qualification capture did not pass its registered fixture')
        source_path=root/f'{name}.json'
        raw=read_bounded(source_path)
        require(sha(raw)==digest,'Qualification capture changed after the gate completed')
        data=json.loads(raw,object_pairs_hook=unique_fields)
        source_rows={row['path']:row for row in data['cells']}
        paths=set(policy['sources'])
        require(data['schema']=='eveos.dex.qualification-capture.v1' and data['fixture']==name
                and data['collector']==policy['collector'] and isinstance(data['environment'],dict)
                and len(source_rows)==len(data['cells']) and source_rows.keys()==paths,
                'Qualification capture population differs from the registered fixture')
        namespace=dict(scopes=[dict(id=cells[path]['id'],basis=True) for path in sorted(paths)])
        measured=measure_review_scopes(repo,entries,ledger,namespace,parser)
        rows=[]
        for path in sorted(paths):
            _,run,source=working_source(repo,exact[path])
            capture=source_rows[path]
            require(sha(run)==capture['sha256'] or (policy['collector']=='browser' and sha(source)==capture['sha256']),
                    'Execution capture bytes differ from the source snapshot')
            events=capture['events']
            if policy['collector']!='python':
                observed_source=source if sha(source)==capture['sha256'] else run
                events=[list(row) for row in convert_ranges(events,observed_source.decode('utf-8-sig'),source.decode('utf-8-sig'))]
            cid=cells[path]['id']
            measurement=measured[cid]['measurement']
            observed=mapped(measurement,events)
            rows.append(dict(id=cid,path=path,revision=exact[path].oid,sourceSha256=sha(source),events=events,
                             measurementSha256=sha(canonical(measurement)),observed=observed))
            total+=len(observed)
        dependencies=registered_dependencies(policy,exact)|{COLLECTOR}
        doc=canonical(dict(schema=SCHEMA,status='PASS',commit=ledger['commit'],tree=ledger['tree'],ledgerSha256=ledger_digest,
            fixture='qualification:'+name,environment=data['environment'],dependencies={path:exact[path].oid for path in dependencies},
            qualificationCaptureSha256=digest,qualificationReleaseSha256=report_sha256,cells=rows,
            limitation='Exact execution coordinates witnessed in the named fixture. Unobserved sites remain unresolved.'))
        verify_receipts(repo,entries,ledger,ledger_digest,measured,[(sha(doc),doc)])
        (output/f'{name}.json').write_bytes(doc)
    print('DEX_QUALIFICATION_BOUND',len(captures),total)
