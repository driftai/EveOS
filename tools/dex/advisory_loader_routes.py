"""Finite reviewed written-loader authority. No runtime execution or assessment credit."""
from collections import Counter

# Reviewed contiguous, classic script tags through both loaders, including
# the readiness-only initializer. Revisit before projecting another page.
_LOADER_PAGE = 'f856ccc2ee55264a8afb4d4d1e79489107fa5cba'
# Exact reviewed successor at 2f9b6c369000c19bd03f81e2bb6290182bf30235.
# The sole page byte change is the version token on line 429 of the
# 12-existing-features.js registration (d85d35f2bcfe -> b978ee655741).
# This is a finite new authority, not permission to normalize unknown pages.
_LOADER_PAGE_SUCCESSOR = '4529973b709f199081f0578f3505f103674644a3'
_LOADER_SUCCESSOR_PART = 'js/config/manifest/scripts.parts/12-existing-features.js'
_LOADER_SUCCESSOR_PART_REVISION = 'b8294344d4aac3fb2528f655d46cc7f5fd5516fd'
_BOOTSTRAP = 'js/script-loader.bootstrap.js'
_BOOTSTRAP_REVISION = '48bccfbb39cf0c4e4de7dcb8c7aee765a007e891'



# Exact combined Library parser and Nexus runtime successor; no token normalization.
_RUNTIME_BATCH_PAGE_PINS = {
    'EveOS.html':'b21ba8bab010a235bb9f5a37b31964a37893a033',
    # Preserve the exact pre-A8 Queue View declaration in both A2 and A7.
    'js/config/manifest/scripts.parts/03-feature-modules.js':'9d1d7709af822a9341c741f6e0fe2d7084e648ec',
    'js/config/manifest/scripts.parts/05-library-feature.js':'682b9e031f23d5fe52bf9593ff3a19e9581ae855',
    'js/config/manifest/scripts.parts/06-library-stats.js':'f1feea87dfaeab3283c0d6a9a25f449b56fba660',
    'js/config/manifest/scripts.parts/08-modal-logic.js':'67795e9644dbeba2f4a2337ef02fa96a88247638',
    'js/config/manifest/scripts.parts/11-scraper.features.js':'ec5bf7cf817c9aa3e3ae31ee4939f049959c426d',
    'js/config/manifest/scripts.parts/12-existing-features.js':'a5c48c31f5f0811abb3c2f9b03c41df94fe7522d',
}

# A7 stamps only the initializer reference and its declaring chunk.
# Keep the complete A2/A7 page-part tuples distinct, including the old chunk.
_INITIALIZER_BATCH_PAGE_PINS = {**_RUNTIME_BATCH_PAGE_PINS,
    'EveOS.html':'b163e420a1060ffb83d4013791a9044faab586d3',
    'js/config/manifest/scripts.parts/11-scraper.features.js':'bfd7b815596ab70cd471a1296e621c2318c7dcb2',
}

# A8 removes only the late Queue View declaration and stamps part 03.
# The earlier direct owner remains; the written route population decreases by one.
_BOOT_OWNER_BATCH_PAGE_PINS = {**_INITIALIZER_BATCH_PAGE_PINS,
    'EveOS.html':'4d048f904c4df49c697a4ffe80cd3722ba8735b9',
    'js/config/manifest/scripts.parts/03-feature-modules.js':'935accaadd4a39125402ceacc3844603f9e6051a',
}

LOADER_ROUTE_EVALUATOR = 'tools/dex/advisory_loader_routes.py'


def reviewed_page_pins(exact):
    """One finite page/companion authority for routes and current guide claims."""
    from manifest_observations import ENTRY_PAGE
    for pins in ({ENTRY_PAGE:_LOADER_PAGE},
                 {ENTRY_PAGE:_LOADER_PAGE_SUCCESSOR,_LOADER_SUCCESSOR_PART:_LOADER_SUCCESSOR_PART_REVISION},
                 _RUNTIME_BATCH_PAGE_PINS, _INITIALIZER_BATCH_PAGE_PINS, _BOOT_OWNER_BATCH_PAGE_PINS):
        if all(exact.get(p)==dict(mode='100644',oid=oid) for p,oid in pins.items()):
            return pins
    return None


def _reviewed_loader_page(exact):
    return reviewed_page_pins(exact) is not None


def written_loader_routes(repo, entries):
    """Join the reviewed page's written order with the exact assembly and reader rules."""
    from manifest_observations import ENTRY_PAGE, inventory
    exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    if not _reviewed_loader_page(exact):
        return {}
    known,boot=inventory(repo,entries,exact,include_boot=True)
    return loader_routes(exact,known,boot)


def loader_routes(exact,known,boot):
    from cell_review import canonical,sha
    from manifest_observations import ENTRY_PAGE, ASSET_OWNER, READERS, REGULAR

    if (not known or not boot or boot['opaque'] or boot['assetOwners']
            or not _reviewed_loader_page(exact)
            or exact.get(_BOOTSTRAP)!=dict(mode='100644',oid=_BOOTSTRAP_REVISION)
            or any(boot['readers'].get(kind)!=path or exact.get(path)!=dict(mode='100644',oid=oid)
                   for kind,(path,oid) in READERS.items())):
        return {}
    ordered=boot['orderedDeclarations']
    # The page pin fixes the initial assembly boundary. A newly opaque first
    # part must not silently shift the ordinal origin to a later declaration.
    if not ordered or ordered[0]!='js/config/manifest/scripts.parts/00-core.js':
        return {}
    page_parts=set(reviewed_page_pins(exact))-{ENTRY_PAGE}
    if not page_parts<=set(ordered) or not page_parts<=set(boot['dependencies']):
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


def guide_contexts(source, path, known, lines):
    """Reuse written loader routes; never infer an executed or redundant route."""
    if known['kind']!='script-chunk' or not hasattr(source,'asset_inventory'):
        return {}
    if not hasattr(source,'_boot_guide_routes'):
        source.verify_policy(LOADER_ROUTE_EVALUATOR)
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
