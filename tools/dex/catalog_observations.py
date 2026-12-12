# Exact, bounded reader contracts of the existing configuration catalogs.
import json

from cell_review import unique_fields
from snapshot import git

POLICY = 'tools/dex/catalog_observations.py'


_QUALIFICATION_EXECUTION = ('tools/qualification/eveos_timed_qualification_execution.py',
                            'ee5de262478b18b46dbb7fc72ba110932b0809e7')
_CATALOG_EXECUTION = {
    'tools/fixtures/catalog.json': (
        'f2fb036835bb4ea3a635b5e23272ce0d52ee5040', 'finite-adapter-dispatch',
        "The fixture runner validates a finite adapter set, then dispatches its own implementation and applies lane or policy settings.",
        (('tools/fixtures/run.py','bee25ac074670f6bff93414828fca71a87616d51'),)),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        '24a8e53d5d029cb4a65776f19b34668a447b96e2', 'npm-script-selection',
        "The manifest owner validates gate script names against package scripts and turns them into npm argv; the timed runner owns execution.",
        (('tools/qualification/eveos_qualification_manifest.py','9e2651922ec97b4bcd6254cbb7bd71da9aac935a'),
         ('package.json','4cc799efa0417f397c0f2de78fdb6560e09a9ce5'),_QUALIFICATION_EXECUTION)),
    'tools/dex/qualification_observations.json': (
        '13fd43fe3ac3c4f6c0287a6d268b8b02d6383ed0', 'fixture-entry-and-capture-policy',
        "The capture owner requires exact entry agreement and an allowed collector; the browser and timed readers bind sources and capture expectations.",
        (('tools/dex/qualification_capture.py','ce88a74673b3741dddd74f3d1a8e53d49a20d7ab'),
         ('tools/dex/qualification_browser_capture.cjs','126dbae6aec48e9121d68fdae3d9e468f366dfca'),
         _QUALIFICATION_EXECUTION)),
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
        '9e2651922ec97b4bcd6254cbb7bd71da9aac935a', 'require-presence-and-retain',
        'Validation requires the key. The gate-spec constructor does not use or forward its value; the manifest identity retains it separately.',
        (('package.json','4cc799efa0417f397c0f2de78fdb6560e09a9ce5'),)),
    'tools/fixtures/catalog.json': (
        'fixtures', 'expected', 'tools/fixtures/run.py', 'bee25ac074670f6bff93414828fca71a87616d51',
        'enforce-outcome',
        'Browser, selection, profile and crash branches enforce expected against the named observed denominator.',
        ()),
    'tools/dex/qualification_observations.json': (
        'fixtures', 'dependencies', 'tools/dex/qualification_evidence.py',
        'aefa701fea9f573a3af4442b21784fa1bbe370f2', 'bind-evidence-inputs',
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
    revision,_,_,((runner,runner_oid),)=_CATALOG_EXECUTION[path]
    common={path:revision,runner:runner_oid}
    if not all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in common.items()):
        return {},()
    if not policy_available(source):
        return {},()
    body=json.loads(git(source.arguments[0],'cat-file','blob',revision),object_pairs_hook=unique_fields)['fixtures']
    subjects,inputs={},set(common)|{POLICY}
    for adapter,(owner,pins,reason) in _FIXTURE_IDENTITY.items():
        count=sum(row['adapter']==adapter and 'expected' in row for row in body)
        scoped=all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in pins.items())
        if count and scoped:
            inputs.update(pins)
            subjects['fixture-population-'+adapter]=(owner,
                f'Reconcile expected count and case identity for {count} registered {adapter} fixtures.',
                observation('PASS',reason))
    if subjects:
        subjects['fixture-sensitivity-unmeasured']=(runner,
            'Bind actual execution and independent sensitivity to each relevant fixture.',
            observation('UNKNOWN','Written result constraints are not current fixture execution or full test adequacy.'))
    return subjects,tuple(sorted(inputs)) if subjects else ()


def fixture_retention_subjects(path, source, observation):
    """Distinguish the retained characterization lane from strict current coverage."""
    if path!=_FIXTURE_PATH or not hasattr(source,'exact'):
        return {},()
    revision,_,_,((runner,runner_id),)=_CATALOG_EXECUTION[path]
    guide='tools/fixtures/README.md'
    pins={path:revision,runner:runner_id,guide:'74f09e83f389fa14c352c21dc97bd7b9286be810'}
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
