"""Query the exact native scorecard and its advisory observations."""
from collections import Counter, defaultdict
import json
import re

from advisory_health import MEASURES, bounds
from cell_review import read_bounded, require, sha, unique_fields
from interconnectivity import context_index
from invalidation import plan
from snapshot import git

MAX_SCORECARD_BYTES=96 * 1024 * 1024
STOP={'a','an','are','before','can','code','does','find','for','how','i','in','is','of',
      'or','should','the','there','this','to','what','where','which','who','with','would'}
VARIANTS={'synchronization':'sync','synchronise':'sync','synchronize':'sync','synchronizing':'sync',
          'persisted':'persistence','persist':'persistence','narrate':'narration','queued':'queue',
          'dependencies':'dependency','consumers':'consumer','superseded':'supersession','restored':'restore'}
WEIGHTS={'symbol':6,'command':6,'api':5,'documentation':4,'context':2,'location':1}


def terms(value):
    value=re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',value)
    value=re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1 \2',value)
    return {VARIANTS.get(token,token) for token in re.findall(r'[a-z0-9]+',value.casefold())
            if len(token)>=2 and token not in STOP}


class View:
    def __init__(self, repo, ref, directory, pin=None):
        self.root=directory.absolute()
        raw=read_bounded(self.root/'summary.json')
        require(pin is None or sha(raw)==pin,'Advisory scorecard summary digest differs')
        self.summary=json.loads(raw,object_pairs_hook=unique_fields)
        require(self.summary.get('advisory',{}).get('schema')=='eveos.dex.advisory.v1','Scorecard has no advisory evidence')
        self.commit=git(repo,'rev-parse','--verify',ref+'^{commit}').decode().strip()
        self.tree=git(repo,'rev-parse',self.commit+'^{tree}').decode().strip()
        require((self.commit,self.tree)==(self.summary['commit'],self.summary['tree']),'Advisory scorecard is stale for this ref')
        self.scorecard_sha256=sha(raw)
        self.rows={row['id']:row for row in (json.loads(line) for line in self.artifact('cell-scorecard.jsonl').splitlines())}
        self.paths={row['path']:cid for cid,row in self.rows.items()}
        require(len(self.rows)==len(self.paths)==self.summary['activeCells'],'Invalid advisory scorecard census')
        self.graph=json.loads(self.artifact('graph.json'))
        require((self.graph['commit'],self.graph['tree'])==(self.commit,self.tree),'Advisory graph snapshot differs')
        self.context_view=json.loads(self.artifact('contexts.json'))
        self.contexts,self.memberships,self.context_cells,_=context_index(self.context_view)
        self.candidates=json.loads(self.artifact('advisory-candidates.json'))
        self.incoming=defaultdict(list)
        self.outgoing=defaultdict(list)
        self.group_membership=defaultdict(list)
        for edge in self.graph['edges']:
            self.incoming[edge['target']].append(edge)
            self.outgoing[edge['source']].append(edge)
        for group in self.candidates['groups']:
            for cid in group['members']:
                self.group_membership[cid].append(group)

    def artifact(self,name):
        path=self.root/name
        require(path.is_file() and path.resolve()==path,'Invalid native scorecard artifact path')
        with path.open('rb') as stream:
            raw=stream.read(MAX_SCORECARD_BYTES+1)
        require(len(raw)<=MAX_SCORECARD_BYTES and sha(raw)==self.summary['artifactHashes'][name],
                'Native advisory artifact digest or size differs: '+name)
        return raw

    def result(self, **fields):
        return dict(commit=self.commit,tree=self.tree,scorecardSha256=self.scorecard_sha256,
                    evidence='EXACT_SNAPSHOT_ADVISORY',**fields)

    def identify(self,key):
        cid=self.paths.get(key.replace('\\','/'),key)
        require(cid in self.rows,'Unknown advisory cell path or identity')
        return cid

    def locate(self,cid):
        row=self.rows[cid]
        return {field:row[field] for field in ('id','path','revision','subsystem','category')}

    def context_id(self,key):
        if key in self.contexts:
            return key
        found=[cid for cid,entry in self.contexts.items() if entry['label'].casefold()==key.casefold()]
        require(len(found)==1,'Use an exact context ID or unambiguous label')
        return found[0]

    def members(self,cid):
        if self.contexts[cid]['kind']=='physical-scope':
            return {row['cell'] for row in self.context_view['memberships'] if row['context']==cid}
        return self.context_cells[cid]

    def search(self, query, *, prefix=None, context=None, limit=12):
        query_terms=terms(query)
        require(1<=len(query_terms)<=24 and len(query)<=480,'Supply 1–24 meaningful capability query terms')
        subset=self.members(self.context_id(context)) if context else self.rows
        provision=[]
        prevalence=Counter()
        for cid in subset:
            row=self.rows[cid]
            if prefix and not row['path'].casefold().startswith(prefix.replace('\\','/').casefold().rstrip('/')+'/'):
                continue
            facts=row['advisory']
            lexical={
                'symbol':' '.join(symbol['name'] for symbol in facts.get('symbols',[])),
                'command':' '.join(facts.get('commands',[])),
                'api':' '.join(facts.get('apiLiterals',[])),
                'documentation':' '.join(facts.get('headings',[])),
                'context':' '.join(self.contexts[key]['label'] for key in self.memberships[cid]),
                'location':row['path'],
            }
            matches={source:matched for source,words in lexical.items() if (matched:=terms(words)&query_terms)}
            if matches:
                present=set().union(*matches.values())
                prevalence.update(present)
                provision.append((cid,matches,present))
        ranked=[]
        for cid,matches,present in provision:
            points=sum(max(WEIGHTS[facet] for facet,hits in matches.items() if word in hits)
                       *(1+1/prevalence[word]) for word in sorted(present))
            ranked.append((-len(present),-points,self.rows[cid]['path'],cid,matches,present))
        output=[]
        for _,_,_,cid,matches,present in sorted(ranked)[:limit]:
            facts=self.rows[cid]['advisory']
            output.append(dict(**self.locate(cid),matched={key:sorted(value) for key,value in matches.items()},
                missingTerms=sorted(query_terms-present),
                symbols=[symbol for symbol in facts.get('symbols',[]) if terms(symbol['name'])&query_terms][:limit],
                commands=[command for command in facts.get('commands',[]) if terms(command)&query_terms][:limit],
                apiLiterals=[route for route in facts.get('apiLiterals',[]) if terms(route)&query_terms][:limit],
                candidateConsumers=len(self.incoming[cid]),relatedCandidateGroups=len(self.group_membership[cid])))
        return self.result(query=query,terms=sorted(query_terms),matches=len(ranked),results=output,closure='UNPROVEN')

    def relationship_rows(self,cid,direction,limit):
        if direction=='consumer':
            edges,neighbor=self.incoming[cid],'source'
        else:
            edges,neighbor=self.outgoing[cid],'target'
        priorities=('js-module-candidate','python-import-candidate','global-function-call-candidate')
        order=lambda edge:(edge['kind'] not in priorities,self.rows[edge[neighbor]]['path'],edge['kind'])
        return [dict(**self.locate(edge[neighbor]),relationship=edge['kind']) for edge in sorted(edges,key=order)[:limit]]

    def profile(self,key,limit):
        cid=self.identify(key)
        profile=self.rows[cid]
        supplemental=self.candidates['deprecations']
        populations={key:bounds(outcomes,thresholds=MEASURES[key]['healthThresholds'])
                     for key,outcomes in profile['advisory']['populations'].items()}
        return self.result(cell=profile,dependencies=self.relationship_rows(cid,'dependency',limit),
            consumers=self.relationship_rows(cid,'consumer',limit),
            candidateTests=self.references(cid,'test-candidate',limit),
            candidateDocumentation=self.references(cid,'documentation',limit),
            functionalContexts=[self.contexts[value] for value in sorted(self.memberships[cid])][:limit],
            totals=dict(dependencies=len(self.outgoing[cid]),consumers=len(self.incoming[cid]),
                        relatedCandidateGroups=len(self.group_membership[cid])),
            related=[dict(kind=group['kind'],groupId=group['id'],members=len(group['members']),
                          peers=[self.locate(other) for other in group['members'] if other!=cid][:limit])
                     for group in self.group_membership[cid][:limit]],
            supersession=[item for item in supplemental if item['cell']==cid],
            boundedPopulations=populations,
            uncertainties=['Dependency closure','Owner and behavioral equivalence','Unbound dynamic or generated references'])

    def references(self,cid,category,limit):
        ids={edge['source'] for edge in self.incoming[cid] if self.rows[edge['source']]['category']==category}
        return [self.locate(other) for other in sorted(ids,key=lambda other:self.rows[other]['path'])[:limit]]

    def retirement(self,key,limit):
        cid=self.identify(key)
        reduced=dict(self.graph,nodes=[node for node in self.graph['nodes'] if node['id']!=cid],
            edges=[edge for edge in self.graph['edges'] if cid not in (edge['source'],edge['target'])],
            groups=[dict(group,ids=[other for other in group['ids'] if other!=cid])
                    for group in self.graph['groups'] if any(other!=cid for other in group['ids'])])
        report=plan(self.graph,reduced)
        related={other for group in self.group_membership[cid] for other in group['members'] if other!=cid}
        affected=sorted((row for row in report['candidates'] if row['id']!=cid),key=lambda row:row['path'])
        return self.result(cell=self.locate(cid),hypothesis='RETIREMENT_REVIEW_ONLY',candidateImpacts=len(affected),
                           affected=affected[:limit],relatedPeerCells=len(related),closure='UNPROVEN')

    def context(self,key,limit):
        cid=self.context_id(key)
        cells=sorted(self.members(cid),key=lambda cell:self.rows[cell]['path'])
        return self.result(context=self.contexts[cid],members=len(cells),cells=[self.locate(cell) for cell in cells[:limit]],
                           boundedPopulations=self.summary['advisory']['health']['contexts'].get(cid,{}),
                           related=[link for link in self.context_view['links'] if cid in (link['parent'],link['child'])][:limit],
                           closure='UNPROVEN')


def compare(repo, earlier, current):
    require(earlier.commit!=current.commit,'Comparison requires a different commit')
    git(repo,'merge-base','--is-ancestor',earlier.commit,current.commit)
    impact=plan(earlier.graph,current.graph)
    def memberships(view):
        return {group['id']:group for group in view.candidates['groups']}
    old,new=memberships(earlier),memberships(current)
    gained=set(new)-set(old)
    lost=set(old)-set(new)
    candidate_cells=defaultdict(set)
    for group in [*(old[key] for key in sorted(lost)),*(new[key] for key in sorted(gained))]:
        for cid in group['members']:
            candidate_cells[cid].add(group['kind'])
    return current.result(priorCommit=earlier.commit,candidateImpactCount=len(impact['candidates']),
                          candidateImpacts=impact['candidates'],changedAdvisoryGroups=len(lost)+len(gained),
                          advisoryPeers=[dict(id=cid,path=(current.rows.get(cid) or earlier.rows[cid])['path'],
                                             reasons=sorted(reasons)) for cid,reasons in sorted(candidate_cells.items())],
                          semanticReuseApproved=0)
