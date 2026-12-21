"""Many-to-many context memberships derived from DEX-3 evidence, not runtime proof."""
from collections import defaultdict, deque, Counter
from pathlib import PurePosixPath
from invalidation import index

SCHEMA = 'eveos.dex.interconnectivity.v1'
ENGINEERING_ENTRY_EVIDENCE = 'DIRECT_REGISTERED_PYTHON_WRITTEN_CALL_V1'
KINDS = {'js-module-candidate', 'python-import-candidate', 'literal-reference-candidate', 'global-function-call-candidate'}
MAX_MEMBERSHIPS = 2_000_000
MAX_VISITS = 10_000_000


def entry_candidate(node):
    path = PurePosixPath(node['path'])
    return node['category'] == 'source-candidate' and (
        path.suffix.lower() == '.html' or path.name.lower() == 'dashboard.js')


def build(graph, *, declarations=(), parent_links=(), edge_kinds=KINDS):
    """Separate physical location, functional candidates and explicit declarations.

    Declarations: (context ID, iterable of root cell IDs). Parent links: (parent, child).
    Declared IDs use the declared: namespace. Cycles are permitted and bounded.
    """
    nodes = index(graph)
    contexts, memberships, links = {}, {}, set()
    forward = defaultdict(set)
    for e in graph['edges']:
        if e['kind'] in edge_kinds and nodes[e['source']]['category'] not in {'test-candidate','documentation'}:
            forward[e['source']].add((e['target'], e['kind']))

    def context(cid, kind, label):
        if cid in contexts and contexts[cid] != dict(id=cid, kind=kind, label=label):
            raise ValueError('Conflicting context identity')
        contexts[cid] = dict(id=cid, kind=kind, label=label)

    def member(cid, cell, kind, via=None, edge=None):
        key = (cid, cell, kind)
        if key not in memberships:
            if len(memberships) >= MAX_MEMBERSHIPS: raise ValueError('Membership budget exceeded')
            memberships[key] = dict(context=cid, cell=cell, kind=kind, via=via, edge=edge)

    roots = defaultdict(set)
    entry_ids = {i: 'entry:'+i for i,n in nodes.items() if entry_candidate(n)}
    for i,n in sorted(nodes.items()):
        parts = PurePosixPath(n['path']).parts[:-1]
        # Physical scopes are an inventory dimension, not evidence of shared execution.
        parent = None
        for pos in range(1,len(parts)+1):
            label = '/'.join(parts[:pos]); cid='scope:'+label
            context(cid,'physical-scope',label); member(cid,i,'physical-location')
            if parent: links.add((parent,cid,'physical-containment'))
            parent=cid
        if not parts:
            context('scope:','physical-scope','Repository root');member('scope:',i,'physical-location')
            parent='scope:'
        if i in entry_ids:
            cid=entry_ids[i];context(cid,'entry-candidate',n['path']);roots[cid].add(i)
            links.add((parent,cid,'physical-entry-location'))
    for cid, cell_ids in declarations:
        if not isinstance(cid,str) or not cid.startswith('declared:') or not cid[9:]:
            raise ValueError('Invalid declared context ID')
        ids=set(cell_ids)
        if not ids or not ids<=nodes.keys():raise ValueError('Unknown declared root')
        if cid in contexts:raise ValueError('Duplicate declared context')
        context(cid,'declared-context',cid[9:]);roots[cid].update(ids)
    for parent,child in parent_links:
        if parent not in contexts or child not in contexts or parent==child:raise ValueError('Invalid context link')
        links.add((parent,child,'declared-containment'))
    visits=0
    for cid,starts in sorted(roots.items()):
        seen=set(starts);queue=deque(sorted(starts))
        for i in sorted(starts):member(cid,i,'declared-root' if cid.startswith('declared:') else 'entry-root-candidate')
        while queue:
            i=queue.popleft()
            for dst,kind in sorted(forward[i]):
                visits+=1
                if visits>MAX_VISITS:raise ValueError('Traversal budget exceeded')
                if dst in entry_ids and entry_ids[dst]!=cid:
                    links.add((cid,entry_ids[dst],'entry-reachability-candidate'))
                if dst not in seen:
                    seen.add(dst);queue.append(dst);member(cid,dst,'reachable-candidate',i,kind)
    return dict(schema=SCHEMA,commit=graph.get('commit'),tree=graph['tree'],
                contexts=[contexts[k] for k in sorted(contexts)],
                memberships=[memberships[k] for k in sorted(memberships)],
                links=[dict(parent=a,child=b,kind=c) for a,b,c in sorted(links)],
                completeness='UNPROVEN',qualification='NOT_QUALIFIED')


def context_index(view, *, inherited=True):
    if view['schema']!=SCHEMA:raise ValueError('Unknown context schema')
    contexts={c['id']:c for c in view['contexts']}
    if len(contexts)!=len(view['contexts']):raise ValueError('Duplicate context')
    bycell,bycontext,parents=defaultdict(set),defaultdict(set),defaultdict(set)
    seen=set()
    for m in view['memberships']:
        key=(m['context'],m['cell'],m['kind'])
        if key in seen or m['context'] not in contexts:raise ValueError('Invalid membership')
        seen.add(key)
        if m['kind']!='physical-location':
            bycell[m['cell']].add(m['context']);bycontext[m['context']].add(m['cell'])
    for e in view['links']:
        if e['parent'] not in contexts or e['child'] not in contexts:raise ValueError('Dangling context link')
        if e['kind'] in {'declared-containment','entry-reachability-candidate'}:
            parents[e['child']].add(e['parent'])
    if inherited:
        # Propagate effective membership upward without creating another cell identity.
        queue=deque((c,i) for c,ids in bycontext.items() for i in ids)
        count=len(queue);visits=0
        while queue:
            child,cell=queue.popleft()
            for parent in parents[child]:
                visits+=1
                if visits>MAX_VISITS:raise ValueError('Inherited membership traversal budget exceeded')
                if cell not in bycontext[parent]:
                    count+=1
                    if count>MAX_MEMBERSHIPS:raise ValueError('Inherited membership budget exceeded')
                    bycontext[parent].add(cell);bycell[cell].add(parent);queue.append((parent,cell))
    return contexts,bycell,bycontext,parents


def membership_kinds(view, pairs):
    """For bounded effective members, distinguish actual graph rows from inheritance."""
    kinds={pair:set() for pair in pairs}
    if kinds:
        for row in view['memberships']:
            key=row['context'],row['cell']
            if key in kinds:
                kinds[key].add(row['kind'])
    return {key:sorted(values) if values else ['inherited-context-candidate'] for key,values in kinds.items()}


def context_review(old,new,changed_ids):
    """Notify all functional consumers, including old memberships and nested contexts.

    Review candidates are NOT forced score invalidations for every member.
    """
    a,ac,am,ap=context_index(old);b,bc,bm,bp=context_index(new)
    changed=set(changed_ids)
    affected={c for i in changed for c in ac[i]|bc[i]}
    affected.update(c for c in a.keys()|b.keys() if a.get(c)!=b.get(c) or am[c]!=bm[c])
    oldlinks={(e['parent'],e['child'],e['kind']) for e in old['links'] if e['kind'] in {'declared-containment','entry-reachability-candidate'}}
    newlinks={(e['parent'],e['child'],e['kind']) for e in new['links'] if e['kind'] in {'declared-containment','entry-reachability-candidate'}}
    affected.update(c for link in oldlinks^newlinks for c in link[:2])
    def ancestors(contexts):
        queue=deque(sorted(contexts))
        while queue:
            child=queue.popleft()
            for parent in sorted(ap[child]|bp[child]):
                if parent not in contexts:contexts.add(parent);queue.append(parent)
        return contexts

    def direct_roles(view):
        return {(m['context'],m['cell'],m['kind']) for m in view['memberships'] if m['kind']!='physical-location'}

    # Effective membership can survive a role change. One representative path is not a role.
    pairs={key[:2] for key in direct_roles(old)^direct_roles(new)
           if key[1] in am.get(key[0],()) and key[1] in bm.get(key[0],())}
    prior,current=membership_kinds(old,pairs),membership_kinds(new,pairs)
    roles=[dict(context=c,cell=i,priorKinds=prior[c,i],currentKinds=current[c,i]) for c,i in sorted(pairs)]
    topology=ancestors(affected)
    cells={i for c in topology for i in am[c]|bm[c]}|{i for _,i in pairs}
    contexts=topology|ancestors({c for c,_ in pairs})
    return dict(reviewContexts=sorted(contexts),reviewCellCandidates=sorted(cells),membershipRoleChanges=roles,
                state='CONTEXT_REVIEW_REQUIRED' if contexts else 'NO_DETECTED_CONTEXT_CHANGE',
                qualification='NOT_QUALIFIED')


def registered_fixture_participation(repo, entries):
    """Exact mounted browser consumers, separate from runtime ownership."""
    import json
    from cell_review import require, unique_fields
    from cohort_populations import INVENTORY, ROUTE_POLICY, PopulationEvaluatorUnavailable, storage_inventory
    from snapshot import git

    catalog = 'tools/fixtures/catalog.json'
    anchors = (catalog,INVENTORY,ROUTE_POLICY)
    exact = {e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    if any(exact.get(path,{}).get('mode')!='100644' for path in anchors):
        return dict(state='REGISTRATION_UNAVAILABLE',contexts=[])
    try:
        reader,manifest = storage_inventory(repo,exact)
    except PopulationEvaluatorUnavailable:
        return dict(state='EVALUATOR_NOT_EXACT',contexts=[])
    raw = git(repo,'cat-file','blob',exact[catalog]['oid'])
    data = json.loads(raw,object_pairs_hook=unique_fields)
    browser = [row for row in data['fixtures'] if row.get('adapter')=='browser']
    require(data['schema']==1 and len(browser)==len(reader.LANES)==len({row['id'] for row in browser})
            and {row['lane'] for row in browser}==set(reader.LANES),'Fixture context lane registration differs')
    contexts = []
    for row in sorted(browser,key=lambda item:item['id']):
        mounted = []
        for route,path in sorted(reader.browser_scripts(manifest,row['lane']).items()):
            obj = exact.get(path)
            require(obj and obj['mode'] in ('100644','100755'),'Fixture context source is not tracked regular code')
            mounted.append(dict(route=route,path=path,object=obj,
                                role='probe' if route=='/probe.js' else 'mounted-dependency'))
        contexts.append(dict(id='fixture:'+row['id'],lane=row['lane'],
                             declaredLaneCapabilities=row['capabilities'],mounts=mounted))
    return dict(state='EXACT_DECLARED_BROWSER_MOUNTS',contexts=contexts,
                anchors={path:exact[path] for path in anchors},scope='REGISTRATION_NOT_EXECUTION_OR_PRODUCTION_OWNERSHIP')


def attach_fixture_participation(view, rows, evidence):
    view['fixtureParticipation'] = evidence
    by_path = defaultdict(list)
    for context in evidence['contexts']:
        for mount in context['mounts']:
            by_path[mount['path']].append(dict(context=context['id'],role=mount['role'],route=mount['route']))
    for row in rows:
        if row['path'] in by_path:
            row['registeredFixtureContexts'] = by_path[row['path']]


def source_context_entry_candidates(repo, rows, reports, edges, roles):
    """Project registered Python entry/call candidates without establishing membership."""
    import re
    from relationships import python_delegation_sites
    from snapshot import git

    cells = {row['id']:row for row in rows if row.get('category')=='source-candidate'
             and row['mode'] in ('100644','100755') and PurePosixPath(row['path']).suffix=='.py'}
    subjects = defaultdict(dict)
    for report in reports:
        # Only a proposal explicitly anchored at the written target definition
        # can use that call as support. A different label/anchor gets no edge.
        match = re.match(r'^(?:async )?def ([A-Za-z_]\w*)\(',report['basis']['text'])
        if report['cell'] in cells and match:
            subjects[report['cell']][report['context']] = match[1]
    registrations = defaultdict(set)
    for role in roles:
        root = cells.get(role['targetId'])
        if (root and role['kind']=='EXPLICIT_NPM_REGISTRATION' and role['runtime'] in ('python','python3')
                and role['targetRevision']==root['revision']):
            registrations[root['id']].add((role['script'],role['fingerprint']))
    incoming = defaultdict(set)
    for edge in edges:
        if (edge['kind']=='python-import-candidate' and edge['target'] in subjects
                and edge['source']!=edge['target'] and edge['source'] in registrations):
            incoming[edge['target']].add(edge['source'])

    def read(row):
        oid = row['revision']
        if int(git(repo,'cat-file','-s',oid))>262144:
            return b''
        return git(repo,'cat-file','blob',oid)

    for subject, callers in incoming.items():
        target = cells[subject]
        path = PurePosixPath(target['path'])
        owner = read(target)
        for cid in sorted(callers,key=lambda key:cells[key]['path'])[:8]:
            root = cells[cid]
            if PurePosixPath(root['path']).parent!=path.parent:
                continue
            calls = python_delegation_sites(owner,read(root),path.stem)
            for context,symbol in subjects[subject].items():
                if list(subjects[subject].values()).count(symbol)!=1:
                    continue
                sites = [dict(caller=caller,symbol=name,line=line) for caller,name,line in calls if name==symbol]
                if sites:
                    yield (subject,context),dict(rootCell=cid,rootPath=root['path'],rootRevision=root['revision'],
                        rootCommands=[dict(script=name,registration=fingerprint) for name,fingerprint in sorted(registrations[cid])[:8]],
                        subjectCell=subject,subjectRevision=target['revision'],subjectSymbol=symbol,sites=sites[:8],
                        kind='REGISTERED_PYTHON_ENTRY_WITH_WRITTEN_CALL_CANDIDATE',authority='NOT_ASSERTED',execution='NOT_INFERRED')


def attach_source_responsibilities(repo, view, rows, binding, edges=None, roles=None):
    """Bind a scoped capability proposal to immutable source, without authority."""
    from cell_review import ARTIFACT_NAME, require
    from cell_review_policy import read_json
    from snapshot import git

    path,pin = binding
    data = read_json(path,pin)
    require(data.get('commit')==view['commit'] and data.get('tree')==view['tree'],
            'Responsibility evidence belongs to another snapshot')
    claims = data.get('claims')
    require(isinstance(claims,list) and 0<len(claims)<=64,'Invalid responsibility claim population')
    cells = {entry['path']:entry for entry in rows}
    seen, reports = set(), []
    for item in claims:
        require(isinstance(item,dict) and set(item)=={'path','context','revision','basis','limits'},
                'Invalid scoped responsibility claim')
        require(isinstance(item['path'],str),'Invalid responsibility source path')
        cell = cells.get(item['path'])
        name = item['context']
        require(cell and cell['mode'] in ('100644','100755') and cell['revision']==item['revision']
                and isinstance(name,str) and ARTIFACT_NAME.fullmatch(name),'Stale or invalid responsibility binding')
        key = (cell['id'],name)
        require(key not in seen,'Duplicate responsibility claim')
        seen.add(key)
        require(int(git(repo,'cat-file','-s',cell['revision']))<=262144,'Responsibility source exceeds budget')
        source = git(repo,'cat-file','blob',cell['revision']).decode('utf-8-sig').splitlines()
        for anchor in (item['basis'],item['limits']):
            require(isinstance(anchor,dict) and set(anchor)=={'line','text'}
                    and type(anchor['line']) is int and 1<=anchor['line']<=len(source)
                    and isinstance(anchor['text'],str) and 8<=len(anchor['text'])<=1200,
                    'Invalid responsibility source excerpt')
            excerpt = anchor['text'].splitlines()
            start = anchor['line']-1
            require(source[start:start+len(excerpt)]==excerpt,'Responsibility source excerpt differs')
        report = dict(**item,cell=cell['id'],state='SOURCE_ANCHORED_PROPOSAL_ONLY')
        reports.append(report)
        cell.setdefault('sourceResponsibilityCandidates',[]).append(name)
    entries = defaultdict(list)
    if edges and roles:
        for cell,entry in source_context_entry_candidates(repo,rows,reports,edges,roles):
            entries[cell].append(entry)
    for report in reports:
        key = (report['cell'],report['context'])
        if key in entries:
            report['engineeringEntryCandidates'] = entries[key]
    view['sourceResponsibilityEvidence'] = dict(sha256=pin,claims=reports,authority='NOT_ASSERTED')
    if edges is not None and roles is not None:
        view['sourceResponsibilityEvidence']['engineeringEntryProjection'] = ENGINEERING_ENTRY_EVIDENCE
    return dict(sha256=pin,claims=len(reports),authority='NOT_ASSERTED')


def compare_source_responsibilities(repo, before, after):
    """Compare source-bound proposals only; missing evidence is not removal."""
    from cell_review import require
    from snapshot import git

    def anchored(view):
        report = view.context_view.get('sourceResponsibilityEvidence',{})
        result = {}
        for claim in report.get('claims',[]):
            cid,key = claim['cell'],(claim['cell'],claim['context'])
            cell = view.rows.get(cid)
            if cell and (claim['path'],claim['revision']) == (cell['path'],cell['revision']):
                require(key not in result and claim['state']=='SOURCE_ANCHORED_PROPOSAL_ONLY'
                        and report.get('authority')=='NOT_ASSERTED','Invalid source responsibility evidence')
                result[key] = claim
        return result

    cached = {}
    def unique_anchor_matches(revision, claim):
        if revision not in cached:
            size = int(git(repo,'cat-file','-s',revision))
            try:
                cached[revision] = (git(repo,'cat-file','blob',revision).decode('utf-8-sig').splitlines()
                                    if size<=262144 else [])
            except UnicodeDecodeError:
                cached[revision] = []
        source = cached[revision]
        def present(anchor):
            excerpt = anchor['text'].splitlines()
            first = (i for i,line in enumerate(source) if line==excerpt[0] and source[i:i+len(excerpt)]==excerpt)
            return next(first,None) is not None and next(first,None) is None
        return {field:present(claim[field]) for field in ('basis','limits')}

    old,new = anchored(before),anchored(after)
    comparable = all(view.context_view.get('sourceResponsibilityEvidence',{}).get('engineeringEntryProjection')
                     ==ENGINEERING_ENTRY_EVIDENCE for view in (before,after))
    new_by_context = defaultdict(list)
    for cid,name in new.keys()-old.keys():
        new_by_context[name].append(cid)
    changes,rechecks = [],set()
    for cid,name in sorted(old.keys()|new.keys()):
        key = (cid,name)
        prior,fresh = old.get(key),new.get(key)
        a,b = before.rows.get(cid),after.rows.get(cid)
        identity = lambda row: (row['path'],row['revision'],row['mode']) if row else None
        same = identity(a)==identity(b)
        reasons = []
        matches = {}
        engineering = 'PROJECTION_UNAVAILABLE'
        if not prior:
            state = 'NEW_EXACT_PROPOSAL_REVIEW'
            reasons.append('new-proposal')
        elif fresh:
            for field in ('basis','limits'):
                if prior[field]['text']!=fresh[field]['text']:
                    reasons.append('positive-declaration-changed' if field=='basis' else 'negative-authority-exclusion-changed')
            if not same:
                reasons.append('source-binding-changed')
            if any(prior[field]['line']!=fresh[field]['line'] for field in ('basis','limits')):
                reasons.append('source-anchor-moved')
            if comparable:
                changed = prior.get('engineeringEntryCandidates',[])!=fresh.get('engineeringEntryCandidates',[])
                engineering = 'SUPPORT_CHANGED' if changed else 'SUPPORT_UNCHANGED'
                if changed:
                    reasons.append('registered-written-call-evidence-changed')
            state = 'CURRENT_REBOUND_PROPOSAL_REVIEW' if reasons else 'EXACT_PROPOSAL_CONTINUES'
        elif b is None:
            state = 'HISTORICAL_CELL_RETIRED'
            reasons.append('source-cell-retired')
        elif same:
            state = 'EXACT_PRIOR_SOURCE_CURRENT_PROPOSAL_UNAVAILABLE'
        else:
            matches = unique_anchor_matches(b['revision'],prior)
            state = ('PRIOR_ANCHORS_PRESENT_REBIND_REQUIRED' if all(matches.values())
                     else 'PRIOR_ANCHORS_UNVERIFIED_REVIEW_REQUIRED')
            reasons.append('source-binding-changed')
            if not matches['basis']: reasons.append('positive-declaration-unverified')
            if not matches['limits']: reasons.append('negative-authority-exclusion-unverified')
        possible = sorted(new_by_context[name]) if prior and not fresh else []
        if possible:
            reasons.append('possible-owner-reconciliation-not-proven')
        if reasons:
            rechecks.add(cid)
        changes.append(dict(cell=cid,context=name,state=state,reasons=reasons,prior=prior,current=fresh,
                            currentPath=b['path'] if b else None,anchorMatches=matches,engineeringEntryComparison=engineering,
                            otherCurrentProposalCells=possible))
    return dict(state='PROPOSALS_COMPARED' if changes else 'NO_EXACT_PROPOSALS_TO_COMPARE',
                proposals=changes,reassessmentCandidates=sorted(rechecks),authority='NOT_ASSERTED',
                membershipCarried=False,wholeAssessmentCarried=False)


def scoped_memberships(view, contexts, effective):
    """Use directory containment for physical scopes and effective participation for functional scopes."""
    members = {cid:set(effective.get(cid, ())) if context['kind']!='physical-scope' else set()
               for cid,context in contexts.items()}
    for row in view['memberships']:
        if row['kind']=='physical-location':
            cid = row['context']
            if contexts[cid]['kind']!='physical-scope':
                raise ValueError('Physical location belongs to a functional context')
            members[cid].add(row['cell'])
    return members


def summarize(view):
    contexts,bycell,_,_=context_index(view)
    _,direct,_,_=context_index(view,inherited=False)
    return dict(contextCount=len(contexts),contextTypes=dict(Counter(c['kind'] for c in contexts.values())),
                membershipCount=len(view['memberships']),membershipTypes=dict(Counter(m['kind'] for m in view['memberships'])),
                functionalMultiMembershipCells=sum(len(c)>1 for c in bycell.values()),
                inheritedMemberships=sum(len(cs-direct[i]) for i,cs in bycell.items()),
                functionalMembershipCells=len(bycell),
                contextLinks=dict(Counter(e['kind'] for e in view['links'])),
                completeness='UNPROVEN',qualification='NOT_QUALIFIED',healthScore=None)
