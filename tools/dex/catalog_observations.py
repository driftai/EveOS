# Exact, bounded reader contracts of the existing configuration catalogs.
import json
from pathlib import PurePosixPath
from cell_review import unique_fields
from snapshot import git
POLICY = 'tools/dex/catalog_observations.py'
_QUALIFICATION_EXECUTION = ('tools/qualification/eveos_timed_qualification_execution.py',
                            '45975f74aab981e784fdb28f54894508f80c0c08')
_CATALOG_EXECUTION = {
    'tools/fixtures/catalog.json': (
        'f2fb036835bb4ea3a635b5e23272ce0d52ee5040', 'finite-adapter-dispatch',
        "The fixture runner validates a finite adapter set, then dispatches its own implementation and applies lane or policy settings.",
        (('tools/fixtures/run.py','5f3aa64e057cbade0895548006e5dad10d599295'),
         ('tools/fixtures/fixture_catalog_reader.py','6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8'))),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        '24a8e53d5d029cb4a65776f19b34668a447b96e2', 'npm-script-selection',
        "The manifest owner validates gate script names against package scripts and turns them into npm argv; the timed runner owns execution.",
        (('tools/qualification/eveos_qualification_manifest.py','7cfad8d09fac469b646b359cfc13f0c9ce8e9960'),
         ('package.json','4cc799efa0417f397c0f2de78fdb6560e09a9ce5'),_QUALIFICATION_EXECUTION)),
    'tools/dex/qualification_observations.json': (
        '13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0', 'fixture-entry-and-capture-policy',
        "The capture owner requires exact entry agreement and an allowed collector; the browser and timed readers bind sources and capture expectations.",
        (('tools/dex/qualification_capture.py','733c3bc3d5aac3e506cd0023dec7465c1cd8aeed'),
         ('tools/dex/qualification_browser_capture.cjs','126dbae6aec48e9121d68fdae3d9e468f366dfca'),
         _QUALIFICATION_EXECUTION,('tools/dex/cell_review.py','878a110f4acdc2efefde9bda36783a1874092ed4'))),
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
# This rule records the exact consumer revision against which its scope was reviewed.
# A changed consumer returns to semantic review even when its schema identifier is unchanged.
CONSUMER_REVISIONS = {
    'tools/dex/qualification_evidence.py':'4644b63721f8844be38306e7f43d5d4b55d1837c',
    'tools/qualification/eveos_qualification_manifest.py':'7cfad8d09fac469b646b359cfc13f0c9ce8e9960',
}
ROW_FIELDS = {
    'tools/fixtures/catalog.json': ('fixtures',
        'adapter capabilities cost count expected family id lane policy qualification'),
    'tools/dex/qualification_observations.json': ('fixtures',
        'collector compilerAnnotations dependencies dependencyPrefix entry gate marker scope sources statementPoints'),
    'tools/qualification/eveos_qualification_manifest.v3.json': ('gates',
        'category contracts dependsOn id legacyScript resources script sourcePatterns'),
}
_A12_FIXTURE_READERS = (('tools/fixtures/run.py','a7468ce1630461908d281d845e23aa968200c9b3'),
                        ('tools/fixtures/fixture_catalog_reader.py','760d84cbf2d400aa03227f649feff83480333c79'))
def fixture_reader_pins(exact):
    return next((pins for pins in (_CATALOG_EXECUTION['tools/fixtures/catalog.json'][3],_A12_FIXTURE_READERS)
                 if all(exact.get(p)==dict(mode='100644',oid=oid) for p,oid in pins)
                 and (pins!=_A12_FIXTURE_READERS or exact.get(_FIXTURE_PATH)==dict(mode='100644',oid=_CATALOG_EXECUTION[_FIXTURE_PATH][0]))), ())
def catalog_consumer_pins(path, owner, exact):
    if path == 'tools/fixtures/catalog.json':
        pins = fixture_reader_pins(exact)
        return pins if pins and pins[0][0] == owner else ()
    return ((owner, CONSUMER_REVISIONS[owner]),)
def catalog_rule(path, definition, documents, exact):
    owner,schema,keys,role=definition
    lines=documents.get(path)
    consumer=documents.get(owner)
    pins=catalog_consumer_pins(path,owner,exact)
    if (not lines or not consumer or not pins or any(exact.get(p,{}).get('oid')!=oid for p,oid in pins)
            or PurePosixPath(path).name not in '\n'.join(consumer)):
        return None
    try:
        raw=json.loads('\n'.join(lines),object_pairs_hook=unique_fields)
    except (ValueError,TypeError):
        return None
    if not isinstance(raw,dict) or set(raw)!=set(keys)|{'schema'} or raw['schema']!=schema:
        return None
    if not all(raw[field] for field in keys):
        return None
    field,allowed=ROW_FIELDS[path]
    records=raw[field]
    if isinstance(records,dict):
        records=list(records.values())
    if not isinstance(records,list) or not all(isinstance(row,dict) and row and row.keys()<=set(allowed.split())
                                               for row in records):
        return None
    inputs=tuple(p for p,_ in pins)
    if path=='tools/fixtures/catalog.json' and any(exact[p].get('mode')!='100644' for p in inputs):
        return None
    return owner,role,keys,(*inputs,POLICY)
def policy_available(source):
    from cohort_populations import PopulationEvaluatorUnavailable
    if source.exact.get(POLICY,{}).get('mode')!='100644':
        return False
    try:
        source.verify_policy(POLICY)
    except PopulationEvaluatorUnavailable:
        return False
    return True
def catalog_subjects(path, kind, source, observation):
    if kind=='fragmentation':
        return fragmentation_subjects(path,source,observation)
    if kind!='dead-code' or path not in _CATALOG_EXECUTION or not hasattr(source,'exact'):
        return {},()
    revision,role,reason,consumers=_CATALOG_EXECUTION[path]
    if path==_FIXTURE_PATH and not (consumers:=fixture_reader_pins(source.exact)):
        return {},()
    if not all(source.exact.get(anchor)==dict(mode='100644',oid=oid)
               for anchor,oid in ((path,revision),*consumers)):
        return {},()
    if not policy_available(source):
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
# Each row pins its direct reader and the exact field instances, not all
# consumers or contract behavior. A null control affects manifest identity.
_FIELD_RULES = {
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        'gates', 'sourcePatterns', 'tools/qualification/eveos_qualification_manifest.py',
        '7cfad8d09fac469b646b359cfc13f0c9ce8e9960', 'require-presence-and-retain',
        'Validation requires the key. The gate-spec constructor does not use or forward its value; the manifest identity retains it separately.',
        (('package.json','4cc799efa0417f397c0f2de78fdb6560e09a9ce5'),)),
    'tools/fixtures/catalog.json': (
        'fixtures', 'expected', 'tools/fixtures/run.py', '5f3aa64e057cbade0895548006e5dad10d599295',
        'enforce-outcome',
        'Browser, selection, profile and crash branches enforce expected against the named observed denominator.',
        (('tools/fixtures/fixture_catalog_reader.py','6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8'),)),
    'tools/dex/qualification_observations.json': (
        'fixtures', 'dependencies', 'tools/dex/qualification_evidence.py',
        '4644b63721f8844be38306e7f43d5d4b55d1837c', 'bind-evidence-inputs',
        'The adapter includes declared dependencies in the registered proof input closure; these entries are not runtime hit witnesses.',
        ()),
}
def dependency_field_continuity(repo, path, clause, pins, before, after, history, cell):
    """Reconstruct a supported written field slice; retain changed full objects."""
    from cell_review import canonical, sha
    from ledger_branch_replay import verified_event_paths
    from subprocess import CalledProcessError
    name='registered_dependencies'
    unit='catalog-field-bind-evidence-inputs'
    adapter='tools/dex/qualification_evidence.py'
    registration='tools/dex/qualification_observations.json'
    bound=history['bindings'] if history else {}
    events=(event for p in (path,adapter) for event in history['events'].get(bound.get(p),())) if history else ()
    if (path!=registration or not history or bound.get(path)!=cell or history['targetBindings'].get(path)!=cell
            or adapter not in bound or bound[adapter]!=history['targetBindings'].get(adapter)
            or {path,adapter}.intersection(verified_event_paths(events))
            or clause.get('subjects',{}).get(unit,{}).get('path')!=adapter
            or clause.get('observations',{}).get(unit,{}).get('result')!='PASS'
            or pins.get(path)!=before.get(path) or before.get(path)!=after.get(path)
            or before.get(path)!=dict(mode='100644',oid=_CATALOG_EXECUTION[path][0])
            or pins.get(adapter)!=before.get(adapter) or before.get(adapter)==after.get(adapter)
            or before.get(adapter)!=dict(mode='100644',oid=CONSUMER_REVISIONS[adapter])):
        return None
    def extract(exact):
        oid=exact[adapter]['oid']
        if exact[adapter]['mode']!='100644' or int(git(repo,'cat-file','-s',oid))>262144:
            raise ValueError('Unsupported adapter object')
        from flow_evidence import pinned_literal_function
        source=git(repo,'cat-file','blob',oid).decode('utf-8')
        return pinned_literal_function(source,name,('CATALOG','ADAPTER','RUNNER'),
            '696af98fe5e2cfb5fed6fb96f77d60184ab221291422053a57eb757888e885f9')
    from named_case_evidence import written_registered_input_objects
    try:
        old,new=extract(before),extract(after)
        if not old or old!=new:
            return None
        body=json.loads(git(repo,'cat-file','blob',before[path]['oid']),object_pairs_hook=unique_fields)
        if body['schema']!='eveos.dex.qualification-observations.v1':
            return None
        a,b=({key:written_registered_input_objects(old[1],spec,exact) for key,spec in sorted(body['fixtures'].items())} for exact in (before,after))
        if not a or any(a[k] is None or b[k] is None or a[k].keys()!=b[k].keys() for k in a):
            return None
    except (KeyError,TypeError,ValueError,OSError,CalledProcessError,SyntaxError,RecursionError):
        return None
    changed=sorted({p for key in a for p,obj in a[key].items() if b[key].get(p)!=obj})
    return dict(state='UNCHANGED_WRITTEN_DEPENDENCY_SLICE',unit=unit,functionAstSha256=old[0],literalBindings=old[1],
                priorOwner=before[adapter],currentOwner=after[adapter],fixtureCount=len(a),
                pathClosuresSha256=sha(canonical({key:list(values) for key,values in a.items()})),
                changedInputObjects=changed,recommendation='REVIEW_EXACT_CURRENT_OWNER',
                runtimeExecutionEstablished=False,wholeAssessmentCarried=False)
def field_subjects(path, source, observation):
    if path not in _FIELD_RULES or not hasattr(source,'exact'):
        return {},()
    table,field,owner,oid,category,meaning,extra=_FIELD_RULES[path]
    if (path,source.exact.get(owner,{}).get('oid')) in (
            ('tools/qualification/eveos_qualification_manifest.v3.json','771423c35a7ee1ef6c4f329f63afb447f0e0f3dd'),
            ('tools/dex/qualification_observations.json','4fcbe0fdaa2c7e64e3c0edd647a73aece7e77098')):
        oid=source.exact[owner]['oid']
    if (path==_PLAN and oid=='771423c35a7ee1ef6c4f329f63afb447f0e0f3dd'
            and source.exact.get('package.json',{}).get('oid') in ('0457936906d2d26ae6a8b9ef984a6d7ee66a2c23','53256b7987210240c882b8a1503638eab166aa66')):
        extra=(('package.json',source.exact['package.json']['oid']),)  # sourcePatterns only; exact mode checked below
    revision=_CATALOG_EXECUTION[path][0]
    bindings={path:revision,owner:oid,**dict(extra)}
    if path==_FIXTURE_PATH:
        if not (readers:=fixture_reader_pins(source.exact)): return {},()
        bindings.update(readers)
    if path==_EVIDENCE:
        generations=(_A4_ROLE_OVERRIDES,*({p:reader[p] for p in _A4_ROLE_OVERRIDES}
            for reader in (_A13_ROLE_READERS,_VISIBLE_ROLE_READERS)))
        selected=next((g for g in generations if all(source.exact.get(p,{}).get('oid')==v for p,v in g.items())),None)
        if selected: bindings.update(selected)
        elif any(source.exact.get(p,{}).get('oid')==v for g in generations for p,v in g.items()): return {},()
    if not all(source.exact.get(item)==dict(mode='100644',oid=expected) for item,expected in bindings.items()):
        return {},()
    if not policy_available(source):
        return {},()
    body=json.loads(git(source.arguments[0],'cat-file','blob',revision),object_pairs_hook=unique_fields)[table]
    rows=body.values() if isinstance(body,dict) else body
    present=sum(field in row for row in rows)
    if not present:
        return {},()
    return {
        f'catalog-field-{category}':(owner,
            f'Check the {field} obligation across its exact {present} configured entries at this reader.',
            observation('PASS',f'{present}/{len(body)} records declare the field. {meaning}')),
        'catalog-unmeasured-contract':(path,
            'Identify remaining readers, invalid values, compatibility and unmeasured outcomes.',
            observation('UNKNOWN','This field-specific reader result does not cover other fields, readers, or complete contract agreement.')),
    },(POLICY,*sorted(bindings))
_FIXTURE_PATH = 'tools/fixtures/catalog.json'
_FIXTURE_IDENTITY = {
    'browser': ('tools/fixtures/storage/drive.py', {
        'tools/fixtures/storage/drive.py':'31f6fbd8ef35d18db0006e5d9ea99feb9cc6d639',
        'tools/fixtures/storage/browser-contracts.json':'287a1b485ea6e678e99316bb8443f8b8c530a5e2'},
        'The maintained driver compares primary ordered case names with the registered lane contract and requires each result to pass. Additional phase and assertion effectiveness are separate.'),
    'profile': ('tools/fixtures/storage/profile_evidence.py', {
        'tools/fixtures/storage/profile_evidence.py':'b6549d56a297b1c5b4d6674f7db19750f9d0bca7',
        'tools/fixtures/storage/facade_profile.py':'39756b311ef8eafc37f31797ed252820af0627de'},
        'The profile validator compares exact operation sequence against the maintained BASE and SCOPED populations, not merely an operation count.'),
    'selection': ('tools/fixtures/run.py', {
        'tools/fixtures/storage/selection_probe.py':'d3a8fd0f564eab2ad375e42278e1958dd0da50c2'},
        'The pinned child declares 17 historical, 27 conditional, 22 review and 26 commit unique checks, asserts each check, and writes its owned result. The outer reader verifies counts and pass flags, not row names.'),
    'crash': ('tools/fixtures/run.py', {
        'tools/fixtures/storage/snapshot_crash.py':'69918337c918b361a28cb850c7b40c7f4b478b82'},
        'The pinned child enumerates 14 unique operation-phase pairs and matches each recovery to its crash witness in a distinct case. The outer reader verifies count and witness flags, not pair identity.'),
}
def fixture_identity_subjects(path, source, observation):
    if path!=_FIXTURE_PATH or not hasattr(source,'exact'):
        return {},()
    revision=_CATALOG_EXECUTION[path][0]
    if not (readers:=fixture_reader_pins(source.exact)): return {},()
    runner=readers[0][0]
    common={path:revision,**dict(readers)}
    if not all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in common.items()):
        return {},()
    if not policy_available(source):
        return {},()
    catalog=json.loads(git(source.arguments[0],'cat-file','blob',revision),object_pairs_hook=unique_fields)
    body,profiles=catalog['fixtures'],catalog.get('profiles',{})
    subjects,inputs={},set(common)|{POLICY}
    for adapter,(owner,pins,reason) in _FIXTURE_IDENTITY.items():
        count=sum(row['adapter']==adapter and 'expected' in row for row in body)
        scoped=all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in pins.items())
        if count and scoped:
            inputs.update(pins)
            subjects['fixture-population-'+adapter]=(owner,
                f'Reconcile expected count and case identity for {count} registered {adapter} fixtures.',
                observation('PASS',reason))
    if constraints:=fixture_written_subjects(source,observation,profiles):
        subjects.update(constraints)
        inputs.update((_FIXTURE_ASSERTION_TEST,*_FIXTURE_ASSERTION_POLICIES))
    if subjects:
        subjects['fixture-sensitivity-unmeasured']=(runner,
            'Bind actual execution and independent sensitivity to each relevant fixture.',
            observation('UNKNOWN','Written result constraints are not current fixture execution or full test adequacy.'))
    return subjects,tuple(sorted(inputs)) if subjects else ()
def fixture_retention_subjects(path, source, observation):
    """Distinguish the retained characterization lane from strict current coverage."""
    if path!=_FIXTURE_PATH or not hasattr(source,'exact'):
        return {},()
    revision=_CATALOG_EXECUTION[path][0]
    if not (readers:=fixture_reader_pins(source.exact)): return {},()
    runner=readers[0][0]
    guide='tools/fixtures/README.md'
    pins={path:revision,**dict(readers),guide:('2b73048e58da935551bb72e8ea87998c90ceadc8' if readers==_A12_FIXTURE_READERS else '74f09e83f389fa14c352c21dc97bd7b9286be810')}
    if (not all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in pins.items())
            or not policy_available(source)):
        return {},()
    body=json.loads(git(source.arguments[0],'cat-file','blob',revision),object_pairs_hook=unique_fields)
    rows={row['id']:row for row in body['fixtures']}
    historical='storage.selection.characterize'
    current='storage.selection.conditional'
    strict={name for name,row in rows.items() if row['qualification']=='strict'}
    if (len(rows)!=len(body['fixtures']) or strict!=set(body['profiles']['all'])
            or rows.keys()-strict!={historical} or current not in strict
            or rows[historical]['policy']!='observed-gap' or rows[current]['policy']!='conditional'):
        return {},()
    return {
        'legacy-fixture-retention-boundary':(runner,
            'Check why the retained historical fixture is not part of current strict coverage.',
            observation('PASS',f'The historical oracle remains explicitly selectable but is outside the {len(strict)} strict fixtures. '
                        'The conditional successor belongs to the strict profile. Characterization does not grant safety credit.')),
        'legacy-fixture-current-use':(guide,
            'Separate documented preservation from present execution and eventual removal authority.',
            observation('UNKNOWN','The retained pre-repair oracle was not executed, and its future removability is not established.')),
    },(POLICY,*sorted(pins))
_FIXTURE_ASSERTION_TEST = 'tools/fixtures/test_catalog.py'
_FIXTURE_ASSERTION_REVISION = '5fdff91b8ced52c1f3d6479274078983e1869705'
_FIXTURE_ASSERTION_POLICIES = ('tools/dex/unittest_observations.py','tools/dex/relationships.py')
def fixture_written_subjects(source, observation, profiles):
    from cohort_populations import PopulationEvaluatorUnavailable
    from unittest_observations import fixture_written_anchors
    readers=fixture_reader_pins(source.exact)
    if not readers and any(p in source.exact for p,_ in _A12_FIXTURE_READERS): return {}
    revision='967d436ebd77457d56ee591c3ef68c38d20dedb7' if readers==_A12_FIXTURE_READERS else _FIXTURE_ASSERTION_REVISION
    if readers==_A12_FIXTURE_READERS and not any(all(source.exact.get(p)==dict(mode='100644',oid=o) for p,o in zip(_FIXTURE_ASSERTION_POLICIES,pins)) for pins in (
            ('b5bc1e973887c9fba30032abf6961175669b599c','6a11eafb6cee925e8c5e4d9be93b4b303cfaeff3'),
            ('b5bc1e973887c9fba30032abf6961175669b599c','9b83c1b12be90bae08fcc0b306afe75e4e9d73d2'),
            ('b5bc1e973887c9fba30032abf6961175669b599c','982ad2cc3bee77b9936de90f7cec8c4a9c222bcf'))): return {}
    if (source.exact.get(_FIXTURE_ASSERTION_TEST)!=dict(mode='100644',oid=revision)
            or any(source.exact.get(policy,{}).get('mode')!='100644' for policy in _FIXTURE_ASSERTION_POLICIES)): return {}
    try:
        for policy in _FIXTURE_ASSERTION_POLICIES:
            source.verify_policy(policy)
    except PopulationEvaluatorUnavailable: return {}
    raw=git(source.arguments[0],'cat-file','blob',revision)
    subjects={}
    for kind,cls,test,line,evidence in fixture_written_anchors(raw,profiles):
        if kind=='cardinality':
            reason=f'The direct written assertion constrains the returned count to {evidence}, not membership.'
        elif kind=='ordered-profile':
            profile,members=evidence
            reason=f'The direct written assertion equates the ordered row IDs to all {len(members)} entries of profile {profile!r}.'
        else:
            profile,member=evidence
            reason=(f'The written assertion equates the projected row IDs in order to profile {profile!r} '
                    f'when the already-present fixture {member!r} is explicitly selected again.')
        subjects[f'fixture-written-{kind}-{cls}.{test}']=(_FIXTURE_ASSERTION_TEST,
            f'Check the {kind} assertion in {cls}.{test} at line {line}.',
            observation('PASS',reason+' Execution and sensitivity remain unverified.'))
    return subjects
# Bind the current written roles, including delegated log attribution; these
# pins do not establish runtime settlement or renew an earlier decision.
_DISPATCH = 'tools/fixtures/catalog.json'
_PLAN = 'tools/qualification/eveos_qualification_manifest.v3.json'
_EVIDENCE = 'tools/dex/qualification_observations.json'
_ROLE_READERS = {
    'tools/fixtures/run.py':'5f3aa64e057cbade0895548006e5dad10d599295',
    'tools/fixtures/fixture_catalog_reader.py':'6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8',
    'tools/qualification/eveos_qualification_manifest.py':'771423c35a7ee1ef6c4f329f63afb447f0e0f3dd',
    'tools/qualification/eveos_timed_qualification_execution.py':'edb4ac005a428f8506ffbc6835d5590139fdd0c8',
    'tools/dex/qualification_evidence.py':'4fcbe0fdaa2c7e64e3c0edd647a73aece7e77098',
    'tools/dex/qualification_log_evidence.py':'2efc2e9ab7f6c14b956ecb282f51a69d924b0ec3',
}
# Adopted A4: finite coherent successor, not independently interchangeable pins.
_A4_ROLE_OVERRIDES = {
    'tools/qualification/eveos_timed_qualification_execution.py':'ba2366f6853a63149965b94d3c7fd4fc9e8a7c63',
    'tools/dex/qualification_evidence.py':'dcca2376f7c99b29993f7da7342fccccb925e648',
    'tools/dex/qualification_log_evidence.py':'6791ce3e6c4e92ca2b198c1f6b5b394910c6602a',
}
_A4_ROLE_READERS = {**_ROLE_READERS,**_A4_ROLE_OVERRIDES}
_A12_ROLE_READERS = {**_A4_ROLE_READERS,**dict(_A12_FIXTURE_READERS),_DISPATCH:_CATALOG_EXECUTION[_DISPATCH][0],_PLAN:'24a8e53d5d029cb4a65776f19b34668a447b96e2',_EVIDENCE:'13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0','package.json':'53256b7987210240c882b8a1503638eab166aa66'}
_A13_ROLE_READERS = {**_A12_ROLE_READERS,'tools/qualification/eveos_timed_qualification_execution.py':'a8a84305aa9d54a096befc44098956930773773a', 'tools/dex/qualification_log_evidence.py':'ae7668022735901da52690ae160674efcc101026'}
_VISIBLE_ROLE_READERS = {**_A13_ROLE_READERS,'tools/dex/qualification_log_evidence.py':'8485e78866fc2dfb0171e9e8d2a480440050477e'}
def cross_catalog_counts(dispatch, plan, evidence, package):
    """Measure written joins only. No claim of schema validity or runtime parity."""
    def names(rows):
        if not isinstance(rows,list) or not rows:
            raise ValueError('No declared rows')
        values=[row['id'] for row in rows]
        if len(set(values))!=len(rows) or not all(isinstance(v,str) and v for v in values):
            raise ValueError('Ambiguous row identity')
        return set(values)
    if (type(dispatch['schema']) is not int or dispatch['schema']!=1
            or plan['schema']!='eveos.qualification-manifest.v3'
            or evidence['schema']!='eveos.dex.qualification-observations.v1'):
        return None
    fixtures=names(dispatch['fixtures'])
    gates=names(plan['gates'])
    policies=evidence['fixtures']
    scripts=package['scripts']
    if (not isinstance(policies,dict) or not policies or not all(policies)
            or not isinstance(scripts,dict) or fixtures.intersection(policies)):
        return None
    if any(not isinstance(row['adapter'],str) or not row['adapter'] for row in dispatch['fixtures']):
        return None
    aliases={row[field] for row in plan['gates'] for field in ('legacyScript','script')}
    if not all(isinstance(k,str) and k and isinstance(scripts.get(k),str) and scripts[k].strip() for k in aliases):
        return None
    referenced={row['gate'] for row in policies.values()}
    if not referenced<=gates or not all(isinstance(row['marker'],str) and row['marker'] for row in policies.values()):
        return None
    return len(fixtures),len(gates),len(aliases),len(policies),len(referenced)
def fragmentation_subjects(path, source, observation):
    catalogs=(_DISPATCH,_PLAN,_EVIDENCE,'package.json')
    if path not in catalogs[:3] or not hasattr(source,'exact') or not policy_available(source):
        return {},()
    exact=source.exact
    if not any(all(exact.get(p)==dict(mode='100644',oid=oid) for p,oid in pins.items())
               for pins in (_ROLE_READERS,_A4_ROLE_READERS,_A12_ROLE_READERS,_A13_ROLE_READERS,_VISIBLE_ROLE_READERS)):
        return {},()
    if not all(exact.get(p,{}).get('mode')=='100644' for p in catalogs):
        return {},()
    def load(p):
        raw=git(source.arguments[0],'cat-file','blob',exact[p]['oid'])
        if len(raw)>512*1024:
            raise ValueError('Unsupported catalog size')
        return json.loads(raw,object_pairs_hook=unique_fields)
    try:
        counts=cross_catalog_counts(*(load(p) for p in catalogs))
    except (ValueError,KeyError,TypeError,RecursionError):
        return {},()
    if not counts:
        return {},()
    fixtures,gates,aliases,policies,used=counts
    return {
        'execution-dispatch-owner':(_DISPATCH,'Identify fixture adapter selection separately from evidence naming.',
            observation('PASS',f'{fixtures} distinct fixture IDs name adapters for the fixture runner and are disjoint from observation IDs.')),
        'gate-planning-owner':(_PLAN,'Identify the gate scheduling and npm registration boundary.',
            observation('PASS',f'{gates} gate IDs reference {aliases} distinct registered current or legacy npm names.')),
        'qualification-evidence-owner':(_EVIDENCE,'Identify declared evidence attribution to registered gates.',
            observation('PASS',f'{policies} observation IDs specify markers against {used} declared gate IDs.')),
        'complete-cross-owner-settlement':(path,'Verify each selected workload, outcome and capture across all three owners.',
            observation('UNKNOWN','Distinct names and registered references cannot establish effective dispatch, capture or settlement.')),
    },(POLICY,*catalogs,*_ROLE_READERS)
