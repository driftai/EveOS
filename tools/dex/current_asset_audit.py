"""Prospective exact scoped FAST asset child. Never reinterpret historical guard logs."""
import json
from hashlib import sha1
import os
import re
import stat
import subprocess
from math import isfinite
from pathlib import Path

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git, snapshot
from manifest_observations import (ENTRY_PAGE, GRAPH_QUERY, checked_relationships, checked_vm_evaluation,
                                   inventory, sealed_asset_count)

_PREVIOUS = {
    'package.json': '53256b7987210240c882b8a1503638eab166aa66',
    'tools/audit/runtime-asset-graph.js': '73ecb796e33a3a4d7ef1f29f2ff66cb58b9145f0',
    'tools/audit/sync-runtime-asset-versions.js': '696c9954218de264e609822e981a3edee83e6f11',
    'tools/audit/owned-asset-audit-receipt.js': '928bb7f2c3cd3fada23e5a38a7f1fcdf3aba491f',
    'tools/smoke/helpers/quiet_child_suite.js': 'c179923df63830eb4c3c0dadb3fc0b120fa68ff2',
    'tools/smoke/eveos_profile_runner.mjs': 'e8f34fe3ac0d38466903f2280c4a8375c7af6917',
    'tools/qualification/eveos_timed_qualification_execution.py': 'a8a84305aa9d54a096befc44098956930773773a',
    'tools/qualification/eveos_timed_qualification.py': 'ae601c3d6c5fb7e138e30d38191f829b0c475103',
    'tools/qualification/eveos_affected_selection.py': 'e8766ad210e29ec284ef216a8052372f3affdfcd',
    'tools/qualification/eveos_affected_passes.py': '281c9d35ee1e5cb626826cc7f629b52a38c82215',
    'tools/qualification/eveos_qualification_manifest.py': '771423c35a7ee1ef6c4f329f63afb447f0e0f3dd',
    'tools/qualification/eveos_qualification_manifest.v3.json': 'bb58a297a87bdcbaf0cf457e764a61adcddbaec8',
    'tools/dex/qualification_observations.json': '858638762faa59826b11ab33466e60e536d6e9fe',
    'tools/dex/role_obligations.py': 'e4b75b8ffd6b312950cff04ed3731a149d4eae45',
    'tools/dex/qualification_log_evidence.py': '9864f1152b6070f9c5809c3d0c9354cc8e206cb8',
    'tools/dex/qualification_evidence.py': 'dcca2376f7c99b29993f7da7342fccccb925e648',
    'tools/dex/manifest_observations.py': 'b939b14d543d0477421794a9bab9775a23fd0d17',
    'tools/dex/named_unittest_evidence.py': '8727ff4a62751832d0d99bd7fafcc9a1bae39ca7',
    'tools/dex/advisory_test_vitality.py': '9aa9bd3e629ae2bbe6757a57b0b68bcfbb894cf8',
    'tools/dex/asset_discovery.py': '053db751c4c1f80d54b1d1f1d876023e9e5af714',
    'tools/dex/snapshot.py': 'bb1876d7deb292a85eb9e4799399e0d18a92220d',
    'tools/dex/cell_review.py': '878a110f4acdc2efefde9bda36783a1874092ed4',
    'tools/dex/unittest_observations.py': 'b5bc1e973887c9fba30032abf6961175669b599c',
}
_CONVERGED = {**_PREVIOUS,
    'tools/qualification/eveos_affected_selection.py': '1cebb1708ceeda966735f72fe83cc3d4e7764116',
    'package.json': 'bba574757342dca89726e52b178f14504d678b0f',
    'tools/qualification/eveos_timed_qualification_execution.py': '84144a64a518c6821513ea4ac7d6a1b1a6f2e2dd',
    'tools/qualification/eveos_timed_qualification.py': '222c99b6ea920126464fb7f2033b67a952cfa18d',
    'tools/qualification/eveos_affected_selection.py': '1cebb1708ceeda966735f72fe83cc3d4e7764116',
    'tools/qualification/eveos_affected_passes.py': '435be4a8cf35945022cda8df33db99a7250b9d37',
    'tools/qualification/eveos_qualification_manifest.py': '211e8a55f69154ee39c4ac5d076bf862f4fca7af',
    'tools/dex/qualification_log_evidence.py': '8bdb093228a8eaa0072bcd6b9ed7fb9be878b973',
    'tools/dex/named_unittest_evidence.py': '8fdc510d12f85658aaf13873df5805c39c9c7ee0',
    'tools/dex/asset_discovery.py': '90f5041b8ed287775d078e8cf3120f6a383be074',
    'tools/qualification/eveos_qualification_owned_reports.py': '3fb8ea1145b66ed60b648fcd5d42c5d5b48fc518',
}

_CELL_ADVISORY = {**_CONVERGED, 'tools/qualification/eveos_affected_selection.py': '2efde3e4ec4e245492135e2916241298a16162c7'}
_EXTERNAL_ISSUANCE = {**_CELL_ADVISORY, 'tools/qualification/eveos_affected_selection.py': 'bdcb435e497cdac24461d664a68fab9f17caee26'}
_BEFORE_PROPORTIONAL = {**_EXTERNAL_ISSUANCE, 'tools/qualification/eveos_affected_selection.py': 'f67de461213c491360d4faef1d92fe0f68f6b1d3'}
# New exact producer tuple. Prior tuples remain recognizable, never current evidence.
_PROPORTIONAL = {**_BEFORE_PROPORTIONAL,
    'package.json': '4f14bd22d50dc30150665259ee10e8dcf16d27ad',
    'tools/qualification/eveos_timed_qualification.py': '0e98771963953c096a7ea9f5ae3b5da003a3456c',
    'tools/qualification/eveos_affected_selection.py': '62e774614668fd0d9ae47001b91d08d25ae5a3ea',
}
# Owner-retired pins (Drift 2026-12-24): qualification producers are verified against Git at the audited
# head, not by pinned blobs, so their edits need no successor generation. Asset tools and DEX readers stay pinned.
DERIVED = frozenset(p for p in _PROPORTIONAL if p == 'package.json' or p.startswith('tools/qualification/')
                    or p == 'tools/smoke/eveos_profile_runner.mjs')
# Successor generation: the event-bus reader gained the same Git-at-head owner rule.
_DERIVED_PRODUCERS = {**_PROPORTIONAL, 'tools/dex/qualification_log_evidence.py': '3ddc23f758dda31461f94d3d248488275379ca99'}
# Successor generation: --directory ignored walk and cached asset reads preserve exact reachability and version hashes.
_FAST_ASSET_GRAPH = {**_DERIVED_PRODUCERS,
                     'tools/audit/runtime-asset-graph.js': 'e03b4e7eca30dc7cf10472fb10f9660362e69ae8',
                     'tools/audit/sync-runtime-asset-versions.js': 'bdd0c36944eeb73a0c5a39decf15c8450835890e'}
_DISCOVERY_GRAPH = {**_FAST_ASSET_GRAPH, 'tools/dex/qualification_log_evidence.py': '1f1453a3b93a9b74097da255ac40a5b8826a61a0'}
def _fixed(graph):
    return {p: oid for p, oid in graph.items() if p not in DERIVED}
_URD_GRID_GRAPH = {**_DISCOVERY_GRAPH, 'tools/dex/qualification_log_evidence.py': '5791b46e34a283e43633e41f64cd1217c6250749'}
_MONITOR_GRAPH = {**_URD_GRID_GRAPH, 'tools/dex/qualification_log_evidence.py': '7ace3bac66a671d0754f45fbb2f57315bccd7033'}
_STATUS_GRAPH = {**_MONITOR_GRAPH, 'tools/dex/qualification_log_evidence.py': '58e62be46bdaa598ac41952fb31d76f751923b6d'}
_RESULTS_GRAPH = {**_STATUS_GRAPH, 'tools/dex/qualification_log_evidence.py': '477ffac23db69e82e5abe26836bd860d341ab01b'}
OWNERS = _fixed(_RESULTS_GRAPH)


def asset_owner_generation(objects):
    prior = {**_PREVIOUS, 'tools/smoke/eveos_profile_runner.mjs':'50e6a27cd523feeb75ad2cad93d5b8405e6ba0a4',
             'tools/dex/qualification_log_evidence.py':'ae7668022735901da52690ae160674efcc101026'}
    visible = {**_PREVIOUS, 'tools/smoke/eveos_profile_runner.mjs':'ecc05b74f90493172af7a22b0fd4e2338a7040bc',
               'tools/dex/qualification_log_evidence.py':'8485e78866fc2dfb0171e9e8d2a480440050477e'}
    return any(all(objects.get(p)==oid for p,oid in pins.items()) for pins in (OWNERS, _fixed(_STATUS_GRAPH), _fixed(_MONITOR_GRAPH), _fixed(_URD_GRID_GRAPH), _fixed(_DISCOVERY_GRAPH), _fixed(_FAST_ASSET_GRAPH), _DERIVED_PRODUCERS, _PROPORTIONAL, _BEFORE_PROPORTIONAL, _EXTERNAL_ISSUANCE, _CELL_ADVISORY, _CONVERGED, _PREVIOUS, visible, prior))

READER = 'tools/dex/current_asset_audit.py'
NAME = 'asset-version-audit'
ARGV = ['node','tools/audit/sync-runtime-asset-versions.js']
FAST = ['node','tools/smoke/eveos_profile_runner.mjs','--profile','fast','--scoped']
UUID = r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}'
STAGES = ('test:guardrails','smoke:regressions','smoke:capability-surfaces:release',
          'smoke:capability-behavior','smoke:local-moe','smoke:agent-nexus','smoke:nexus-browser','smoke:watchfusion')


def _sealed(root, directory, gate, name, run):
    rows = [r for r in gate['nestedReports'] if r.get('name') == name]
    files = sorted(directory.glob(name+'-*.json'))
    require(len(rows)==len(files)==1, 'Missing or ambiguous owned audit receipt')
    row, file = rows[0], files[0]
    require(re.fullmatch(re.escape(name)+'-'+UUID+r'\.json',file.name) and
            str(row['path']).replace(chr(92),'/')==file.relative_to(root).as_posix() and
            file.resolve(strict=True)==file and stat.S_ISREG(file.lstat().st_mode) and
            not getattr(file.lstat(),'st_file_attributes',0)&0x400, 'Wrong owned audit path')
    raw = read_bounded(file)
    require(type(row['bytes']) is int and 0<len(raw)<=2*1024*1024 and len(raw)==row['bytes'] and
            sha(raw)==row['sha256'], 'Wrong owned audit seal')
    doc = json.loads(raw,object_pairs_hook=unique_fields)
    require(set(doc)=={'schema','name','ok','totalSeconds','results','ownedRun'} and
            doc['schema']=='eveos.quiet-child-suite.v1' and doc['ok'] is True and doc['ownedRun']==run and
            all(doc[k]==row[k] for k in ('name','totalSeconds','results')) and
            type(doc['totalSeconds']) in (int,float) and isfinite(doc['totalSeconds']) and doc['totalSeconds']>=0,
            'Wrong owned audit run or summary')
    return doc,row['sha256']


def _proof(root, head, path, report):
    # Called by combined_named_gate only after exact affected selection and named DEX verification.
    path = Path(path).absolute(); parent = path.parent
    require(path.name=='report.json' and parent.parent==root/'data/runtime/smoke-results/timed-qualification' and
            parent.resolve()==parent and re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z',parent.name), 'Wrong audit run path')
    source = report['inputSourceMaterial']; tree = source['tree']
    require(report['schema']=='eveos.timed-qualification.v3' and report['inputSourceStable'] is True and
            (source['head'],source['status'],source['workingChanges'])==(head,[],{}) and
            sha(canonical(source).rstrip(b'\n'))==report['inputSourceFingerprint'], 'Wrong audit source generation')
    gates = [g for g in report['gates'] if g['gate']=='fast']; require(len(gates)==1,'Missing exact FAST gate')
    gate = gates[0]; command = gate['commandEvidence']; run = command['ownedRun']
    require((gate['status'],gate['execution'])==('PASS','executed') and type(gate['exitCode']) is int and gate['exitCode']==0 and
            gate['qualificationNpmScript'] is None and gate['dependencies']==[] and
            command==dict(logicalArgv=FAST,freshSmokes=True,ownedRun=run) and command['freshSmokes'] is True and
            re.fullmatch(re.escape(parent.name)+':'+UUID,run), 'Wrong FAST execution contract')
    log = parent/'fast.log'; directory = parent/'fast.child-reports'
    require(str(gate['log']).replace(chr(92),'/')==log.relative_to(root).as_posix() and log.resolve()==log and
            sha(read_bounded(log))==gate['logSha256'] and directory.resolve()==directory and directory.is_dir(), 'Wrong FAST gate seal')
    timing,timing_pin = _sealed(root,directory,gate,'smoke-profile-fast',run)
    require(tuple(r['id'] for r in timing['results'])==STAGES and all(r['runtime']=='npm' and
            type(r['exitCode']) is int and r['exitCode']==0 and type(r['seconds']) in (int,float) and
            isfinite(r['seconds']) and r['seconds']>=0 for r in timing['results']), 'Wrong FAST wrapper results')
    doc,pin = _sealed(root,directory,gate,NAME,run)
    row, = doc['results']
    require(set(row)=={'id','runtime','exitCode','seconds','logicalArgv','npmScript','source','output','outputSha256'} and
            row['id']==ARGV[1] and row['runtime']=='node' and type(row['exitCode']) is int and row['exitCode']==0 and
            row['logicalArgv']==ARGV and row['npmScript']=='audit:asset-versions' and row['source']==dict(head=head,tree=tree) and
            type(row['seconds']) in (int,float) and row['seconds']==doc['totalSeconds'] and
            isinstance(row['output'],str) and len(row['output'])<=16384, 'Wrong audit child execution contract')
    raw = row['output'].encode(); count = sealed_asset_count(raw,row['outputSha256'])
    current,current_tree,entries = snapshot(root)
    objects = {e.path:e.oid for e in entries if e.mode in ('100644','100755')}
    require((current,current_tree)==(head,tree) and asset_owner_generation(objects), 'Unreviewed asset owner generation')
    # A recognized older tuple is never a witness for today's producer inputs.
    require(all(objects.get(p) == oid for p, oid in OWNERS.items()), 'Asset producer generation changed')
    require(READER in objects and Path(__file__).read_bytes().replace(b'\r\n',b'\n')==
            git(root,'show',head+':'+READER).replace(b'\r\n',b'\n') and
            not git(root,'status','--porcelain','-z','--untracked-files=all') and
            all(row.startswith(b'H ') for row in git(root,'ls-files','-v','-z').split(b'\0') if row),
            'Asset reader or source generation differs from Git')
    require(all(p in objects for p in DERIVED), 'Derived asset owner missing')
    for p in (*OWNERS, *DERIVED, READER):
        require(read_bounded(root/p).replace(b'\r\n',b'\n')==git(root,'show',head+':'+p).replace(b'\r\n',b'\n'), 'Asset owner differs from Git')
    scripts = json.loads(git(root,'show',head+':package.json'),object_pairs_hook=unique_fields)['scripts']
    require(scripts['test:guardrails'].split(' && ').count('npm run --silent test:guardrails:shared')==1 and
            scripts['test:guardrails:shared'].split(' && ').count('npm run --silent audit:asset-versions')==1 and
            scripts['audit:asset-versions']==' '.join(ARGV) and not any(k in scripts for k in
                ('preaudit:asset-versions','postaudit:asset-versions','pretest:guardrails','posttest:guardrails','pretest:guardrails:shared','posttest:guardrails:shared')),
            'Audit command differs')
    phase = checked_vm_evaluation(raw,objects,git(root,'show',head+':'+ENTRY_PAGE).decode('utf-8-sig').splitlines())
    require(phase is not None,'Missing exact VM audit marker')
    return entries,objects,count,phase,dict(auditBinding='OWNED_FRESH_FAST_ASSET_CHILD_V1',logSha256=gate['logSha256'],auditReceiptSha256=pin,timingSha256=timing_pin,
        auditOutputSha256=row['outputSha256'],ownedRun=run,inputs={**OWNERS,**{p:objects[p] for p in DERIVED},READER:objects[READER]},commandAttestation='BOUND_EXECUTED_ARGV')


def enrich_fast_asset(repo, head, path, report, evidence):
    """Optional invalid/absent audit leaves named outcomes alone; source drift never qualifies."""
    root = Path(repo).resolve()
    try:
        entries,objects,count,phase,binding = _proof(root,head,path,report)
    except (KeyError,TypeError,AttributeError,ValueError,OSError,RuntimeError,subprocess.CalledProcessError):
        return evidence
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('GIT_','NODE_'))}
    unavailable = False
    try:
        known = inventory(root,entries,{e.path:dict(mode=e.mode,oid=e.oid) for e in entries})
        data = json.loads(subprocess.check_output(['node','-e',GRAPH_QUERY],input=canonical(sorted(known)),cwd=root,env=env,timeout=60),object_pairs_hook=unique_fields)
    except (OSError,subprocess.SubprocessError,UnicodeError,json.JSONDecodeError):
        unavailable = True
    require(git(root,'rev-parse','HEAD').strip()==head.encode() and not git(root,'status','--porcelain','-z'), 'Source changed during asset attribution')
    if unavailable:
        return dict(evidence,assetManifestVmOnly=dict(scope='SHARED_ASSET_MANIFEST_VM_ONLY',manifestVmEvaluation=phase,
            assetRelationshipsEstablished=False,**binding))
    # A contradictory relationship inventory is not an unavailable inventory.
    return dict(evidence,assetVersionAudit=dict(scope='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY',executions=1,
        manifestVmEvaluation=phase,**binding,**checked_relationships(data,known,objects,count)))


def matches_current_asset_binding(audit):
    """Prospective owned child only; do not broaden historical pinned tuples."""
    raw = Path(__file__).read_bytes().replace(b'\r\n',b'\n')
    reader = sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
    inputs = audit.get('inputs') if isinstance(audit.get('inputs'), dict) else {}
    derived = {p: inputs.get(p) for p in DERIVED}
    return (inputs=={**OWNERS,**derived,READER:reader} and all(isinstance(o,str) and re.fullmatch(r'[0-9a-f]{40}',o) for o in derived.values()) and audit.get('auditBinding')=='OWNED_FRESH_FAST_ASSET_CHILD_V1'
            and all(isinstance(audit.get(k),str) and HEX.fullmatch(audit[k]) for k in
                    ('auditReceiptSha256','timingSha256','auditOutputSha256','logSha256'))
            and isinstance(audit.get('ownedRun'),str) and re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z:'+UUID,audit['ownedRun']))
