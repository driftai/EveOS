"""Rank capability evidence from the native scorecard without filtering weak candidates."""
from collections import Counter, defaultdict
from fractions import Fraction
import re

from cell_review import require
from snapshot import git

STOP = frozenset('a an and are before can code do does find for function functions how i in is it manage me module modules of or own owns should the there this to what where which who with would'.split())
VARIANTS = {'synchronization':'sync','synchronise':'sync','synchronize':'sync','synchronizing':'sync',
            'persisted':'persistence','persist':'persistence','narrate':'narration','queued':'queue',
            'dependencies':'dependency','consumers':'consumer','superseded':'supersession',
            'restored':'restore','recover':'recovery','recovers':'recovery','workspaces':'workspace',
            'documents':'document','queues':'queue','tests':'test','routes':'route','loop':'repeat',
            'bridge':'route','retention':'retain','recursive':'nested',
            'replacement':'replace','replaced':'replace','replaces':'replace','replacing':'replace'}
WEIGHTS = {'symbol':9,'command':13,'api':12,'documentation':7,'file':12,'signal':5,'context':1,'location':1}
PRIMARY = frozenset({'symbol','command','api','documentation','file','signal'})


# Exact named readers of maintained repository path lists. These owners test
# prerequisites, not Markdown content or the health of the referenced document.
_PATH_PRESENCE_READERS = (
    ('tools/audit/eveos_repo_hygiene_guard.mjs', 'c7cbc53946bc549c7f88d33bdd6af26afffdbdef',
     'git-index-membership', 'const durable = [', '];\nfor (const file of durable) if (!trackedSet.has(file))'),
    ('tools/setup/eveos_doctor.mjs', '5fb6bc1a79bca9576ac5e865a062598dfadcef23',
     'filesystem-existence', 'for (const file of [', ']) need(exists(file),'),
)


def direct_markdown_list(source, begin, end):
    """Read direct literals only from one identified path list in a pinned owner."""
    if source.count(begin)!=1 or source.count(end)!=1:
        return ()
    body, found, _=source.split(begin,1)[1].partition(end)
    tokens=[token.strip() for token in body.split(',')]
    if not found or any(not re.fullmatch(r"'[A-Za-z0-9_./-]+'|\.\.\.qualificationRoots", token)
                        for token in tokens if token):
        return ()
    return tuple(sorted({token[1:-1] for token in tokens if token.endswith(".md'")}))


def written_path_presence_uses(repo, entries):
    """Index pinned path requirements, independently of document content semantics."""
    objects = {entry.path: entry for entry in entries}
    uses = {}
    for reader, revision, check, begin, end in _PATH_PRESENCE_READERS:
        owner = objects.get(reader)
        if owner is None or (owner.mode, owner.oid) != ('100644', revision):
            continue
        source = git(repo, 'cat-file', 'blob', revision).decode('utf-8')
        for path in direct_markdown_list(source, begin, end):
            entry = objects.get(path)
            if entry is not None and entry.mode in ('100644', '100755'):
                uses.setdefault((path, entry.oid), []).append(dict(
                    scope='WRITTEN_PATH_PRESENCE_REQUIREMENT', reader=reader, readerRevision=revision,
                    check=check, contentReadEstablished=False, executionEstablished=False))
    return uses


def manifest_vm_use_continuity(earlier, current):
    """Compare file-use observations, never carry them into another snapshot."""
    def observed(view):
        return {cid for cid, row in view.rows.items() if row['advisory'].get('nativeManifestVmUse')}

    changes = []
    for cid in sorted(observed(earlier) | observed(current)):
        prior, after = earlier.rows.get(cid), current.rows.get(cid)
        old = prior['advisory'].get('nativeManifestVmUse', []) if prior else []
        new = after['advisory'].get('nativeManifestVmUse', []) if after else []
        same = bool(prior and after and (prior['path'], prior['revision']) == (after['path'], after['revision']))
        if not old:
            state = 'FIRST_OBSERVATION'
        elif not after:
            state = 'CELL_RETIRED'
        elif not new:
            state = 'HISTORICAL_ONLY' if same else 'HISTORICAL_ONLY_CHANGED_SUBJECT'
        else:
            state = 'FRESH_OBSERVATION_SAME_SUBJECT' if same else 'FRESH_OBSERVATION_CHANGED_SUBJECT'
        changes.append(dict(id=cid, path=(after or prior)['path'], state=state,
                            priorRevision=prior['revision'] if prior else None,
                            revision=after['revision'] if after else None,
                            priorObservations=old, currentObservations=new,
                            currentQualificationCarried=False))
    return dict(counts=dict(Counter(row['state'] for row in changes)), observations=changes)


def named_fixture_case_continuity(earlier, current):
    """Compare reported test identities without carrying execution or sensitivity."""
    def records(view):
        objects={node['path']:node.get('oid') for node in view.graph['nodes']}
        scoped=defaultdict(list)
        for gate in view.summary.get('nativeQualification',{}).get('affectedEngineeringGates',()):
            row=gate.get('fixtureCatalogCases')
            if (not isinstance(row,dict) or row.get('scope')!='RECORDED_CATALOG_TEST_CASES_ONLY'
                    or (gate.get('commit'),gate.get('tree'))!=(view.commit,view.tree)):
                continue
            if (any(not isinstance(row.get(k),str) or not row[k] for k in ('entry','suite'))
                    or not isinstance(row.get('caseNames'),list)
                    or not 0<len(row['caseNames'])<=128
                    or any(not isinstance(name,str) for name in row['caseNames'])
                    or len(set(row['caseNames']))!=len(row['caseNames'])
                    or not isinstance(row.get('directInputs'),dict)
                    or row['entry'] not in row['directInputs']
                    or any(not isinstance(k,str) or not isinstance(v,str) or objects.get(k)!=v or not re.fullmatch('[a-f0-9]{40}',v)
                           for k,v in row['directInputs'].items())):
                continue
            scoped[row['entry'],row['suite']].append(row)
        return scoped

    old,new=records(earlier),records(current)
    current_objects={node['path']:node.get('oid') for node in current.graph['nodes']}
    changes=[]
    for entry,suite in sorted(old.keys()|new.keys()):
        prior,after=old.get((entry,suite),[]),new.get((entry,suite),[])
        old_names={name for row in prior for name in row['caseNames']}
        new_names={name for row in after for name in row['caseNames']}
        changed=sorted({path for row in prior for path,oid in row['directInputs'].items()
                        if current_objects.get(path,'ABSENT') not in (None,oid)})
        unverified=sorted({path for row in prior for path in row['directInputs']
                           if path in current_objects and current_objects[path] is None})
        def evaluators(rows):
            found=set()
            for row in rows:
                e=row.get('evaluatorSourceSha256')
                if not isinstance(e,dict) or not e or any(not isinstance(k,str) or not isinstance(v,str)
                        or not re.fullmatch('[a-f0-9]{64}',v) for k,v in e.items()):
                    return set()
                found.add(tuple(sorted(e.items())))
            return found
        a,b=evaluators(prior),evaluators(after)
        both=bool(a and b)
        changes.append(dict(entry=entry,suite=suite,
            state='FRESH_AND_PRIOR' if prior and after else 'FRESH_ONLY' if after else 'HISTORICAL_ONLY',
            changedDirectInputs=changed,unverifiedDirectInputs=unverified,
            previouslyObservedCases=len(old_names),currentlyObservedCases=len(new_names),
            addedNames=sorted(new_names-old_names) if prior and after else [],
            removedNames=sorted(old_names-new_names) if prior and after else [],
            evaluatorComparison='SAME' if both and a==b else 'CHANGED' if both else 'UNESTABLISHED',
            executionCarried=False,assertionSensitivityCarried=False,wholeClauseCarried=False))
    return changes


def terms(value):
    value = re.sub(r'([a-z0-9])([A-Z])',r'\1 \2',value)
    value = re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1 \2',value)
    value = value.casefold().replace('audioflix','audio flix').replace('watchfusion','watch fusion')
    return {VARIANTS.get(token,token) for token in re.findall(r'[a-z0-9]+',value) if len(token)>=2 and token not in STOP}


def domain_names(row):
    parts=row['path'].split('/')
    names={row['subsystem'].rsplit('/',1)[-1]}
    if len(parts)>4 and parts[:3] in (['js','modules','features'],['js','modules','gemini']):
        names.add(parts[3])
    return names-{'js','tools','smoke','modules','gemini','core','vendor','tests','docs'}


def role(row, facts, symbols, primary, *, incoming=False, outgoing=False):
    if row['category']=='test-candidate':
        return 'test', ['test-cell-category']
    if row['category']=='documentation':
        return 'documentation', ['documentation-cell-category']
    hints=[]
    if facts.get('deprecationLines'):
        hints.append('deprecated-symbols-present')
    if symbols and all(symbol.get('forwarding') for symbol in symbols):
        return 'delegating-candidate', [*hints,'single-call-matching-definitions']
    if facts.get('roles') and any(item['operation']=='write' for item in facts['roles']) and primary:
        return 'owner-candidate', [*hints,'declared-state-write-and-matching-capability']
    if ('symbol' in primary or 'command' in primary) and incoming:
        return 'owner-candidate', [*hints,'matching-definition-or-command-with-candidate-consumers']
    if primary & {'symbol','command','api'}:
        return 'implementation-candidate', [*hints,'matching-definition-command-or-api']
    if outgoing:
        return 'consumer-candidate', [*hints,'outgoing-relationship-and-lexical-match']
    return 'related-candidate', hints


def independent_categorization(row):
    scope=row.get('clauses',{}).get('categorization',{}).get('independentScope',{})
    claim=scope.get('subjectReview',{})
    if claim.get('state')=='INDEPENDENT_BOUNDED_SUBJECTS' and claim.get('wholeClauseCarried') is False:
        # Show the existing exact claim separately; do not use it as a ranking or membership signal.
        keys=('state','scopeFingerprint','reviewSha256','subjects','omittedSubjects','wholeClauseCarried')
        return {key:claim[key] for key in keys}


def protocol_candidates(rows, subset, query_terms, capability_words):
    """Use rare exact protocol tags to surface a directly relevant cell's peers."""
    by_tag, tags = defaultdict(set), {}
    anchors = []
    for cid in subset:
        facts = rows[cid]['advisory']
        tags[cid] = {tag['name']: terms(tag['name']) for tag in facts.get('protocolTags', [])}
        for name in tags[cid]:
            by_tag[name].add(cid)
        if any(len(words & query_terms) >= 3 and len(words & capability_words) >= 2
               for words in tags[cid].values()):
            anchors.append(cid)
    peers = defaultdict(set)
    for cid in anchors:
        for name in tags[cid]:
            members = by_tag[name]
            if 2 <= len(members) <= 8 and tags[cid][name] & capability_words:
                for peer in members - {cid}:
                    peers[peer].add(name)
    return tags, peers


def rank(view, query, subset, prefix, limit):
    query_terms=terms(query)
    require(1<=len(query_terms)<=24 and len(query)<=480,'Supply 1–24 meaningful capability query terms')
    row_domains={cid:domain_names(row) for cid,row in view.rows.items()}
    aliases={name:terms(name) for name in set().union(*row_domains.values())}
    anchored={domain for domain,tokens in aliases.items() if tokens and tokens <= query_terms}
    anchor_words=set().union(*(aliases[domain] for domain in anchored)) if anchored else set()
    capability_words=query_terms-anchor_words or query_terms
    intent='test' if 'test' in query_terms else 'documentation' if query_terms & {'docs','documentation'} else 'capability'
    prefix=prefix.replace('\\','/').casefold().rstrip('/')+'/' if prefix else None
    tags, peers = protocol_candidates(view.rows, subset, query_terms, capability_words)
    prevalence=Counter()
    collected=[]
    for cid in subset:
        row=view.rows[cid]
        path=row['path']
        if prefix and not path.casefold().startswith(prefix):
            continue
        facts=row['advisory']
        tokenized=[(symbol,terms(symbol['name'])) for symbol in facts.get('symbols',[])]
        lexical={'symbol':set().union(*(words for _,words in tokenized)),
                 'command':terms(' '.join(facts.get('commands',[]))),
                 'api':terms(' '.join(facts.get('apiLiterals',[]))),
                 'documentation':terms(' '.join(facts.get('headings',[]))),
                 'signal':set().union(*tags[cid].values()),
                 'context':terms(' '.join(view.contexts[key]['label'] for key in view.memberships[cid])),
                 'file':terms(path.rsplit('/',1)[-1].rsplit('.',1)[0]), 'location':terms(path)}
        matched={key:found for key,words in lexical.items() if (found:=words&query_terms)}
        contracts = [(contract, terms(contract['fixture']) & capability_words)
                     for contract in facts.get('nativeContracts', ())]
        related = [(contract, words) for contract, words in contracts if len(words) >= 2]
        if related:
            matched['fixture'] = set().union(*(words for _,words in related))
        if not matched and not peers[cid]:
            continue
        hits=set().union(*matched.values())
        content={key:matches&capability_words for key,matches in matched.items() if key in PRIMARY and matches&capability_words}
        direct=set().union(*content.values())
        prevalence.update(direct)
        symbols=[symbol for symbol,words in tokenized if words&capability_words]
        relation,why=role(row,facts,symbols,set(content),incoming=bool(view.incoming[cid]),outgoing=bool(view.outgoing[cid]))
        specific=bool(row_domains[cid]&anchored or any(aliases[domain]<=lexical['location'] for domain in anchored))
        collected.append((cid,matched,hits,content,direct,relation,why,symbols,specific,related))

    def order(item):
        cid,_,hits,content,direct,relation,_,_,specific,related=item
        points=sum(max(WEIGHTS[key] for key,matches in content.items() if word in matches)
                   *(1+Fraction(1,prevalence[word])) for word in direct)
        points+=11*len(content.get('file',()))
        role_bonus={'owner-candidate':4,'implementation-candidate':2,'delegating-candidate':1,
                    'consumer-candidate':0,'test':-24,'documentation':-16}.get(relation,0)
        if relation==intent:
            role_bonus=20
        points+=min(30,6*len(peers[cid]))
        if intent=='capability':
            points+=max((8*len(words) for _,words in related),default=0)
        return (-(points+role_bonus+(12 if specific else 0)),-len(direct),-len(hits),view.rows[cid]['path'])

    output=[]
    for cid,matched,hits,_,direct,relation,why,symbols,specific,related in sorted(collected,key=order)[:limit]:
        facts=view.rows[cid]['advisory']
        reviewed=independent_categorization(view.rows[cid])
        output.append(dict(**view.locate(cid),**({'independentCategorization':reviewed} if reviewed else {}),
            matched={key:sorted(value) for key,value in matched.items()},
            missingTerms=sorted(query_terms-hits),directCapabilityTerms=sorted(direct),responsibility=relation,
            responsibilityEvidence=why,subsystemMatch=specific,symbols=symbols[:limit],
            protocolTags=[tag for tag in facts.get('protocolTags',[])
                          if tags[cid][tag['name']] & capability_words][:limit],
            sharedProtocolTags=sorted(peers[cid])[:limit],
            fixtureContracts=[dict(fixture=contract['fixture'],gate=contract['gate'],scope=contract['scope'],
                                   matched=sorted(words)) for contract,words in related[:limit]],
            commands=[command for command in facts.get('commands',[]) if terms(command)&capability_words][:limit],
            apiLiterals=[route for route in facts.get('apiLiterals',[]) if terms(route)&capability_words][:limit],
            candidateConsumers=len(view.incoming[cid]),relatedCandidateGroups=len(view.group_membership[cid])))
    return view.result(query=query,terms=sorted(query_terms),capabilityTerms=sorted(capability_words),
        subsystemHints=sorted(anchored),intent=intent,matches=len(collected),
        directCandidates=sum(bool(item[4]) for item in collected),results=output,closure='UNPROVEN')


def written_dashboard_test_consumers(view,cid,limit):
    """Project a narrowly declared written consumer, not execution or test sensitivity."""
    from role_obligations import recorded_registration_roles, verified_qualification_traversal
    from snapshot import git
    producer=view.rows[cid]
    if not producer['path'].endswith('/dashboard-hydration-memory.js'):
        return []
    import json
    exact=getattr(view,'_file_use_entries',{})
    package=exact.get('package.json')
    if not package: return []
    targets={p:e.oid for p,e in exact.items() if e.kind=='blob' and e.mode in ('100644','100755')}
    traversal=verified_qualification_traversal(view.repo,targets,member='dashboard_hydration_registrations')
    roles=recorded_registration_roles(view)
    if not traversal or roles is None: return []
    scripts=json.loads(git(view.repo,'cat-file','blob',package.oid))['scripts']
    registered={(r['targetId'],r['targetRevision'],r['script'],r['ordinal']) for r in roles
                if r['kind']=='EXPLICIT_NPM_REGISTRATION' and r['runtime']=='node'}
    result=[]
    for link in traversal(scripts):
        oid,line,method=link['export']; target=view.rows.get(view.paths.get(link['path']))
        key=(target['id'],link['revision'],link['parent'],link['commandOrdinal']) if target else None
        if (producer['path'],producer['revision'])==(link['source'],oid) and target and target['revision']==link['revision'] and key in registered:
            result.append(dict(view.locate(target['id']),relationship='EXACT_WRITTEN_REGISTERED_TEST_CONSUMER',
                namespaceMember=method,exportLine=line,callLine=link['line'],registration=link['parent'],
                packageRevision=package.oid,executionEstablished=False,completeTestVitality=False))
    return result[:limit]


# Reviewed contiguous, classic script tags through both loaders, including
# the readiness-only initializer. Revisit before projecting another page.
_LOADER_PAGE = 'f856ccc2ee55264a8afb4d4d1e79489107fa5cba'
_BOOTSTRAP = 'js/script-loader.bootstrap.js'
_BOOTSTRAP_REVISION = '48bccfbb39cf0c4e4de7dcb8c7aee765a007e891'


def written_loader_routes(repo, entries):
    """Join the reviewed page's written order with the exact assembly and reader rules."""
    from manifest_observations import ENTRY_PAGE, inventory
    exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    if exact.get(ENTRY_PAGE)!=dict(mode='100644',oid=_LOADER_PAGE):
        return {}
    known,boot=inventory(repo,entries,exact,include_boot=True)
    return loader_routes(exact,known,boot)


def loader_routes(exact,known,boot):
    from cell_review import canonical,sha
    from manifest_observations import ENTRY_PAGE, ASSET_OWNER, READERS, REGULAR

    if (not known or not boot or boot['opaque'] or boot['assetOwners']
            or exact.get(ENTRY_PAGE)!=dict(mode='100644',oid=_LOADER_PAGE)
            or exact.get(_BOOTSTRAP)!=dict(mode='100644',oid=_BOOTSTRAP_REVISION)
            or any(boot['readers'].get(kind)!=path or exact.get(path)!=dict(mode='100644',oid=oid)
                   for kind,(path,oid) in READERS.items())):
        return {}
    ordered=boot['orderedDeclarations']
    # The page pin fixes the initial assembly boundary. A newly opaque first
    # part must not silently shift the ordinal origin to a later declaration.
    if not ordered or ordered[0]!='js/config/manifest/scripts.parts/00-core.js':
        return {}
    deps={ENTRY_PAGE,ASSET_OWNER,_BOOTSTRAP,*boot['dependencies'],*boot['readers'].values()}
    if any(exact.get(p,{}).get('mode') not in REGULAR for p in deps):
        return {}
    scope=sha(canonical([ordered,{p:exact[p] for p in sorted(deps)}]))
    routes={}
    positions=Counter()
    for owner in ordered:
        item=known.get(owner)
        kind=item['kind'] if item else 'script-chunk'
        assets=item['assets'] if item else boot['mixedScriptDeclarations'][owner]
        if not assets or kind not in READERS:
            return {}
        first=positions[kind]+1
        phases=Counter()
        for path in assets:
            positions[kind]+=1
            if path.startswith('https://'):
                phases['external']+=1
                continue
            if exact.get(path,{}).get('mode') not in REGULAR:
                return {}
            phase=('style' if kind=='stylesheet-catalog' else
                   'deferred' if '/scraper/' in path else 'critical')
            phases[phase]+=1
            positions[phase]+=1
            key=(path,exact[path]['oid'])
            if key in routes:
                return {}
            routes[key]=dict(role='local-target',assemblySha256=scope,owner=owner,
                ownerRevision=exact[owner]['oid'],reader=READERS[kind][0],
                manifestOrdinal=positions[kind],localhostBucket=phase,
                localBucketOrdinal=positions[phase],earlierDirectOrdinal=boot['earlyScripts'].get(path),
                scope='WRITTEN_LOADER_ROUTE_ONLY')
        key=(owner,exact[owner]['oid'])
        if key in routes:
            return {}
        routes[key]=dict(role='declaration',assemblySha256=scope,reader=READERS[kind][0],
                         firstOrdinal=first,lastOrdinal=positions[kind],localhostCounts=dict(phases),
                         scope='WRITTEN_LOADER_ROUTE_ONLY')
    return routes


_CONTEXT_INVENTORY = ('tools/fixtures/context_inventory.py','6fa4d0d18b105cb36b561d4b141aba2de305edd1')
_HYGIENE = _PATH_PRESENCE_READERS[0][:2]


def advisory_use_indexes(repo, entries, engineering, verified_receipts):
    from manifest_observations import manifest_vm_file_uses
    from runtime_python_trace import verified_test_links
    return (('nativeManifestVmUse',manifest_vm_file_uses(engineering)),
            ('writtenPathPresenceUses',written_path_presence_uses(repo,entries)),
            ('writtenLoaderRoute',written_loader_routes(repo,entries)),
            ('writtenDocumentChecks',written_document_checks(repo,entries)),
            ('pythonTestLinks',verified_test_links(repo,entries,verified_receipts)))


def written_document_checks(repo, entries):
    """Conditional wildcard content filters and path-only discovery are different roles."""
    from role_obligations import verified_qualification_traversal
    objects={e.path:e.oid for e in entries if e.mode in ('100644','100755')}
    docs=[path for path in objects if path.lower().endswith('.md')]
    if not docs:
        return {}
    guard,guard_oid=_HYGIENE
    owner,oid=_CONTEXT_INVENTORY
    classify=(verified_qualification_traversal(repo,objects,member='classify',owner=owner)
              if objects.get(owner)==oid else None)
    uses={}
    for path in docs:
        checks=[]
        if objects.get(guard)==guard_oid:
            checks.append(dict(reader=guard,readerRevision=guard_oid,
                scope='WRITTEN_MARKDOWN_CONTENT_FILTER',check='absolute-machine-path',
                inputs=['working-copy-if-present','index-if-staged-ACMR'],
                executionEstablished=False))
        if classify and (category:=classify(path)):
            checks.append(dict(reader=owner,readerRevision=oid,
                scope='WRITTEN_ENGINEERING_PATH_CLASSIFICATION',category=category,
                contentReadEstablished=False,executionEstablished=False))
        if checks:
            uses[path,objects[path]]=checks
    return uses
