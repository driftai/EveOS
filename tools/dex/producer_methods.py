"""Apply native observations and reviewed artifact rules to producer scopes."""
from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import PurePosixPath
import re

from advisory_health import MEASURES
from cell_review import CLAUSES, require, unique_fields
from cohort_populations import SEMANTIC, UNESTABLISHED
from scorecard import SIZE_POLICY
from snapshot import blob_prefixes

POLICY = 'tools/dex/producer_methods.py'
ENTRY_PAGE='EveOS.html'
CHUNK_LOADER='js/config/manifest/scripts.js'
CHUNK_PREFIX='js/config/manifest/scripts.parts/'
CHUNK_LOADER_REVISION='dc8fc1bbae51dbab486a7684904ee972e70249f6'
CHUNK_START=('window.EveModuleManifestParts = window.EveModuleManifestParts || {};\n'
             'window.EveModuleManifestScriptChunks = window.EveModuleManifestScriptChunks || [];\n'
             'window.EveModuleManifestScriptChunks.push(')
ASSET_REF=re.compile(r'([A-Za-z0-9_./ -]+\.(?:js|mjs))(?:\?v=[0-9a-f]{12})?\Z')
# This rule records the exact consumer revision against which its scope was reviewed.
# A changed consumer returns to semantic review even when its schema identifier is unchanged.
CONSUMER_REVISIONS = {
    'tools/fixtures/run.py':'a63bcfdf476b9d26b9cf85eaed033bbf56906b15',
    'tools/dex/qualification_evidence.py':'3563f327ea6b328e7fadf6b29dc4b4ee191bba90',
    'tools/qualification/eveos_qualification_manifest.py':'4c3277ee5edd9bb106cf342631c58dcc891615e8',
}
ROW_FIELDS = {
    'tools/fixtures/catalog.json': ('fixtures',
        'adapter capabilities cost count expected family id lane policy qualification'),
    'tools/dex/qualification_observations.json': ('fixtures',
        'collector compilerAnnotations dependencies dependencyPrefix entry gate marker scope sources statementPoints'),
    'tools/qualification/eveos_qualification_manifest.v3.json': ('gates',
        'category contracts dependsOn id legacyScript resources script sourcePatterns'),
}
CATALOGS = {
    'tools/fixtures/catalog.json': (
        'tools/fixtures/run.py',1,('families','fixtures','profiles'),'native fixture registration and execution profiles'),
    'tools/dex/qualification_observations.json': (
        'tools/dex/qualification_evidence.py','eveos.dex.qualification-observations.v1',('fixtures',),
        'registered source bindings for the DEX qualification evidence adapter'),
    'tools/qualification/eveos_qualification_manifest.v3.json': (
        'tools/qualification/eveos_qualification_manifest.py','eveos.qualification-manifest.v3',
        ('legacyScript','defaultWorkers','deduplications','gates'),'qualification gate scheduling and release coverage'),
}
GROUP_CLAUSE = {
    'shared-api-literal':'contract-divergence',
    'multiple-state-writers':'fragmentation',
    'competing-global-owners':'fragmentation',
}
NEXT = {
    'dead-file':'Verify runtime, indirect, external and dormant consumers before deciding useful file coverage.',
    'dead-code':'Collect exact runtime hits or direct unreachable proof for the executable population.',
    'documentation-vitality':'Review documented behavior and renderer destinations against the exact implementation.',
    'structural-hygiene':'Establish actual responsibility boundaries, coupling and any repository size-policy exception.',
    'test-vitality':'Map positive and negative outcomes to the cell contracts and their environments.',
    'dup-code':'Review candidate peers for behavior, ownership and extraction impact.',
    'outdated-code':'Verify current consumers and any supported replacement before deciding supersession.',
    'categorization':'Verify artifact kind, responsible owner and functional contexts beyond path classification.',
    'fragmentation':'Verify allocation and coordination of the same responsibilities across the owning cells.',
    'contract-divergence':'Compare inputs, results, failure behavior and authority against exact interface consumers.',
}


def observation(result, reason):
    return dict(result=result,reason=reason)


def proposed(path, kind, *extra, subjects=None):
    evidence = sorted({path,POLICY,*extra})
    if subjects is None:
        return dict(method=UNESTABLISHED,applicability='undetermined',evidence=evidence,
                    denominator='The discovery population does not establish the complete clause.',
                    counterevidence=NEXT[kind])
    return dict(method=SEMANTIC,applicability='eligible',evidence=evidence,
                denominator='One unit per distinct subject in the documented artifact scope.',
                counterevidence=NEXT[kind],
                subjects={key:dict(path=owner,contract=contract) for key,(owner,contract,_) in subjects.items()},
                observations={key:item for key,(_,_,item) in subjects.items()})


def catalog_rule(path, definition, documents, exact):
    owner,schema,keys,role=definition
    lines=documents.get(path)
    consumer=documents.get(owner)
    if (not lines or not consumer or exact.get(owner,{}).get('oid')!=CONSUMER_REVISIONS[owner]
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
    return owner,role,keys


class ScriptSources(HTMLParser):
    def __init__(self, lines):
        super().__init__()
        self.sources=[]
        self.feed('\n'.join(lines))
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag=='script':
            self.sources.extend(value.split('?',1)[0] for key,value in attrs if key=='src' and value)


def registered_script_chunks(exact, documents):
    if exact.get(CHUNK_LOADER,{}).get('oid')!=CHUNK_LOADER_REVISION or not documents.get(ENTRY_PAGE):
        return {}
    scripts=ScriptSources(documents[ENTRY_PAGE]).sources
    if scripts.count(CHUNK_LOADER)!=1:
        return {}
    permitted=scripts[:scripts.index(CHUNK_LOADER)]
    chunks={}
    for path,lines in documents.items():
        if not path.startswith(CHUNK_PREFIX) or not lines or scripts.count(path)!=1 or path not in permitted:
            continue
        if lines[0].strip()!='/* EveOS Manifest Scripts Part */':
            continue
        text='\n'.join(line.strip() for line in lines[1:] if line.strip() and not line.lstrip().startswith('//'))
        if not text.startswith(CHUNK_START) or not text.endswith(']);'):
            continue
        try:
            assets=json.loads(text[len(CHUNK_START):-2])
        except ValueError:
            continue
        if not isinstance(assets,list) or not assets:
            continue
        paths=[ASSET_REF.fullmatch(asset) if isinstance(asset,str) else None for asset in assets]
        if not all(match and exact.get(match[1],{}).get('mode') in ('100644','100755') for match in paths):
            continue
        chunks[path]=len(assets)
    return chunks


def load_documents(view):
    return json.loads(view.artifact('documentation-file-links.json'),object_pairs_hook=unique_fields)


class ProducerMethods:
    def __init__(self, source, view):
        self.source,self.view=source,view
        paths={path for candidate,rule in CATALOGS.items() for path in (candidate,rule[0])}
        paths.add(ENTRY_PAGE)
        entries=[entry for entry in source.entries if (entry.path in paths or entry.path.startswith(CHUNK_PREFIX))
                 and entry.mode in ('100644','100755')]
        read=blob_prefixes(source.arguments[0],entries,limit=256*1024,prefix_lines=None)
        documents={entry.path:read.get(entry.oid,(None,))[0] for entry in entries}
        self.catalogs={path:rule for path,definition in CATALOGS.items()
                       if (rule:=catalog_rule(path,definition,documents,source.exact)) is not None}
        self.chunks=registered_script_chunks(source.exact,documents)
        self.documents=load_documents(view)

    def structural(self, row):
        path=row['path']
        size=row['clauses']['structural-hygiene'].get('reproducibleObservation')
        owners=[]
        subjects={}
        if size and size['result'] in ('PASS','FAIL'):
            require(size['revision']==row['revision'] and size['policyRevision']==self.source.exact[SIZE_POLICY]['oid'],
                    'Structural measurement differs from the exact mapped object')
            owners.append(SIZE_POLICY)
            subjects['physical-line-limit']=(SIZE_POLICY,'Measure the complete tracked artifact against the applicable line limit.',
                observation(size['result'],f"{size['lines']} physical lines, with a limit of {size['limit']}."))
        known=self.catalogs.get(path)
        if known:
            owner,role,keys=known
            owners.append(owner)
            subjects['declared-responsibilities']=(path,'Check that every top-level group has a role within one declared catalog.',
                observation('PASS',f"The schema and all top-level groups ({', '.join(keys)}) implement {role}."))
            subjects['consumer-boundary']=(owner,'Check division of labor between the data artifact and its loader.',
                observation('PASS','The JSON supplies declarative data and its exact consumer owns loading and validation.'))
        elif path in self.chunks:
            owners.extend((ENTRY_PAGE,CHUNK_LOADER))
            subjects['declarative-chunk']=(path,'Check the complete source grammar for exactly one literal chunk publication.',
                observation('PASS',f"The source declares {self.chunks[path]} tracked scripts in one literal chunk."))
            subjects['bootstrap-consumer']=(CHUNK_LOADER,'Check exact entry-page registration and its assembly owner.',
                observation('PASS','The entry page loads the chunk once before the registered assembler.'))
        else:
            subjects['responsibility-and-coupling']=(path,'Evaluate the responsibilities and effective coupling of the complete artifact.',
                observation('UNKNOWN',NEXT['structural-hygiene']))
        return proposed(path,'structural-hygiene',*owners,subjects=subjects)

    def categorization(self, row):
        path=row['path']
        known=self.catalogs.get(path)
        if known:
            owner,role,_=known
            return proposed(path,'categorization',owner,subjects={
                'declared-json-format':(path,'Classify the entire strict JSON document according to its declared schema.',
                    observation('PASS','The document is configuration data for one native catalog schema.')),
                'declared-catalog-consumer':(owner,'Verify the registered catalog consumer and the functional scope of its groups.',
                    observation('PASS',f"The tracked consumer loads this catalog for {role}.")),
            })
        if path in self.chunks:
            return proposed(path,'categorization',ENTRY_PAGE,CHUNK_LOADER,subjects={
                'manifest-source-artifact':(path,'Classify the complete literal declaration as a browser manifest part.',
                    observation('PASS','The source only registers a data chunk and initializes its manifest globals.')),
                'manifest-assembly-context':(ENTRY_PAGE,'Verify the declared boot context and direct manifest consumer.',
                    observation('PASS','The exact entry page registers this source before the owning assembler.')),
            })
        return proposed(path,'categorization',subjects={
            'inventory-classification':(path,'Assess the proposed artifact kind against the exact file contents.',
                observation('UNKNOWN',f"Native classification proposes {row['category']}; semantic artifact kind remains open.")),
            'functional-ownership':(path,'Verify the owner and distinguish declared and candidate memberships.',
                observation('UNKNOWN',f"The graph lists {row['functionalMemberships']} candidate memberships. {NEXT['categorization']}")),
        })

    def documentation(self,row):
        path=row['path']
        links=self.documents[path]['links']
        policies=['tools/dex/documentation_observations.py','tools/dex/markdown_fragments.py']
        subjects={
            'documentation-accuracy':(path,'Check the guide claims against the implementation and intended audiences.',
                observation('UNKNOWN',NEXT['documentation-vitality'])),
        }
        for field,label in (('result','tracked file destinations'),('fragmentStatus','native fragment destinations'),
                            ('referenceFragmentStatus','reference-rendered fragment destinations')):
            scoped=Counter(link[field] for link in links if field in link)
            if not scoped:
                continue
            disposition='FAIL' if scoped['FAIL'] else 'UNKNOWN' if scoped['UNASSESSED'] else 'PASS'
            subjects[field.lower()]=(path,f"Review all {label} captured by the exact Markdown observation artifact.",
                observation(disposition,f"Observed {scoped['PASS']} resolved, {scoped['FAIL']} failed and "
                            f"{scoped['UNASSESSED']} unresolved {label}."))
        if 'referencefragmentstatus' in subjects:
            policies.extend(('tools/dex/markdown_renderer.py','tools/dex/markdown_renderer.ps1'))
        return proposed(path,'documentation-vitality',*policies,subjects=subjects)

    def clause(self, row, kind):
        if kind=='structural-hygiene':
            return self.structural(row)
        if kind=='categorization':
            return self.categorization(row)
        if kind=='documentation-vitality' and row['path'] in self.documents:
            return self.documentation(row)
        return self.partial(row,kind)

    def partial(self, row, kind):
        path=row['path']
        advisory=row['advisory']
        subjects={}
        for name,counts in sorted(advisory.get('populations',{}).items()):
            definition=MEASURES[name]
            if definition['clause']!=kind:
                continue
            description=', '.join(f'{key}={value}' for key,value in sorted(counts.items()))
            outcome='FAIL' if counts.get('adverse') else 'UNKNOWN' if counts.get('unknown') else 'PASS'
            subjects[name]=(path,definition['contract'],observation(outcome,f'Bounded observations only. {description}.'))
        groups=[group for group in self.view.group_membership[row['id']] if GROUP_CLAUSE.get(group['kind'])==kind]
        if groups:
            total=len(set().union(*(group['members'] for group in groups)))
            subjects['candidate-relations']=(path,'Check the source-backed candidate groups against actual responsibilities.',
                observation('UNKNOWN',f'{len(groups)} candidate groups across {total} tracked cells require semantic review.'))
        if kind=='dup-code' and advisory.get('definitionOverlap'):
            subjects['candidate-definitions']=(path,'Review the proposed definition overlaps and any distinct runtime contracts.',
                observation('UNKNOWN','Parsed structure identifies candidates. Behavior and extraction impact need review.'))
        if kind=='outdated-code' and advisory.get('deprecationLines'):
            subjects['deprecation-declaration']=(path,'Compare the source deprecation note to current callers and replacement behavior.',
                observation('UNKNOWN','An exact source deprecation annotation requires current consumer evidence.'))
        if not subjects:
            return proposed(path,kind)
        subjects['whole-clause-closure']=(path,'Complete the remaining clause scope and resolve evidence gaps.',
                                       observation('UNKNOWN',NEXT[kind]))
        return dict(proposed(path,kind,subjects=subjects),applicability='undetermined')

    def plan(self, cohort, producer, cells):
        rules=self.view.rows
        return dict(schema='eveos.dex.cohort-plan.v2',cohort=cohort,producer=producer,cells=[
            dict(path=rules[cell]['path'],role=f"Assessment of {rules[cell]['category']} in {rules[cell]['subsystem']}",
                 criticality='normal' if rules[cell]['criticality']=='unreviewed' else rules[cell]['criticality'],
                 clauses={kind:self.clause(rules[cell],kind) for kind in sorted(CLAUSES)})
            for cell in cells])
