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
    'tools/dex/qualification_evidence.py':'e5e38c304031529ffcb1dec51b1798cd74bd5494',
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
def catalog_consumer_pins(path, owner):
    if path == 'tools/fixtures/catalog.json':
        pins = _CATALOG_EXECUTION[path][3]
        return pins if pins[0][0] == owner else ()
    return ((owner, CONSUMER_REVISIONS[owner]),)


def catalog_rule(path, definition, documents, exact):
    owner,schema,keys,role=definition
    lines=documents.get(path)
    consumer=documents.get(owner)
    pins=catalog_consumer_pins(path,owner)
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
        'e5e38c304031529ffcb1dec51b1798cd74bd5494', 'bind-evidence-inputs',
        'The adapter includes declared dependencies in the registered proof input closure; these entries are not runtime hit witnesses.',
        ()),
}


def field_subjects(path, source, observation):
    if path not in _FIELD_RULES or not hasattr(source,'exact'):
        return {},()
    table,field,owner,oid,category,meaning,extra=_FIELD_RULES[path]
    revision=_CATALOG_EXECUTION[path][0]
    bindings={path:revision,owner:oid,**dict(extra)}
    if not all(source.exact.get(item)==dict(mode='100644',oid=expected) for item,expected in bindings.items()):
        return {},()
    if not policy_available(source):
        return {},()
    repo=source.arguments[0]
    body=json.loads(git(repo,'cat-file','blob',revision),object_pairs_hook=unique_fields)[table]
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
    revision,_,_,readers=_CATALOG_EXECUTION[path]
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


def fixture_case_execution_subjects(path, source, view, written, observation):
    """Join bounded written claims to same-snapshot case outcomes, not protection."""
    from cell_review import HEX, sha
    from unittest_observations import named_fixture_engineering_gates
    entry=_FIXTURE_ASSERTION_TEST
    if path!=_FIXTURE_PATH or not hasattr(source,'ledger'):
        return {},()
    named={unit.rsplit('-',1)[-1]:value[1] for unit,value in written.items()
           if unit.startswith('fixture-written-')}
    if not named:
        return {},()
    policy=('tools/dex/unittest_observations.py','tools/dex/qualification_evidence.py')
    direct={entry,'package.json','tools/fixtures/run.py','tools/fixtures/fixture_catalog_reader.py',
            _FIXTURE_PATH,'tools/qualification/eveos_timed_qualification_execution.py'}
    if any(source.exact.get(p,{}).get('mode') not in ('100644','100755') for p in direct|set(policy)):
        return {},()
    objects={p:source.exact[p]['oid'] for p in direct}
    evidence=named_fixture_engineering_gates(view)
    matches=[]
    for gate in evidence:
        if not isinstance(gate,dict):
            continue
        row,cmd=gate.get('fixtureCatalogCases'),gate.get('commandEvidence')
        if not isinstance(row,dict) or not isinstance(cmd,dict):
            continue
        if ((gate.get('commit'),gate.get('tree'))!=(source.ledger['commit'],source.ledger['tree'])
                or gate.get('scope')!='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY'
                or gate.get('recordedOutcome')!='EXECUTED_PASS' or gate.get('releaseQualification') is not False
                or cmd.get('selectionAttestation')!='VERIFIED_AFFECTED_SELECTION'
                or row.get('scope')!='RECORDED_CATALOG_TEST_CASES_ONLY' or row.get('entry')!=entry
                or row.get('suite')!='CatalogTests' or row.get('directInputs')!=objects
                or row.get('directInputModes')!={p:source.exact[p]['mode'] for p in direct}
                or any(row.get(key) is not False for key in
                       ('assertionSensitivity','fixtureOutcomeCoverage','wholeClauseCarried'))):
            continue
        names=row.get('caseNames')
        if not isinstance(names,list) or not 0<len(names)<=128 or any(not isinstance(name,str) for name in names):
            continue
        cases=tuple(f"CatalogTests.{name}" for name in names)
        report,log=gate.get('reportSha256'),row.get('logSha256')
        if (len(set(cases))!=len(cases) or not set(cases)&named.keys()
                or not all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in (report,log))):
            continue
        matches.append((report,log,set(cases),row.get('evaluatorSourceSha256')))
    if not matches:
        return {},()
    evaluator={p:sha(git(source.arguments[0],'cat-file','blob',source.exact[p]['oid']).replace(b'\r\n',b'\n'))
               for p in policy}
    subjects={}
    for report,log,cases,bound in sorted(matches,key=lambda item:item[0]):
        if bound!=evaluator:
            continue
        for case in sorted(cases & named.keys()):
            subjects.setdefault('fixture-reported-pass-'+case,(entry,
                f'Check whether the same-source guardrails receipt reports {case} passed.',
                observation('PASS',f'Reported passing name in qualification {report}, sealed log {log}. '
                            'Named execution is not assertion sensitivity or an observed fixture outcome.')))
    return subjects,tuple(sorted(direct|set(policy)|{POLICY})) if subjects else ()


def fixture_retention_subjects(path, source, observation):
    """Distinguish the retained characterization lane from strict current coverage."""
    if path!=_FIXTURE_PATH or not hasattr(source,'exact'):
        return {},()
    revision,_,_,readers=_CATALOG_EXECUTION[path]
    runner=readers[0][0]
    guide='tools/fixtures/README.md'
    pins={path:revision,**dict(readers),guide:'74f09e83f389fa14c352c21dc97bd7b9286be810'}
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
    path=_FIXTURE_ASSERTION_TEST
    if (source.exact.get(path)!=dict(mode='100644',oid=_FIXTURE_ASSERTION_REVISION)
            or any(source.exact.get(policy,{}).get('mode')!='100644' for policy in _FIXTURE_ASSERTION_POLICIES)):
        return {}
    try:
        for policy in _FIXTURE_ASSERTION_POLICIES:
            source.verify_policy(policy)
    except PopulationEvaluatorUnavailable:
        return {}
    raw=git(source.arguments[0],'cat-file','blob',_FIXTURE_ASSERTION_REVISION)
    subjects={}
    for kind,cls,test,line,evidence in fixture_written_anchors(raw,profiles):
        if kind=='cardinality':
            reason=f'The direct written assertion constrains the returned count to {evidence}, not membership.'
        else:
            profile,member=evidence
            reason=(f'The written assertion equates the projected row IDs in order to profile {profile!r} '
                    f'when the already-present fixture {member!r} is explicitly selected again.')
        subjects[f'fixture-written-{kind}-{cls}.{test}']=(path,
            f'Check the {kind} assertion in {cls}.{test} at line {line}.',
            observation('PASS',reason+' Execution and sensitivity remain unverified.'))
    return subjects


# These readers own the respective written boundaries. Do not use older
# reader pins from unrelated field assessments to authorize a new role.
_DISPATCH = 'tools/fixtures/catalog.json'
_PLAN = 'tools/qualification/eveos_qualification_manifest.v3.json'
_EVIDENCE = 'tools/dex/qualification_observations.json'
_ROLE_READERS = {
    'tools/fixtures/run.py':'5f3aa64e057cbade0895548006e5dad10d599295',
    'tools/fixtures/fixture_catalog_reader.py':'6cb3831a2d7e9872a1d38aaf6cc7c7285ace3ed8',
    'tools/qualification/eveos_qualification_manifest.py':'7cfad8d09fac469b646b359cfc13f0c9ce8e9960',
    'tools/qualification/eveos_timed_qualification_execution.py':'45975f74aab981e784fdb28f54894508f80c0c08',
    'tools/dex/qualification_evidence.py':'e5e38c304031529ffcb1dec51b1798cd74bd5494',
}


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
    if not all(exact.get(p)==dict(mode='100644',oid=oid) for p,oid in _ROLE_READERS.items()):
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
