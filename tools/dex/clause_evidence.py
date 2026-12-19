"""Reconcile structural evidence and produce scoped investigation scores, not health claims."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import zipfile

SCHEMA = 'eveos.dex.clause-evidence.v1'
THRESHOLD = 55
KEYS = ('id', 'path', 'revision', 'mode', 'category')

def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)+'\n').encode()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def require(ok, message):
    if not ok:
        raise ValueError(message)


def measurement_coverage_comparison(earlier, current, *, verified_presence_inputs=()):
    """Return bounded observation changes, never improved health from a reduced population."""
    from advisory_health import MEASURES, scope_bounds

    before, after = (scope_bounds(row for row in view.rows.values() if row.get('advisory',{}).get('populations'))
                     for view in (earlier,current))
    instrument = lambda view:getattr(view,'summary',{}).get('advisory',{}).get('instrument')
    same_instrument = bool(instrument(earlier)) and instrument(earlier)==instrument(current)
    losses = defaultdict(list)
    def count(p):
        return dict(eligible=sum(p.values())-p.get('excluded',0),
                    observed=p.get('beneficial',0)+p.get('adverse',0),adverse=p.get('adverse',0))
    for cell,row in earlier.rows.items():
        revised=current.rows.get(cell)
        new_populations=(revised or {}).get('advisory',{}).get('populations',{})
        for method,population in row.get('advisory',{}).get('populations',{}).items():
            prev,new=count(population),count(new_populations.get(method,{}))
            if prev['eligible']>new['eligible'] or prev['observed']>new['observed']:
                state=('CELL_NOT_IN_CURRENT_VIEW' if revised is None else 'METHOD_NOT_OBSERVED' if method not in new_populations
                       else 'LOWER_RECORDED_COVERAGE')
                losses[method].append(dict(cell=cell,priorPath=row['path'],path=(revised or {}).get('path'),
                                           prior=prev,current=new,state=state))
    from governed_subjects import effect_continuity, subject_continuity
    exact_subjects=subject_continuity(earlier,current)
    changes=[]
    for method in sorted(before.keys()|after.keys()):
        items=sorted(losses.get(method,()),key=lambda row:(row['current']['adverse']-row['prior']['adverse'],row['priorPath'],row['cell']))
        left,right=before.get(method),after.get(method)
        changed_subjects=exact_subjects.get(method,{}).get('state')=='SUBJECTS_CHANGED'
        if not items and left==right and not changed_subjects:
            continue
        changes.append(dict(method=method,clause=MEASURES[method]['clause'],prior=left,current=right,coverageLossCells=len(items),
            coverageLossExamples=items[:8],omittedCoverageLossExamples=max(0,len(items)-8),
            lossCellsWithReducedAdverse=sum(row['prior']['adverse']>row['current']['adverse'] for row in items),
            interpretation=('RECORDED_COVERAGE_LOSS' if items else 'RECORDED_SUBJECTS_CHANGED' if changed_subjects else 'RECORDED_COUNTS_CHANGED'),
            adverseReductionRequiresCoverageReview=bool(items and left and left['adverse']>(right or {}).get('adverse',0))))
    return dict(instrumentIdentity='SAME_REPORTED_INSTRUMENT' if same_instrument else 'CHANGED_OR_UNVERIFIED_INSTRUMENT',
                differences=changes,governedSubjectContinuity=exact_subjects,
                governedEffectContinuity=effect_continuity(earlier,current,verified_presence_inputs),
                scope='Recorded observations only; equal counts do not prove equal populations.',
                wholeHealthImprovementEstablished=False)


def cohort_reassessment_inputs(packet, scope, execution, held=()):
    """Project replay-verified inputs; a held producer observation cannot enter review."""
    by_cell={cell['id']:cell['clauses'] for cell in packet['cells']}
    receipts={pin:sorted(json.loads(raw)['dependencies']) for pin,raw in execution}
    result={(row['id'],row['kind']):dict(scopeFingerprint=sha(canonical(row)),
            assessmentPaths=sorted(row['dependencies'].keys()|set(row.get('absentPaths',()))))
            for row in scope['scopes']}
    for key,paths in dict(held).items():
        require(key not in result,'Held producer evidence overlaps an independent review scope')
        cid,kind=key
        origin=dict(provenance='HELD_PRODUCER_ONLY',producerScopeFingerprint=by_cell[cid][kind]['scopeFingerprint'])
        result[key]=dict(scopeFingerprint=sha(canonical(origin)),assessmentPaths=paths,**origin)
    for (cid,kind),inputs in result.items():
        pins={w['receiptSha256'] for item in by_cell[cid][kind].get('observations',{}).values()
              for w in item.get('runtimeWitnesses',())}
        require(pins<=receipts.keys(),'Verified cohort runtime inputs unavailable')
        inputs['runtimePaths']={pin:receipts[pin] for pin in sorted(pins)}
    return result


def check_historical_effect_case(repo, mapping, binding):
    """Require a separately verified exact mapping; historical FAIL alone is insufficient."""
    from cell_review_policy import assess, load_review
    from scorecard import exact_ledger
    from snapshot import git

    require(binding is not None,'Independent effect-to-case mapping is required')
    ledger_path,directory,review_pin,authority,authority_pin=binding
    scope,review,witnesses=load_review(directory,review_pin,authority,authority_pin)
    ledger,entries,pin=exact_ledger(repo,review['commit'],ledger_path)
    require(pin==review['ledgerSha256'],'Effect-case mapping ledger differs')
    git(repo,'merge-base','--is-ancestor',mapping['referenceCommit'],review['commit'])
    assess(entries,ledger,scope,review,witnesses)
    digest=sha(canonical(mapping))
    expected='Historical effect-case mapping SHA-256: '+digest+'.'
    referenced={(claim['witness'],cell['id'],claim['kind']) for cell in review['cells'] for claim in cell['clauses']}
    matches=[row for key,row in witnesses.items() if key in referenced
             and row['kind']=='contract-divergence' and row.get('interpretation')==expected
             and row['results'].get('bind-import-alias-effect-to-recorded-case')=='PASS']
    require(len(matches)==1,'Independently reviewed effect-case mapping does not match the exact experiment')
    return dict(mappingSha256=digest,reviewSha256=review_pin,scopeSha256=review['scopeSha256'])

def written_test_vitality_subjects(row, source, view, blob_sizes, observation, *, linked_cases=None):
    """Use the existing exact consumer index; unsupported calls and assertions stay open."""
    from pathlib import PurePosixPath
    from snapshot import git
    from relationships import resolve
    from flow_evidence import written_reexports, written_target_assertions
    dependencies=set()

    path=PurePosixPath(row['path'])
    if (path.suffix!='.py' or not hasattr(source,'arguments') or not hasattr(view,'relationship_rows')
            or blob_sizes.get(str(path),262145)>262144):
        return {},()
    anchors=('tools/dex/clause_evidence.py','tools/dex/advisory_source.py','tools/dex/relationships.py','tools/dex/flow_evidence.py','tools/dex/unittest_observations.py','tools/dex/python_assertion_bindings.py','tools/dex/python_assertion_names.py')
    exact=source.exact
    original=exact.get(str(path),{})
    if (original.get('mode') not in ('100644','100755') or original.get('oid')!=row.get('revision')
            or not all(name in exact for name in anchors)):
        return {},()
    repo=source.arguments[0]
    subjects,owner_raw,checked={},None,set()
    not_examined,omitted_seen=set(),set()
    omitted=0
    counts=dict.fromkeys(('assertion','rejection','materialization','local-binding'),0)
    candidates=view.relationship_rows(row['id'],'consumer',65)
    for candidate in candidates[:64]:
        test=PurePosixPath(candidate['path'])
        obj=exact.get(str(test),{})
        if (candidate['relationship']!='python-import-candidate' or test.parent!=path.parent
                or test.suffix!='.py' or not test.name.startswith('test') or test in checked
                or obj.get('mode') not in ('100644','100755') or obj.get('oid')!=candidate['revision']
                or blob_sizes.get(str(test),262145)>262144 or resolve(exact,str(test),path.stem)!=[str(path)]):
            continue
        if len(checked)>=12:
            not_examined.add(str(test))
            continue
        checked.add(test)
        if owner_raw is None:
            for anchor in anchors:
                source.verify_policy(anchor)
            owner_raw=git(repo,'cat-file','blob',original['oid'])
            lookup=written_reexports(owner_raw,path,exact,blob_sizes,lambda oid:git(repo,'cat-file','blob',oid))
        facts=written_target_assertions(owner_raw,git(repo,'cat-file','blob',obj['oid']),path.stem,reexport=lookup)
        for case,symbol,line,assertion,import_line,call_line,column in facts:
            rejected=assertion.startswith(('assertRaises(', 'assertRaisesRegex('))
            projection=assertion.partition(' via ')[2]
            local=projection.startswith('local ')
            kind='rejection' if rejected else 'local-binding' if local else 'materialization' if projection else 'assertion'
            if rejected:
                label=f'Verify {case} at line {line} states {assertion} for {symbol}.'
                limits='Exception origin, sensitivity and wider coverage remain unverified.'
                relationship=('names the bound callable' if assertion.endswith(' callable')
                              else 'encloses a single call to')
            elif local:
                label=f'Verify {case} at line {line} asserts a {projection.removeprefix("local ")} from {symbol}.'
                route='retained' if projection.startswith('local retained ') else 'adjacent'
                limits=f'Only the {route} written local result is linked; execution and sensitivity remain unverified.'
                relationship=f'checks the {route} local result of'
            elif projection:
                label=f'Verify {case} at line {line} asserts the {projection} materialization of {symbol}.'
                limits='Only the materialized result is under written assertion; execution and sensitivity remain unverified.'
                relationship='checks materialization of the result of'
            else:
                label=f'Verify {case} at line {line} directly checks the result of {symbol}.'
                limits='Execution, effect and wider coverage remain unverified.'
                relationship='directly uses the result of'
            via=lookup(symbol)
            if via:
                target,origin,definition=via
                label+=f' Via re-export at line {origin}.'
                limits=f'Written sibling definition {target}:{definition}. '+limits
            key_for_bound=(str(test),label)
            if any(unit[:2]==key_for_bound for unit in subjects.values()):
                continue
            if len(label)>240 or (via and len(target)>120) or counts[kind]>=8:
                if key_for_bound not in omitted_seen:
                    omitted_seen.add(key_for_bound)
                    omitted+=1
                continue
            if via:
                dependencies.add(target)
            if linked_cases is not None:
                linked_cases.setdefault(str(test),set()).add(case)
            counts[kind]+=1
            key=f'written-target-{kind}-{counts[kind]}'
            subjects[key]=(str(test),label,observation('PASS',
                f'Written {assertion} {relationship} {symbol}; import line {import_line}; '
                f'call line {call_line}, UTF-8 column {column+1}. {limits}'))
    if omitted or not_examined or len(candidates)>64:
        subjects['written-target-projection-bounds']=(str(path),'Review written witness coverage beyond this bounded projection.',
            observation('UNKNOWN',f'Discovered but omitted by projection bounds: {omitted}. '
                f'Eligible consumers not examined: {len(not_examined)} within the indexed slice. '
                f'Additional indexed consumers outside the slice: {"present" if len(candidates)>64 else "not seen"}. '
                'These states do not establish witness absence or exhaustive per-file coverage.'))
    return subjects,(*anchors,*sorted(dependencies)) if subjects else ()


def verify_historical_test_contrast(repo, raw, pin, reference_ledger, adverse_binding, *, descriptor, mapping_binding=None, target=None):
    """Check a recorded function contrast and exact adverse witness without running tests."""
    from advisory_source import historical_python_contrast, written_unittest_assertion
    from cell_review import unique_fields
    from cell_review_policy import load_review, assess
    from qualification_evidence import sensitivity_observation, sensitivity_applicability
    from runtime_statement_evidence import fixture_files
    from scorecard import exact_ledger
    from snapshot import git, snapshot

    require(sha(raw)==pin,'Function contrast diagnostic differs from its exact pin')
    doc=json.loads(raw,object_pairs_hook=unique_fields)
    ref=doc['commit']
    ledger,entries,ledger_pin=exact_ledger(repo,ref,reference_ledger)
    require(doc['tree']==ledger['tree'] and doc['scope']=='ISOLATED_METHOD_REPLACEMENT_DIAGNOSTIC_NO_FORMAL_QUALIFICATION',
            'Function contrast diagnostic snapshot or method differs')
    source,test,effect_path,subject=(descriptor[k] for k in ('source','testPath','effectPath','subject'))
    effect_ledger,directory,review_pin,authority_path,authority_pin=adverse_binding
    scope,review,witnesses=load_review(directory,review_pin,authority_path,authority_pin)
    old=review['commit']
    prior,previous_entries,prior_pin=exact_ledger(repo,old,effect_ledger)
    require(prior_pin==review['ledgerSha256'] and doc['priorDiagnostic']['historicalDefectCommit']==old,
            'Historical function contrast does not bind the reviewed snapshot')
    git(repo,'merge-base','--is-ancestor',old,ref)
    rows,_=assess(previous_entries,prior,scope,review,witnesses)
    effect=next((r for r in rows if r['path']==effect_path),None)
    require(effect is not None and effect['admission']=='HELD','Historical effect is not an exact held cell')
    cid=effect['id']
    ref_claims=[c for recorded in review['cells'] if recorded['id']==cid for c in recorded['clauses']
                if c['kind']=='contract-divergence']
    require(len(ref_claims)==1,'Historical effect is not one independently reviewed claim')
    claim=witnesses[ref_claims[0]['witness'],cid,'contract-divergence']
    require(claim['results'].get(subject)=='FAIL','Historical contrast lacks the exact adverse verdict')
    bound,=[x for x in scope['scopes'] if (x['id'],x['kind'])==(cid,'contract-divergence')]
    original={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    historical={e.path:dict(mode=e.mode,oid=e.oid) for e in previous_entries}
    require(source in original and source in historical and test in original
            and (original[source]['oid'],historical[source]['oid'],original[test]['oid'])
                 ==(doc['sourceObject'],doc['oldObject'],doc['testObject'])
            and bound['dependencies'].get(source)==historical[source],
            'Source, historical defect or test object differs from the bound Git objects')
    related=descriptor['bindingHelper']
    require(original.get(related)==historical.get(related)==bound['dependencies'].get(related)
            and original[related]['oid']==doc['bindingHelperObject'],'Contrast binding helper differs')
    content=lambda oid:git(repo,'cat-file','blob',oid).decode('utf-8-sig').replace('\r\n','\n')
    contrast=historical_python_contrast(content(doc['sourceObject']),content(doc['oldObject']),descriptor['function'],
                                          doc['currentFunctionSha256'],doc['historicalFunctionSha256'])
    require(contrast is not None,'Historical function substitution does not reproduce from Git')
    hits=[row for row in doc['exactAssertionFailures'] if descriptor['exactCase']==row['case']]
    require(len(hits)==1 and doc['priorDiagnostic']['test']==descriptor['testName'].split('.')[-1],
            'Expected one exact independently identified defect case')
    line,assertion=hits[0]['line'],hits[0]['assertion']
    require(written_unittest_assertion(content(doc['testObject']),descriptor['testName'],line,assertion)
            and sensitivity_observation(reference=doc['reference'],changed=doc['change'],contract_effect='VIOLATED')=='DETECTED',
            'Healthy and exact assertion failure evidence is missing or incompatible')
    mapping=dict(schema='eveos.dex.historical-effect-case-binding.v1',diagnosticSha256=pin,
        effect=dict(commit=old,tree=prior['tree'],reviewSha256=review_pin,scopeSha256=review['scopeSha256'],
                    authoritySha256=authority_pin,claimSha256=ref_claims[0]['claimSha256']),
        descriptor=descriptor,case=hits[0],referenceCommit=ref,referenceTree=ledger['tree'],
        sourceObjects={key:doc[key] for key in ('sourceObject','oldObject','testObject','bindingHelperObject',
                                               'currentFunctionSha256','historicalFunctionSha256')})
    mapping_proof=check_historical_effect_case(repo,mapping,mapping_binding)
    head,_,target_entries=snapshot(repo,target or ref)
    if head!=ref: git(repo,'merge-base','--is-ancestor',ref,head)
    current={e.path:dict(mode=e.mode,oid=e.oid) for e in target_entries}
    deps=fixture_files('dex-native',original)|{source,test,related}
    changed=sorted({p for p in deps if original.get(p)!=current.get(p)}
                   | (fixture_files('dex-native',current)^fixture_files('dex-native',original)))
    return dict(reportSha256=pin,referenceCommit=ref,targetCommit=head,reviewSha256=review_pin,
                scopeSha256=review['scopeSha256'],assertionLine=line,recordedSensitivity='DETECTED',effectCaseMapping=mapping_proof,
                effectScope='ONE_INDEPENDENT_ADVERSE_FAMILY',changedDependencies=changed,
                boundedApplicability=sensitivity_applicability(ref,head,ledger_pin,deps,changed,None),
                wholeQualificationCarried=False,executedDuringVerification=False)

def read_historical_contrast_reference(repo, binding, packet, scope, target):
    """Resolve typed stored evidence by digest; absent legacy mode returns None."""
    from pathlib import PurePosixPath
    from cell_review import HEX, read_bounded, unique_fields

    if binding is None:
        return None
    path,pin=binding
    path=Path(path).absolute()
    raw=read_bounded(path)
    doc=json.loads(raw,object_pairs_hook=unique_fields)
    if not isinstance(doc,dict) or doc.get('schema')!='eveos.dex.historical-contrast-reference.v1':
        return None
    require(sha(raw)==pin,'Historical contrast reference digest differs')
    require(doc['cohort']=={'packetSha256':sha(canonical(packet)),'scopeSha256':packet['scopeSha256']}
            and (scope['commit'],scope['tree'])==(packet['commit'],packet['tree']),
            'Historical contrast reference belongs to a different cohort')
    locations=('diagnostic','referenceLedger','adverseLedger','adverseReview','adverseAuthority',
               'mappingLedger','mappingReview','mappingAuthority')
    require(set(doc['artifacts'])==set(locations),'Historical contrast references are incomplete')
    root=path.parent

    def pinned(item):
        require(isinstance(item,dict) and set(item)=={'path','sha256'} and HEX.fullmatch(item['sha256']),
                'Historical contrast reference requires a path and digest')
        rel=PurePosixPath(item['path'])
        require(rel.parts and not rel.is_absolute() and '..' not in rel.parts and rel.as_posix()==item['path']
                and ':' not in item['path'] and chr(92) not in item['path'],'Historical contrast path escapes the evidence root')
        local=root.joinpath(*rel.parts)
        data=read_bounded(local)
        require(sha(data)==item['sha256'],'Historical contrast evidence bytes differ')
        return local,item['sha256'],data

    refs={name:pinned(doc['artifacts'][name]) for name in locations}
    def review(prefix):
        ledger=refs[prefix+'Ledger'][0]
        review_doc,review_pin,_=refs[prefix+'Review']
        authority,authority_pin,_=refs[prefix+'Authority']
        require(review_doc.name=='review.json','Historical contrast review filename is invalid')
        return ledger,review_doc.parent,review_pin,authority,authority_pin
    _,diagnostic_pin,diagnostic=refs['diagnostic']
    result=verify_historical_test_contrast(repo,diagnostic,diagnostic_pin,refs['referenceLedger'][0],
        review('adverse'),descriptor=doc['descriptor'],mapping_binding=review('mapping'),target=target)
    return dict(result,referenceSha256=pin,referenceScope='DETACHED_RECORDED_HISTORICAL_ONLY')

def read_bundle(path, prefix, rowname, schema):
    with zipfile.ZipFile(path) as z:
        require(len(z.namelist()) == len(set(z.namelist())), 'Duplicate archive member')
        raw = z.read(prefix+'summary.json')
        summary = json.loads(raw)
        receipt = json.loads(z.read('receipt.json'))
        require(summary == receipt['summary'] and summary['schema'] == schema, 'Receipt summary mismatch')
        require(summary['qualification'] == 'NOT_QUALIFIED' and summary['healthScore'] is None, 'Unexpected qualification')
        artifacts = {n: z.read(prefix+n) for n in summary['artifactHashes']}
        require(all(sha(v)==summary['artifactHashes'][n] for n,v in artifacts.items()), 'Artifact hash mismatch')
        rows = [json.loads(line) for line in artifacts[rowname].splitlines()]
        return summary, {'summary.json': raw, **artifacts}, rows


def indexed(rows, summary):
    byid = {r['id']:r for r in rows}
    require(len(byid)==len(rows)==summary['records'] and len({r['path'] for r in rows})==len(rows), 'Inventory mismatch')
    require(all(r['evidenceFingerprint']==summary['evidenceFingerprint'] and r['qualification']=='NOT_QUALIFIED' for r in rows), 'Stale or qualified record')
    return byid


def group_reconstruction(rows, kind, count_key, match_key, percent_key, state_key):
    groups=defaultdict(list)
    matched=defaultdict(set)
    for i,r in rows.items():
        units=r['units']
        require(len({u['ordinal'] for u in units})==len(units)==r[count_key], 'Invalid definition inventory')
        require(bool(units)==(r[state_key]=='MEASURED'), 'Invalid definition state')
        for u in units:
            require(r['partition'] in ('source','test'), 'Invalid definition partition')
            groups[(r['partition'],u['fingerprint'])].append((i,u['ordinal']))
    result=[]
    for (partition,key),members in sorted(groups.items()):
        if len({i for i,_ in members})<2: continue
        result.append(dict(kind=kind,partition=partition,key=key,members=[dict(id=i,ordinal=o) for i,o in sorted(members)]))
        for i,o in members:matched[i].add(o)
    for i,r in rows.items():
        count=r[count_key]; hits=len(matched[i])
        require(r[match_key]==hits and r[percent_key]==(round(100*hits/count,4) if count else None), 'Structural score mismatch')
    return result, matched


def exact_reconstruction(rows):
    groups=defaultdict(list); peers=set(); result=[]
    for i,r in rows.items():
        if r['exactObjectState']=='MEASURED':groups[(r['partition'],r['revision'])].append(i)
    for (partition,key),ids in sorted(groups.items()):
        if len(ids)>1:
            result.append(dict(kind='exact-object',partition=partition,key=key,ids=sorted(ids)));peers.update(ids)
    for i,r in rows.items():
        require(r['exactObjectPeer']==(i in peers if r['exactObjectState']=='MEASURED' else None), 'Exact object mismatch')
    return result,peers


def reconcile(obs, py, js, summaries, artifacts):
    for left,right,material in zip(summaries,summaries[1:],artifacts):
        require(right['priorEvidenceFingerprint']==left['evidenceFingerprint'], 'Evidence chain mismatch')
        require(all(sha(material[n])==v for n,v in right['inputHashes'].items()), 'Predecessor artifact mismatch')
    require(len({(s['commit'],s['tree'],s['records']) for s in summaries})==1, 'Snapshot mismatch')
    a,b,c=[indexed(rows,s) for rows,s in zip((obs,py,js),summaries)]
    require(a.keys()==b.keys()==c.keys(), 'Missing cell')
    for i,r in a.items():
        require(all(tuple(r[k] for k in KEYS)==tuple(x[i][k] for k in KEYS) for x in (b,c)), 'Cell identity or revision mismatch')
        require(all(v['score'] is None for v in r['clauses'].values()), 'Unexpected health score')
        require(b[i]['partition']==c[i]['partition'], 'Partition mismatch')
        for x in (b[i],c[i]):
            require(all(x[k] is None for k in ('freshnessScore','redundancyScore','outdatedScore')), 'Unexpected health score')
    exact,peers=exact_reconstruction(b)
    pg,pm=group_reconstruction(b,'python-exact-ast','eligiblePythonDefinitions','matchedPythonDefinitions','structuralOverlapPercent','pythonState')
    jg,jm=group_reconstruction(c,'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState')
    require(exact+pg==json.loads(artifacts[1]['clone-groups.json']), 'Python/object groups mismatch')
    require(jg==json.loads(artifacts[2]['js-clone-groups.json']), 'JavaScript groups mismatch')
    groups=exact+pg+jg
    memberships=defaultdict(list)
    for g in groups:
        gid=sha(canonical(g))
        for i in set(g.get('ids',[]))|{m['id'] for m in g.get('members',[])}:memberships[i].append(gid)
    records=[]; queues=defaultdict(list)
    analyzer=sha(Path(__file__).read_bytes())
    for i,r in sorted(a.items()):
        p,j=b[i],c[i]
        count=p['eligiblePythonDefinitions']+j['eligibleJSDefinitions']
        hits=len(pm[i])+len(jm[i]); percent=round(100*hits/count,4) if count else None
        # Compare exact fractions, not rounded percentages, at the priority boundary.
        priority='PRIORITY_REVIEW' if i in peers or (count and 100*hits>THRESHOLD*count) else 'REVIEW' if hits else 'NO_MATCH_DETECTED' if count else 'NOT_MEASURED'
        evidence=dict(analyzer=analyzer,snapshot=summaries[0]['tree'],revision=r['revision'],inputs=[s['evidenceFingerprint'] for s in summaries],groups=sorted(memberships[i]),observation=sha(canonical(r)))
        profile=dict(**{k:r[k] for k in KEYS},partition=p['partition'],qualification='NOT_QUALIFIED',evidenceFingerprint=sha(canonical(evidence)),evidence=evidence,
            clauses={k:dict(state='UNASSESSED',score=None) for k in r['clauses']},reviewFlags=r['reviewFlags'],
            duplicationObservation=dict(eligibleDefinitions=count,matchingDefinitions=hits,structuralOverlapPercent=percent,exactObjectPeer=p['exactObjectPeer'],pythonState=p['pythonState'],jsState=j['jsState'],priority=priority,scope='eligible-definitions-only',redundancyConfirmed=False))
        records.append(profile)
        for flag in r['reviewFlags']:queues[flag].append(i)
        if priority in ('PRIORITY_REVIEW','REVIEW'):queues['structural-'+priority.lower().replace('_','-')].append(i)
    summary=dict(schema=SCHEMA,status='DEX04D_CLAUSE_EVIDENCE_PASS',commit=summaries[0]['commit'],tree=summaries[0]['tree'],records=len(records),qualification='NOT_QUALIFIED',healthScore=None,healthScoresIssued=0,
        groups=dict(Counter(g['kind'] for g in groups)),reviewCounts={k:len(v) for k,v in sorted(queues.items())},priorEvidenceFingerprints=[s['evidenceFingerprint'] for s in summaries],
        eligibleDefinitions=sum(r['duplicationObservation']['eligibleDefinitions'] for r in records),matchingDefinitions=sum(r['duplicationObservation']['matchingDefinitions'] for r in records),
        partitions={lane:dict(Counter(r['duplicationObservation']['priority'] for r in records if r['partition']==lane)) for lane in ('source','test',None) if lane is not None})
    return records,groups,dict(queues),summary


def run(observations,python_receipt,js_receipt,out):
    bundles=[read_bundle(observations,'assessment/','observations.jsonl','eveos.dex.assessment-observations.v1'),read_bundle(python_receipt,'measurement/','measurements.jsonl','eveos.dex.structural-measurement.v1'),read_bundle(js_receipt,'measurement/','js-measurements.jsonl','eveos.dex.js-measurement.v1')]
    summaries,artifacts,rows=zip(*bundles)
    records,groups,queues,summary=reconcile(*rows,summaries,artifacts)
    files={'clause-evidence.jsonl':b''.join(canonical(r) for r in records),'review-groups.json':canonical(groups),'review-queues.json':canonical(queues)}
    summary['artifactHashes']={n:sha(v) for n,v in files.items()}
    summary['analyzerSha256']=sha(Path(__file__).read_bytes())
    summary['evidenceFingerprint']=sha(canonical(summary))
    out.mkdir(parents=True,exist_ok=False)
    for n,v in files.items():(out/n).write_bytes(v)
    (out/'summary.json').write_bytes(canonical(summary))
    print(summary['status'],json.dumps(summary,sort_keys=True));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('observations','python-receipt','js-receipt','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.observations,a.python_receipt,a.js_receipt,a.out)
