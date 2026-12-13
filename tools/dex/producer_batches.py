"""Execute exact, disjoint native producer packets using a pinned assessment queue."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

from advisory_query import View
from advisory_search import written_document_checks, written_path_presence_uses
from bulk_assessment import base_inventory, load_json, pinned
from cell_review import ARTIFACT_NAME, CLAUSES, HEX, canonical, read_bounded, require, sha
from cohort_admission import write_result
from cohort_packet import CohortSource, external, prepare, verified_packet
from cohort_populations import SEMANTIC
from js_measurement import PARSER_SHA
from manifest_observations import POLICY as MANIFEST_POLICY
from named_case_evidence import summarize_proof_gaps, test_vitality_prerequisites
from producer_methods import POLICY, ProducerMethods
from runtime_statement_evidence import SCHEMA as EXECUTION_SCHEMA, read_receipts
from snapshot import git

LEGACY_SCHEMA='eveos.dex.producer-batches.v1'
SCHEMA='eveos.dex.producer-batches.v2'
EVALUATOR='tools/dex/producer_batches.py'
EVALUATOR_OBJECTS=(EVALUATOR,POLICY,MANIFEST_POLICY,'tools/dex/cohort_admission.py')
# These v1 publishers emitted different pin inventories under the same schema.
LEGACY_OWNER_COUNTS={
    'f26d04002c002535974b409a68d2c5e8678fce89':2,
    **dict.fromkeys(('59e95fa13b818e3700e32c26614f08501792b24e','97204ab5efe182e2a5392cf70f8f007bcea6928a',
                     '0eb2e8440e83ec22da7b0e18a94cb65364172da8','2c257a23794150b0a3e15db9ed8c50ff5d6b27e3',
                     'bb5ae4a160a9deed2d7d3714f55c36da27ae8ff0'),3),
    '3d65b938e35c9687898675ea4d84cd4432179d81':4,
}
SEMANTIC_CLAUSES=frozenset({'documentation-vitality','test-vitality','dup-code','outdated-code'})
DOCUMENT_READER_EVALUATORS=('tools/dex/advisory_search.py','tools/dex/role_obligations.py')
DOCUMENT_READER_UNITS={
    'WRITTEN_MARKDOWN_CONTENT_FILTER':(
        'written-conditional-content-filter',
        'Verify the written conditional hygiene content filter.',
        'The guard conditionally screens working-copy or staged Markdown for absolute machine paths. No file-specific execution or actual readership is established.'),
    'WRITTEN_ENGINEERING_PATH_CLASSIFICATION':(
        'written-path-classification',
        'Verify that the context inventory classifies this exact path.',
        'The inventory classifies the document by path only. No content read, execution or usefulness is established.'),
}


def bind_document_reader_subjects(cell, exact, checks):
    clause=cell['clauses']['dead-file']
    if clause['method']!=SEMANTIC or 'documented-role' not in clause['subjects']:
        return
    path=cell['path']
    key=(path,exact[path]['oid'])
    for item in checks.get(key,()):
        reader=item['reader']
        if exact.get(reader,{}).get('oid')!=item['readerRevision']:
            continue
        if item['scope']=='WRITTEN_PATH_PRESENCE_REQUIREMENT':
            check=item['check']
            unit='written-required-path-'+check
            contract='Verify that the named repository check requires this specific path.'
            reason=f'The exact owner declares a {check} requirement for this path; omission would fail that named check. Continued necessity, content use and readership are not established.'
        else:
            unit,contract,reason=DOCUMENT_READER_UNITS[item['scope']]
        require(unit not in clause['subjects'],'Duplicate written document reader subject')
        clause['subjects'][unit]=dict(path=reader,contract=contract)
        clause['observations'][unit]=dict(result='PASS',reason=reason)
        clause['evidence']=sorted(set(clause['evidence'])|{reader,EVALUATOR,*DOCUMENT_READER_EVALUATORS})



def prior_queue(path, pin, source):
    if path is None:
        require(pin is None,'The queue SHA-256 requires its archive')
        return {}
    raw=pinned(path.resolve(),pin)
    from io import BytesIO
    with ZipFile(BytesIO(raw)) as archive:
        names=archive.namelist()
        require(len(names)==len(set(names)) and len(names)<=4096,'Invalid assessment queue membership')
        manifest=load_json(archive.read('CONTINUITY-MANIFEST.json'))
        require(set(names)==set(manifest)|{'CONTINUITY-MANIFEST.json'},'Queue manifest membership differs')
        require(all(entry.file_size<=16*1024*1024 for entry in archive.infolist()),'Queue entry exceeds scope budget')
        require(all(sha(archive.read(name))==digest for name,digest in manifest.items()),'Queue payload digest differs')
        index=load_json(archive.read('index.json'))
        head,tree=index['commit'],index['tree']
        repo,_,_=source.arguments
        require(git(repo,'rev-parse','--verify',head+'^{tree}').decode().strip()==tree,'Queue source tree differs')
        git(repo,'merge-base','--is-ancestor',head,source.ledger['commit'])
        cells={}
        totals=Counter()
        batch_paths=[row['path'] for row in index['batches']]
        require(len(batch_paths)==len(set(batch_paths)) and set(batch_paths)<=set(manifest),
                'Queue repeats or omits a manifested batch')
        for batch in index['batches']:
            data=load_json(archive.read(batch['path']))
            require((data['commit'],data['tree'],data.get('registrySha256'))==
                    (head,tree,index['registrySha256']),'Queue batch source pins differ')
            entries=data['cells']
            require(0<len(entries)==batch['cells']<=48,'Queue batch cell count differs')
            count=0
            for cell in entries:
                kinds=[row['clause'] for row in cell['obligations']]
                require(cell['cell'] not in cells and 0<len(kinds)==len(set(kinds))
                        and set(kinds)<=CLAUSES,'Duplicate or unknown queue obligation')
                cells[cell['cell']]=(cell['path'],cell['revision'])
                count+=len(kinds)
                totals.update(kinds)
            require(count==batch['obligations'],'Queue batch obligation count differs')
        require(dict(totals)==index['obligationsByClause'],'Queue obligation census differs')
    return cells


def publish_once(path, data):
    write_result(path,data,conflict='Existing producer run binding differs')


def check_inventory(source, view, registry, pin):
    raw=pinned(registry.resolve(),pin)
    commit,tree,digest,inventory,packets=base_inventory(registry)
    require((commit,tree,digest)==(source.ledger['commit'],source.ledger['tree'],source.digest),
            'Draft registry belongs to a different ledger')
    require(view.summary['ledgerSha256']==source.digest and inventory.keys()==view.rows.keys(),
            'Native advisory scorecard differs from the draft registry')
    for cell,(path,revision,mode,subsystem,category) in inventory.items():
        row=view.rows[cell]
        record=source.by_path.get(path,{})
        require((path,revision,mode,subsystem,category)==tuple(row[key] for key in
                ('path','revision','mode','subsystem','category'))
                and (cell,revision,mode)==(record.get('id'),record.get('oid'),record.get('mode')),
                'Assessment inventory differs from exact Git ledger or advisory row')
    require(raw==pinned(registry.resolve(),pin),'Draft registry changed during inspection')
    done=Counter(cell for cell,_ in packets)
    require(all(value==len(CLAUSES) for value in done.values()),'Existing producer packet is not a full cell record')
    return inventory,done


def missing_prerequisites(packet, test_proof=None):
    """Use the exact producer decisions to identify shared evidence requirements."""
    for cell in packet['cells']:
        for kind,clause in cell['clauses'].items():
            if clause['disposition']!='UNRESOLVED':
                continue
            gates = {'release:'+name for name in clause['missingReleaseGates']}
            unknown = {('fixture-statement-entry' if unit.startswith('statement-') else unit)
                       for unit,row in clause['observations'].items() if row['result']=='UNKNOWN'}
            if clause.get('populationHold') or not (gates or unknown):
                unknown.add('establish-'+kind+'-population')
            if kind=='test-vitality':
                unknown.update(test_vitality_prerequisites(clause['observations'],(test_proof or {}).get(cell['id'],())))
            bounded = any(row['result']!='UNKNOWN' for row in clause['observations'].values())
            for need in sorted(gates|unknown):
                yield cell['id'],kind,need,bounded


def summarize_prerequisites(receipts, view):
    groups = defaultdict(list)
    for receipt in receipts:
        for cell,kind,need,bounded in receipt.pop('prerequisites'):
            row = view.rows[cell]
            groups[need,row['category']].append((row,kind,bounded))
    summary = [dict(requirement=need,category=category,obligations=len(items),
                    cells=len({row['id'] for row,_,_ in items}),
                    clauses=dict(Counter(kind for _,kind,_ in items)),
                    criticality=dict(Counter(row['criticality'] for row,_,_ in items)),
                    subsystems=sorted({row['subsystem'] for row,_,_ in items}),
                    fixtureCandidates=sorted({contract['fixture'] for row,_,_ in items
                                              for contract in row['advisory'].get('nativeContracts',[])})[:12],
                    storageOwnershipGroups=len(set().union(*(view.storage_group_membership.get(row['id'],())
                                              for row,_,_ in items))) if need=='storage-mutation-authority' else 0,
                    obligationsWithBoundedObservations=sum(bounded for _,_,bounded in items),
                    examples=sorted({row['path'] for row,_,_ in items})[:4])
               for (need,category),items in groups.items()]
    return sorted(summary,key=lambda row:(-row['obligations'],-row['obligationsWithBoundedObservations'],
                                         row['requirement'],row['category']))


def runtime_inputs(paths, parser, source):
    if not paths and parser is None:
        return []
    require(paths and parser is not None,'Runtime receipts and a pinned flow parser are required together')
    require(sha(read_bounded(parser.resolve()))==PARSER_SHA,'Producer flow parser hash mismatch')
    expected = (source.ledger['commit'],source.ledger['tree'],source.digest)
    result = []
    for digest,raw in read_receipts(paths):
        document = load_json(raw)
        require((document.get('commit'),document.get('tree'),document.get('ledgerSha256'))==expected
                and document.get('schema')==EXECUTION_SCHEMA and document.get('status')=='PASS',
                'Producer runtime evidence differs from the exact snapshot')
        rows = document.get('cells')
        require(isinstance(rows,list) and 0<len(rows)<=48 and all(isinstance(row,dict) for row in rows),
                'Invalid producer runtime cell population')
        identities = set()
        for row in rows:
            exact = source.by_path.get(row.get('path'),{})
            key = row.get('id')
            require(isinstance(key,str) and key not in identities and
                    (key,row.get('revision'))==(exact.get('id'),exact.get('oid')),
                    'Producer runtime evidence covers a different cell revision')
            identities.add(key)
        result.append((digest,raw,identities))
    return result


def semantic_inputs(bindings, source, release_pin, selected, flow_parser):
    """Reuse complete semantic producer scopes verified on the current snapshot."""
    require(len(bindings)<=12 and len({pin for _,pin in bindings})==len(bindings),
            'Repeated or excessive semantic producer inputs')
    accepted={}
    for directory,pin in bindings:
        directory=Path(directory)
        packet,_=verified_packet(*source.arguments,directory,pin,flow_parser=flow_parser,source=source)
        require(packet['releaseSha256']==release_pin,'Semantic producer evidence uses a different release')
        plan=load_json(pinned((directory/'plan.json').resolve(),packet['planSha256']))
        declared={row['path']:row['clauses'] for row in plan['cells']}
        for cell in packet['cells']:
            if cell['id'] not in selected:
                continue
            for kind in SEMANTIC_CLAUSES:
                decision=cell['clauses'][kind]
                clause=declared[cell['path']][kind]
                if (clause.get('method')!=SEMANTIC or clause.get('applicability')!='eligible'
                        or decision['disposition'] not in {'READY_FOR_REVIEW','FINDING'}):
                    continue
                key=(cell['path'],kind)
                require(key not in accepted,'Conflicting semantic producer assessments for '+cell['path']+' '+kind)
                accepted[key]=dict(clause,semanticSource=dict(packetSha256=pin,producer=packet['producer'],
                    scopeFingerprint=decision['scopeFingerprint'],assessmentId=decision['assessmentId']))
    return accepted


def execute(repo, ref, ledger, registry, registry_pin, scorecard, scorecard_pin, release, release_pin,
            output, *, queue=None, queue_pin=None, producer='Nova', batch_size=48, max_batches=None, jobs=1,
            cells=(), flow_parser=None, runtime_paths=(), semantic_packets=()):
    start=perf_counter()
    require(1<=batch_size<=48 and 1<=jobs<=8 and (max_batches is None or max_batches>=1),
            'Invalid producer batch budget')
    require(ARTIFACT_NAME.fullmatch(producer),'Invalid producer principal')
    source=CohortSource(repo,ref,ledger)
    for name in (*EVALUATOR_OBJECTS,'tools/dex/advisory_health.py'):
        source.verify_policy(name)
    commit,tree=source.ledger['commit'],source.ledger['tree']
    view=View(repo,commit,scorecard,scorecard_pin)
    release_bytes=pinned(release.resolve(),release_pin)
    source.release_gates(release_bytes)
    inventory,done=check_inventory(source,view,registry,registry_pin)
    previous=prior_queue(queue,queue_pin,source)
    selected={view.identify(key) for key in cells}
    require(len(selected)==len(cells),'Representative scope repeats a cell')
    population=selected or set(inventory)
    missing=population-done.keys()
    def supported(cell):
        return inventory[cell][2] in ('100644','100755')
    pending=[cell for cell in previous if cell in missing and supported(cell)]
    pending.extend(cell for cell in sorted(missing-previous.keys()) if supported(cell))
    unsupported={cell for cell in missing if not supported(cell)}
    runtime=runtime_inputs(runtime_paths,flow_parser,source)
    revised=[cell for cell in previous.keys() & population if tuple(inventory[cell][:2])!=previous[cell]]
    chunks=[pending[offset:offset+batch_size] for offset in range(0,len(pending),batch_size)]
    semantics=semantic_inputs(semantic_packets,source,release_pin,set(pending),flow_parser)
    binding=dict(schema=SCHEMA,commit=commit,tree=tree,ledgerSha256=source.digest,registrySha256=registry_pin,
                 scorecardSha256=scorecard_pin,releaseSha256=release_pin,queueSha256=queue_pin,producer=producer,
                 batchSize=batch_size,orderedIdentitiesSha256=sha(canonical(pending)),
                 evaluatorObjects={path:source.exact[path]['oid'] for path in EVALUATOR_OBJECTS})
    if selected:
        binding['selectedCellsSha256']=sha(canonical(sorted(selected)))
    if runtime:
        binding.update(flowParserSha256=PARSER_SHA,runtimeReceiptSha256=[digest for digest,_,_ in runtime])
    if semantic_packets:
        binding['semanticPacketSha256']=sorted(pin for _,pin in semantic_packets)
    document_checks={}
    if any(inventory[cell][0].lower().endswith('.md') for cell in pending):
        for path in DOCUMENT_READER_EVALUATORS:
            source.verify_policy(path)
        document_checks=written_document_checks(repo,source.entries)
        for key,uses in written_path_presence_uses(repo,source.entries).items():
            document_checks.setdefault(key,[]).extend(uses)
    output=external(output,repo)
    require(output.parent.is_dir(),'Producer output parent must exist')
    output.mkdir(exist_ok=True)
    binding_path=output/'binding.json'
    publish_once(binding_path,canonical(binding))
    methods=ProducerMethods(source,view)
    require(all(path.is_file() and path.resolve()==path for path in (registry.resolve(),release.resolve())),
            'Producer evidence paths must be canonical files')

    def run(item):
        index,cells=item
        name=f'producer-{index:05}'
        folder=output/name
        scope=set(cells)
        offered=[(digest,raw,scope & ids) for digest,raw,ids in runtime if scope & ids]
        executed=set().union(*(ids for _,_,ids in offered))
        test_proof={} if selected else None
        plan=methods.plan(name,producer,cells,executed=executed,test_proof=test_proof)
        for cell in plan['cells']:
            if document_checks:
                bind_document_reader_subjects(cell,source.exact,document_checks)
            for kind,current in cell['clauses'].items():
                imported=semantics.get((cell['path'],kind))
                if imported and not any(item['result']=='FAIL' for item in current.get('observations',{}).values()):
                    cell['clauses'][kind]=imported
        plan_pin=sha(canonical(plan))
        created=False
        if not folder.exists():
            with TemporaryDirectory(prefix='.producer-batch-',dir=output) as temp:
                scratch=Path(temp)
                plan_path=scratch/'plan.json'
                plan_path.write_bytes(canonical(plan))
                release_path=scratch/'release.json'
                release_path.write_bytes(release_bytes)
                paths=[]
                for digest,raw,_ in offered:
                    path=scratch/(digest+'.json')
                    path.write_bytes(raw)
                    paths.append(path)
                stage=scratch/'packet'
                prepare(repo,ref,ledger,plan_path,stage,release_path,flow_parser=flow_parser,
                        runtime_receipts=paths,source=source)
                try:
                    stage.rename(folder)
                    created=True
                except OSError:
                    if not folder.is_dir():
                        raise
        packet_pin=sha(read_bounded(folder/'packet.json'))
        packet,_=verified_packet(repo,ref,ledger,folder,packet_pin,flow_parser=flow_parser,source=source)
        require(packet['planSha256']==plan_pin and packet['releaseSha256']==release_pin
                and packet.get('executionReceipts',[])==[digest for digest,_,_ in offered]
                and {row['id'] for row in packet['cells']}==set(cells),
                'Stored producer shard differs from the pinned assessment plan')
        return dict(path=name,packetSha256=packet_pin,scopeSha256=packet['scopeSha256'],
                    cells=len(cells),created=created,counts=packet['clauseCounts'],
                    prerequisites=list(missing_prerequisites(packet,test_proof)) if selected else [],
                    testProof=[dict(cell=cell['id'],revision=view.rows[cell['id']]['revision'],
                                    cases=test_proof[cell['id']])
                               for cell in packet['cells']
                               if test_proof and test_proof.get(cell['id'])
                               and cell['clauses']['test-vitality']['disposition']=='UNRESOLVED'])

    indexed=list(enumerate(chunks,1))
    existing=[item for item in indexed if (output/f'producer-{item[0]:05}').exists()]
    present={i for i,_ in existing}
    fresh=[item for item in indexed if item[0] not in present]
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        receipts=list(workers.map(run,existing+fresh[:max_batches]))
    prerequisites=summarize_prerequisites(receipts,view)
    proof_advisory=summarize_proof_gaps(receipts)
    counts={kind:Counter() for kind in sorted(CLAUSES)}
    for receipt in receipts:
        for kind,count in receipt['counts'].items():
            counts[kind].update(count)
    evaluated=sum(sum(row.values()) for row in counts.values())
    fresh_ready=sum(table.get('READY_FOR_REVIEW',0) for receipt in receipts if receipt['created']
                    for table in receipt['counts'].values())
    complete=len(receipts)==len(chunks) and not unsupported
    receipt_pin=None
    if complete:
        manifest=canonical(dict(**binding,complete=True,packets=[
            {key:row[key] for key in ('path','packetSha256','scopeSha256','cells')}
            for row in sorted(receipts,key=lambda row:row['path'])]))
        publish_once(output/'producer-packets.json',manifest)
        receipt_pin=sha(manifest)
    elapsed=perf_counter()-start
    return dict(**binding,complete=complete,producerManifestSha256=receipt_pin,activeCells=len(inventory),
        sourceProducerRecords=len(done)*len(CLAUSES),producerRecordsAdded=evaluated,dispositionsByClause=counts,
        newlyEvaluatedRecords=sum(row['cells']*len(CLAUSES) for row in receipts if row['created']),
        replayedProducerRecords=sum(row['cells']*len(CLAUSES) for row in receipts if not row['created']),
        obligationsStillMissing=len(inventory)*len(CLAUSES)-len(done)*len(CLAUSES)-evaluated,
        scopeCells=len(population),scopeObligationsStillMissing=len(missing)*len(CLAUSES)-evaluated,
        newlyReviewReadyClauses=fresh_ready,newlyReviewReadyPerSecond=round(fresh_ready/max(elapsed,1e-9),2),
        scopedRuntimeCells=len(population & set().union(*(ids for _,_,ids in runtime))),
        missingEvidenceGroups=prerequisites,
        **({'testVitalityProofGaps':proof_advisory} if selected else {}),
        unsupportedCells=sorted(unsupported),revisedQueueCells=len(revised),retiredQueueCells=len(previous.keys()-inventory.keys()),
        independentlyAdmittedCellsAdded=0,elapsedSeconds=round(elapsed,6),
        evaluatedRecordsPerSecond=round(evaluated/max(elapsed,1e-9),2),expectedBatches=len(chunks),
        packets=sorted(receipts,key=lambda row:row['path']))


def manifest_cohorts(directory, pin, source):
    raw=pinned((directory/'producer-packets.json').absolute(),pin)
    manifest=load_json(raw)
    schema=manifest.get('schema')
    require(schema in (SCHEMA,LEGACY_SCHEMA) and manifest.get('complete') is True
            and (manifest['commit'],manifest['tree'],manifest['ledgerSha256'])==
                (source.ledger['commit'],source.ledger['tree'],source.digest),
            'Producer manifest does not cover the exact completed snapshot')
    recorded=manifest.get('evaluatorObjects')
    owner=source.exact.get(EVALUATOR,{}).get('oid')
    legacy_count=LEGACY_OWNER_COUNTS.get(owner)
    require((schema==LEGACY_SCHEMA)==(legacy_count is not None),
            'Producer manifest schema differs from the pinned publisher generation')
    required=EVALUATOR_OBJECTS[:legacy_count] if legacy_count else EVALUATOR_OBJECTS
    require(isinstance(recorded,dict) and set(recorded)==set(required)
            and all(source.exact.get(path,{}).get('mode') in ('100644','100755')
                    and source.exact[path]['oid']==recorded[path] for path in required),
            'Producer manifest evaluator objects differ from the exact snapshot')
    results=[]
    for index,row in enumerate(manifest['packets'],1):
        require(row['path']==f'producer-{index:05}' and type(row['cells']) is int and 1<=row['cells']<=48
                and all(isinstance(row[key],str) and HEX.fullmatch(row[key])
                        for key in ('packetSha256','scopeSha256')),
                'Unexpected producer packet sequence or malformed object bindings')
        results.append((directory/row['path'],row['packetSha256'],row['scopeSha256'],row['cells']))
    order=manifest.get('orderedIdentitiesSha256')
    require(isinstance(order,str) and HEX.fullmatch(order),'Producer manifest lacks its pinned ordered population')
    return results,order


def arguments(sub):
    cmd=sub.add_parser('produce-cell-assessments',help='Materialize and replay exact native producer assessment packets')
    for name in ('repo','ledger','registry','scorecard','release','out'):
        cmd.add_argument('--'+name,type=Path,required=True)
    for name in ('registry','scorecard','release'):
        cmd.add_argument('--'+name+'-sha256',required=True)
    cmd.add_argument('--ref',default='HEAD')
    cmd.add_argument('--queue',type=Path)
    cmd.add_argument('--queue-sha256')
    cmd.add_argument('--producer',default='Nova')
    cmd.add_argument('--batch-size',type=int,default=48)
    cmd.add_argument('--max-batches',type=int)
    cmd.add_argument('--jobs',type=int,default=1)
    cmd.add_argument('--cell',action='append',default=[],help='Restrict this run to the given exact path or cell identity')
    cmd.add_argument('--flow-parser',type=Path,help='Pinned Acorn for replaying exact runtime receipts')
    cmd.add_argument('--runtime-receipt',type=Path,action='append',default=[])
    cmd.add_argument('--semantic-packet',nargs=2,metavar=('DIR','SHA256'),action='append',default=[],
                     help='Reuse complete producer semantic clauses from a verified current cohort packet')
