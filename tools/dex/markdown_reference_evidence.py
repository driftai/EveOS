"""Observe local rendered links without following URLs or accepting remote requests."""

from collections import Counter
from pathlib import Path, PurePosixPath
import posixpath
from urllib.parse import unquote, urlsplit

from documentation_observations import CAP, UNIT
from markdown_renderer import INVALID_ESCAPE, checked_reference
from snapshot import blob_prefixes

RENDER_CAP = 8 * 1024 * 1024
REGULAR = ('100644','100755')


def repository_target(source, href):
    if INVALID_ESCAPE.search(href) or any(ord(char)<32 for char in href):
        return None
    try:
        url = urlsplit(href)
        if url.scheme or url.netloc or href.startswith('//'):
            return None
        parts = [unquote(part,encoding='utf-8',errors='strict') for part in url.path.split('/')]
    except (ValueError,UnicodeError):
        return None
    if any('/' in part or '\\' in part or any(ord(char)<32 for char in part) for part in parts):
        return None
    literal = '/'.join(parts)
    if not literal and url.fragment:
        return source,url.fragment
    if not PurePosixPath(literal).suffix or literal.endswith('/'):
        return None
    base = '' if literal.startswith('/') else posixpath.dirname(source)
    destination = posixpath.normpath(posixpath.join(base,literal.lstrip('/')))
    if destination=='..' or destination.startswith('../'):
        return None
    return destination,url.fragment


def compare(repo, paths, text, documents, report, render):
    entries = [entry for entry in paths.values() if entry.mode in REGULAR
               and PurePosixPath(entry.path).suffix.lower()=='.md']
    remaining = RENDER_CAP
    prioritized = {entry.path for entry in documents}
    chosen = []
    for entry in sorted(entries,key=lambda row:(row.path not in prioritized,row.path)):
        if entry.size is None or entry.size>min(CAP,remaining):
            continue
        chosen.append(entry)
        remaining -= entry.size
    missing = [entry for entry in chosen if entry.oid not in text]
    if missing:
        text.update(blob_prefixes(repo,missing,limit=CAP,prefix_lines=None))
    bodies = {entry.path:'\n'.join(lines) for entry in chosen
              if (lines:=text.get(entry.oid,(None,))[0]) is not None}
    if not bodies:
        return dict(documents=0,documentsOutsideScope=len(entries),results={},renderedLinks={})
    anchors,hrefs,identity = render(bodies)
    native_fragments, rendered = Counter(),Counter()
    for document in documents:
        path = document.path
        row = report.get(path,dict(unit=UNIT,revision=document.oid,links=[]))
        for link in row['links']:
            if 'fragment' in link:
                label = checked_reference(link['fragment'],link['destination'],anchors)
                link['referenceFragmentStatus'] = label
                native_fragments[label]+=1
        links = []
        for ordinal,href in enumerate(hrefs.get(path,()),1):
            target = repository_target(path,href)
            if target is None:
                continue
            destination,fragment = target
            entry = paths.get(destination)
            valid = entry is not None and entry.mode in REGULAR
            result = 'PASS' if valid else 'UNASSESSED' if entry else 'FAIL'
            link = dict(ordinal=ordinal,declared=href,destination=destination,result=result,
                        targetRevision=entry.oid if entry else None)
            if fragment:
                link.update(fragment=fragment,fragmentStatus=checked_reference(fragment,destination,anchors))
            links.append(link)
            rendered[result]+=1
        if links:
            row['referenceLinks'] = links
            report[path] = row
    return dict(identity,documents=len(bodies),documentsOutsideScope=len(entries)-len(bodies),
                results=dict(native_fragments),renderedLinks=dict(rendered))


BOOT_GUIDE = 'docs/DEVELOPMENT.md'
BOOT_GUIDE_REVISION = 'b80e219e0ce63798e1b88e354ef306cf987c9434'
BOOT_GUIDE_EVALUATOR = 'tools/dex/markdown_reference_evidence.py'
BOOT_GUIDE_MARKDOWN = 'tools/dex/markdown_fragments.py'
BOOT_GUIDE_PINS = {
    'EveOS.html':'f856ccc2ee55264a8afb4d4d1e79489107fa5cba',
    'js/config/manifest.js':'2a294956cae623fa256e39271af001d1a6e63dff',
    'js/config/manifest/scripts.js':'dc8fc1bbae51dbab486a7684904ee972e70249f6',
    'js/config/manifest/styles.js':'c79880ec7664a0adbd60dcdb6889b6fb8691b891',
    'js/script-loader.js':'3adba367c01f013853812550d253dac127a8b62a',
    'js/style-loader.js':'6575d8c3a0b95f63414033f1ffcc1284a32f2a9b',
}
BOOT_GUIDE_MEMBER = {
    'js/script-loader.js':'js/config/manifest/scripts.js',
    'js/style-loader.js':'js/config/manifest/styles.js',
}
BOOT_GUIDE_SHARED = ('EveOS.html','js/config/manifest.js')
BOOT_GUIDE_CLAIM = (
    '6. Load order updates:',
    '   - `js/config/manifest.js` now loads split modules before their orchestrators.',
)


def unique_visible_claim(lines, claim):
    """Return one contiguous written claim, without inferring omissions or paraphrases."""
    from markdown_fragments import document_lines
    if not isinstance(claim,tuple) or not 1<=len(claim)<=16:
        return ()
    visible=dict(document_lines(lines))
    matches=[tuple(range(i,i+len(claim))) for i,line in visible.items()
             if line==claim[0] and tuple(visible.get(i+j) for j in range(len(claim)))==claim]
    return matches[0] if len(matches)==1 else ()


def boot_guide_claims(lines):
    return unique_visible_claim(lines,BOOT_GUIDE_CLAIM)


def boot_guide_witness(source, reader):
    """Bind one shared written claim set; never close Documentation Vitality."""
    from cell_review import canonical, sha
    from snapshot import git

    if source is None or reader not in BOOT_GUIDE_MEMBER:
        return None
    exact=source.exact
    membership=(reader,BOOT_GUIDE_MEMBER[reader])
    if (not all(exact.get(p)==dict(mode='100644',oid=BOOT_GUIDE_PINS[p]) for p in (*BOOT_GUIDE_SHARED,*membership))
            or not {BOOT_GUIDE,BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN}<=exact.keys()
            or exact[BOOT_GUIDE]!=dict(mode='100644',oid=BOOT_GUIDE_REVISION)):
        return None
    if not hasattr(source,'_boot_guide_claims'):
        source.verify_policy(BOOT_GUIDE_EVALUATOR)
        source.verify_policy(BOOT_GUIDE_MARKDOWN)
        repo,oid=source.arguments[0],exact[BOOT_GUIDE]['oid']
        if int(git(repo,'cat-file','-s',oid))>CAP:
            return None
        try:
            raw=git(repo,'cat-file','blob',oid).decode('utf-8')
        except UnicodeDecodeError:
            return None
        source._boot_guide_claims=boot_guide_claims(raw.splitlines())
    claims=source._boot_guide_claims
    if not claims:
        return None
    shared={p:exact[p] for p in (BOOT_GUIDE,*BOOT_GUIDE_SHARED)}
    local={p:exact[p] for p in membership}
    inputs={**shared,**local,**{p:exact[p] for p in (BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN)}}
    identity=sha(canonical(dict(claim=BOOT_GUIDE_CLAIM,lines=claims,inputs=shared)))
    return dict(scope='WRITTEN_BOOT_RESPONSIBILITIES_ONLY',wholeClauseCarried=False,
                claimSha256=identity,membershipSha256=sha(canonical(dict(claim=identity,inputs=local))),
                guide=BOOT_GUIDE,guideRevision=exact[BOOT_GUIDE]['oid'],lines=list(claims),inputs=inputs)


CURRENT_BOOT_GUIDE_REVISION = 'a2207df9b16d59bd51556611591e1f1612d64d4f'
CURRENT_BOOT_GUIDE_CLAIM = (
    '6. Load order updates:',
    '   - `EveOS.html` registers the split script parts in page order. `js/config/manifest/scripts.js` assembles those chunks, and `js/config/manifest.js` publishes the script and style lists.',
    '   - `js/script-loader.js` schedules the scripts, including deferred work where applicable. `js/style-loader.js` loads the styles separately. Published list order is not proof of runtime execution order.',
)


BOOT_GUIDE_ROUTE_EVALUATOR = 'tools/dex/advisory_search.py'
BOOT_CONTEXT_CLAIMS = {
    'local-scraper-deferral': '   - In local bootstrap contexts (`file:`, `localhost`, and `127.0.0.1`), the script loader defers references containing `/scraper/`. Critical startup does not establish scraper readiness; validate scraper-dependent behavior after deferred initialization and the applicable fallback handoff.',
    'earlier-audioflix-registration': '   - Some AudioFlix modules have earlier direct page registrations and later manifest registrations. Preserve both routes and their readiness guards unless a separately qualified change shows the required behavior is unchanged. Repeated-evaluation protection does not prove either route is redundant.',
}


def guide_contexts(source, path, known, lines):
    """Reuse written loader routes; never infer an executed or redundant route."""
    if known['kind']!='script-chunk' or not hasattr(source,'asset_inventory'):
        return {}
    from advisory_search import loader_routes
    if not hasattr(source,'_boot_guide_routes'):
        source.verify_policy(BOOT_GUIDE_ROUTE_EVALUATOR)
        source._boot_guide_routes=loader_routes(source.exact,*source.asset_inventory)
    routes=source._boot_guide_routes
    exact=source.exact
    owner=routes.get((path,exact[path]['oid']))
    if not owner:
        return {}
    targets={asset for asset in known['assets'] if asset in exact}
    values={asset:routes.get((asset,exact[asset]['oid']),{}) for asset in targets}
    scoped={
        'local-scraper-deferral':sorted(asset for asset,row in values.items()
            if row.get('owner')==path and row.get('localhostBucket')=='deferred'),
        'earlier-audioflix-registration':sorted(asset for asset,row in values.items()
            if row.get('owner')==path and row.get('earlierDirectOrdinal') is not None
            and asset.startswith('js/modules/features/audioflix/')),
    }
    return {key:dict(lines=list(lines[key]),targets=targets,assemblySha256=owner['assemblySha256'])
            for key,targets in scoped.items() if targets and lines.get(key)}


def current_boot_guide_witness(source, path, known, reader):
    """Bind a current shared document role to one exact declared member, not a denominator."""
    from cell_review import canonical, sha
    from snapshot import git

    if source is None or reader not in BOOT_GUIDE_MEMBER:
        return None
    kind_by_reader={'js/script-loader.js':'script-chunk','js/style-loader.js':'stylesheet-catalog'}
    if known['kind']!=kind_by_reader[reader]:
        return None
    exact=source.exact
    evaluator={BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN}
    if (any(exact.get(p)!=dict(mode='100644',oid=oid) for p,oid in BOOT_GUIDE_PINS.items())
            or exact.get(BOOT_GUIDE)!=dict(mode='100644',oid=CURRENT_BOOT_GUIDE_REVISION)
            or not {path,*evaluator}<=exact.keys()
            or exact[path]['mode']!='100644'):
        return None
    if not hasattr(source,'_current_boot_guide_claims'):
        for policy in sorted(evaluator):
            source.verify_policy(policy)
        repo=source.arguments[0]
        if int(git(repo,'cat-file','-s',CURRENT_BOOT_GUIDE_REVISION))>CAP:
            return None
        try:
            raw=git(repo,'cat-file','blob',CURRENT_BOOT_GUIDE_REVISION).decode('utf-8')
        except UnicodeDecodeError:
            return None
        body=raw.splitlines()
        source._current_boot_guide_claims=unique_visible_claim(body,CURRENT_BOOT_GUIDE_CLAIM)
        source._current_boot_context_claims={key:unique_visible_claim(body,(claim,))
                                             for key,claim in BOOT_CONTEXT_CLAIMS.items()}
    lines=source._current_boot_guide_claims
    if not lines:
        return None
    shared={p:exact[p] for p in (BOOT_GUIDE,*BOOT_GUIDE_PINS)}
    claim=sha(canonical(dict(claim=CURRENT_BOOT_GUIDE_CLAIM,lines=lines,inputs=shared)))
    member=dict(path=path,source=exact[path],kind=known['kind'],reader=reader)
    contexts=guide_contexts(source,path,known,source._current_boot_context_claims)
    membership=dict(claim=claim,member=member)
    if contexts:
        from advisory_search import _BOOTSTRAP
        evaluator.update((BOOT_GUIDE_ROUTE_EVALUATOR,_BOOTSTRAP))
        membership['contexts']=contexts
    return dict(scope='CURRENT_WRITTEN_BOOT_ROLE_ONLY',guide=BOOT_GUIDE,guideRevision=CURRENT_BOOT_GUIDE_REVISION,
        lines=list(lines),claimSha256=claim,membershipSha256=sha(canonical(membership)),
        member=member,inputs={**shared,path:exact[path],**{p:exact[p] for p in evaluator}},
        **({'contexts':contexts} if contexts else {}),wholeClauseCarried=False,runtimeExecutionEstablished=False)


def attach_boot_guide(source, reader, result, *, path, known):
    if current:=current_boot_guide_witness(source,path,known,reader):
        result['dependencies']=sorted(set(result['dependencies'])|current['inputs'].keys())
        result['measurement']['currentWrittenBootGuide']=current
        result['observations']['documented-shared-boot-role']=dict(result='PASS',
            reason='The current guide accurately describes this exact declaration kind and its registered assembly and loader. Other documents, exceptions and runtime remain separate.')

    if guide:=boot_guide_witness(source,reader):
        result['dependencies']=sorted(set(result['dependencies'])|guide['inputs'].keys())
        result['measurement']['writtenBootGuide']=guide
        result['observations']['written-boot-guide-responsibility']=dict(
            result='FAIL',reason='The exact guide assigns loading to the list-publishing manifest. The dedicated loaders own requests. This is one shared, bounded role mismatch, not whole documentation adequacy or runtime.')


def classify_boot_guide_continuity(path, prior, current, scope, exact, history):
    """Compare technical premises only, not producer or independent assessment authority."""
    from cell_review_policy import verified_presence_events

    prior_inputs=prior.get('inputs',{})
    dependencies=scope['dependencies']
    required={path,*prior_inputs}
    bound=bool(prior.get('membershipSha256') and required<=dependencies.keys()
               and all(dependencies[p]==obj for p,obj in prior_inputs.items()))
    changed=sorted(p for p in required if dependencies.get(p)!=exact.get(p)) if bound else []
    current_role=prior.get('scope')=='CURRENT_WRITTEN_BOOT_ROLE_ONLY'
    if current_role:
        from manifest_observations import POLICY
        required.add(POLICY)
        bound=bound and POLICY in dependencies
        changed=sorted(p for p in required if dependencies.get(p)!=exact.get(p)) if bound else []
    premise_dependencies={p:dependencies[p] for p in required} if bound and current_role else dependencies
    interrupted=verified_presence_events(premise_dependencies,history) if bound else []
    if not bound or changed or prior!=current:
        state='BOOT_WRITTEN_PREMISES_RECHECK_REQUIRED'
    elif interrupted:
        state='BOOT_PRESENCE_RECHECK_REQUIRED'
    else:
        state='BOOT_PREMISES_RECONFIRMED' if history is not None else 'BOOT_ENDPOINT_ONLY'
    return dict(state=state,changedClaimDependencies=changed,verifiedPresenceEvents=interrupted,
                historySupplied=history is not None,wholeAssessmentCarried=False,outcomeEvidenceCarried=False)


def boot_comparison_owner(repo, entries, exact):
    """Use the installed reader and native current inventory once per cohort comparison."""
    from types import SimpleNamespace
    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator
    from manifest_observations import POLICY, asset_reader_boundary, inventory

    def compare_at(path, prior, scope, history):
        current=None
        try:
            if (scope['dependencies'].get(POLICY)==exact.get(POLICY)
                    and scope['dependencies'].get(BOOT_GUIDE_EVALUATOR)==exact.get(BOOT_GUIDE_EVALUATOR)):
                if not hasattr(source,'asset_inventory'):
                    require_evaluator(repo,exact,POLICY)
                    source.asset_inventory=inventory(repo,entries,exact,include_boot=True)
                known,boot=source.asset_inventory
                if path in known and boot:
                    reader,_,boundary=asset_reader_boundary(known[path],boot)
                    if boundary:
                        current=(current_boot_guide_witness(source,path,known[path],reader)
                                 if prior.get('scope')=='CURRENT_WRITTEN_BOOT_ROLE_ONLY'
                                 else boot_guide_witness(source,reader))
        except PopulationEvaluatorUnavailable:
            pass
        return classify_boot_guide_continuity(path,prior,current,scope,exact,history)

    source=SimpleNamespace(exact=exact,arguments=(repo,),
                           verify_policy=lambda name:require_evaluator(repo,exact,name))
    return compare_at

_QUALIFICATION_BASELINE = 'docs/EVEOS-QUALIFICATION-ENGINE-V2.md'
_QUALIFICATION_CURRENT = 'docs/EVEOS-QUALIFICATION-ENGINE-V3.md'
_QUALIFICATION_MANIFEST = 'tools/qualification/eveos_qualification_manifest.v3.json'
_QUALIFICATION_PINS = {
    _QUALIFICATION_BASELINE:'026d6fd46833709b3f4d3e4bdcf026caeeee619a',
    _QUALIFICATION_CURRENT:'8d3ebd98095fd695b9021ccbc4435c97b42dd2c9',
    'package.json':'4cc799efa0417f397c0f2de78fdb6560e09a9ce5',
    'tools/Nexus-Browser/package.json':'40e42cd3bb01bc4accc1fa4a7eae2971c5e4e450',
    'tools/qualification/eveos_timed_qualification.py':'76ec7375fd523ec8cab2cb5060a501b59a389416',
    'tools/qualification/eveos_qualification_manifest.py':'7cfad8d09fac469b646b359cfc13f0c9ce8e9960',
    _QUALIFICATION_MANIFEST:'24a8e53d5d029cb4a65776f19b34668a447b96e2',
}
_QUALIFICATION_HANDOFF = (
    '> Superseded for release execution by [Qualification Engine v3](EVEOS-QUALIFICATION-ENGINE-V3.md).',
    '> This document remains the v2 baseline and AudioFlix optimization record.',
)
_QUALIFICATION_NEXUS = (
    'Nexus no longer appends a hidden full release to its focused profile. Run `npm run verify` when',
    'release evidence is required.',
)

_QUALIFICATION_LEGACY = (
    '`npm run verify:legacy` preserves the former sequential command as a rollback/comparison oracle.',
    'It is not part of a normal v3 release run. Manifest validation compares its ordered top-level',
)


def qualification_history_subjects(path, source, observation):
    """Bound historical role and current successor separately; do not infer removal."""
    from cohort_populations import PopulationEvaluatorUnavailable
    from snapshot import git

    if path not in (_QUALIFICATION_BASELINE,_QUALIFICATION_MANIFEST) or not hasattr(source,'exact'):
        return {},()
    history=path==_QUALIFICATION_BASELINE
    pins={name:oid for name,oid in _QUALIFICATION_PINS.items()
          if history or name not in (_QUALIFICATION_BASELINE,'tools/Nexus-Browser/package.json')}
    from markdown_npm_evidence import GUIDE, MANIFEST_OWNER, PINS, PROFILE_POLICY, STRICT_PROFILE_MANIFEST_OWNER
    strict = not history and source.exact.get(MANIFEST_OWNER)==dict(mode='100644',oid=STRICT_PROFILE_MANIFEST_OWNER)
    if strict:
        pins.update({GUIDE:PINS[GUIDE],MANIFEST_OWNER:STRICT_PROFILE_MANIFEST_OWNER})
    if not all(source.exact.get(name)==dict(mode='100644',oid=oid) for name,oid in pins.items()):
        return {},()
    policies=(BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN,*((PROFILE_POLICY,) if strict else ()))
    try:
        for name in policies:
            source.verify_policy(name)
    except PopulationEvaluatorUnavailable:
        return {},()
    repo=source.arguments[0]
    markers=((path,_QUALIFICATION_HANDOFF),(_QUALIFICATION_CURRENT,_QUALIFICATION_NEXUS)) if history else (
        (_QUALIFICATION_CURRENT,_QUALIFICATION_LEGACY),)
    for name,claim in markers:
        raw=git(repo,'cat-file','blob',pins[name])
        if len(raw)>CAP or not unique_visible_claim(raw.decode('utf-8').splitlines(),claim):
            return {},()
    if not history:
        return {
            'legacy-parity-oracle-retained':('tools/qualification/eveos_qualification_manifest.py',
                'Distinguish current parity input obligations from legacy release execution.',
                observation('PASS','The retained verify:legacy script is read for ordered manifest parity. The registered current release gate script graph does not call that alias.')),
            'legacy-actual-use-and-retirement':('package.json',
                'Establish independent rollback use, equivalence obligations, and safe retirement.',
                observation('UNKNOWN','Parsing the retained alias establishes a maintained input, not live rollback execution or permission to remove it.')),
        },(*sorted(pins),*policies)
    return {
        'explicit-release-authority-handoff':(_QUALIFICATION_CURRENT,
            'Distinguish the exact written release successor from the superseded release instructions.',
            observation('PASS','v2 names v3 as its release successor. The pinned CLI plans the Nexus profile separately from release; the old final verify instruction is historical.')),
        'declared-historical-purpose':(path,
            'Check the stated reason to retain the previous release documentation.',
            observation('PASS','v2 retains a baseline and AudioFlix optimization record. This establishes a written historical role, not continued operational authority or retention necessity.')),
        'complete-supersession-unmeasured':(path,
            'Review any remaining supported old workflows and the evidence retention requirement.',
            observation('UNKNOWN','The named release handoff does not establish every historical or current responsibility.')),
    },(*sorted(pins),*policies)

def markdown_consumer_roles(repo, commit, target, parser, limit):
    from collections import defaultdict
    from cell_review import sha as sha_bytes
    from invalidation import markdown_consumers
    from js_measurement import verified_flow_parser, markdown_flow_roles
    from snapshot import git, snapshot
    parser=verified_flow_parser(parser); commit,tree,entries=snapshot(repo,commit)
    exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    regular={e.path for e in entries if e.kind=='blob' and e.mode in REGULAR}
    if target not in regular or PurePosixPath(target).suffix.lower()!='.md':
        return dict(state='NOT_A_TRACKED_MARKDOWN_TARGET',observations=[])
    evaluators=('tools/dex/invalidation.py','tools/dex/markdown_reference_evidence.py',
                'tools/dex/js_measurement.py','tools/dex/flow_sensor.cjs')
    if missing:=sorted(set(evaluators)-regular):
        return dict(state='EVALUATOR_UNAVAILABLE',commit=commit,tree=tree,target=target,
                    unavailableEvaluators=missing,observations=[],wholeAssessmentCarried=False)
    state=dict(commit=commit,tree=tree,target=target,targetObject=exact[target],
               evaluators={p:exact[p] for p in evaluators},parserSha256=sha_bytes(parser.read_bytes()),
               positionUnit='GIT_LF_LINE_AND_ZERO_BASED_UTF16_COLUMNS',wholeAssessmentCarried=False,
               limits='Parser comment positions only. Tool directives, material reads, dynamic paths and execution are not assessed.')
    for name in evaluators:
        actual=(Path(__file__).resolve().parents[2]/name).read_bytes()
        if actual.replace(b'\r\n',b'\n')!=git(repo,'cat-file','blob',exact[name]['oid']).replace(b'\r\n',b'\n'):
            return dict(state,state='EVALUATOR_MISMATCH',observations=[])
    groups=defaultdict(list); total=0
    def collect(path,line,start,end,text):
        nonlocal total
        total+=1
        if total<=limit:
            utf16=lambda n:len(text[:n].encode('utf-16-le'))//2
            groups[path].append((line,utf16(start),utf16(end)))
    candidates=markdown_consumers(repo,commit,target,exact,occurrence=collect)
    prepared=markdown_flow_roles(repo,entries,groups,parser)
    return dict(state,state='ADVISORY_ONLY',candidateSources=candidates,occurrences=total,omitted=max(0,total-limit),
                observations=[dict(source=p,sourceObject=exact[p],range=span,classification=role)
                              for p,spans,roles in prepared for span,role in zip(spans,roles,strict=True)])
