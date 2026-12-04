"""Many-to-many context memberships derived from DEX-3 evidence, not runtime proof."""
from collections import defaultdict, deque, Counter
from pathlib import PurePosixPath
from invalidation import index

SCHEMA = 'eveos.dex.interconnectivity.v1'
KINDS = {'js-module-candidate', 'python-import-candidate', 'literal-reference-candidate', 'global-function-call-candidate'}
MAX_MEMBERSHIPS = 2_000_000
MAX_VISITS = 10_000_000


def entry_candidate(node):
    path = PurePosixPath(node['path'])
    return node['category'] == 'source-candidate' and (
        path.suffix.lower() == '.html' or path.name.lower() == 'dashboard.js')


def build(graph, *, declarations=(), parent_links=()):
    """Separate physical location, functional candidates and explicit declarations.

    Declarations: (context ID, iterable of root cell IDs). Parent links: (parent, child).
    Declared IDs use the declared: namespace. Cycles are permitted and bounded.
    """
    nodes = index(graph)
    contexts, memberships, links = {}, {}, set()
    forward = defaultdict(set)
    for e in graph['edges']:
        if e['kind'] in KINDS and nodes[e['source']]['category'] not in {'test-candidate','documentation'}:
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
    queue=deque(sorted(affected))
    while queue:
        child=queue.popleft()
        for parent in sorted(ap[child]|bp[child]):
            if parent not in affected:affected.add(parent);queue.append(parent)
    return dict(reviewContexts=sorted(affected),reviewCellCandidates=sorted({i for c in affected for i in am[c]|bm[c]}),
                state='CONTEXT_REVIEW_REQUIRED' if affected else 'NO_DETECTED_CONTEXT_CHANGE',
                qualification='NOT_QUALIFIED')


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
