"""Maintained test bodies; discovery remains in the original registered test classes."""

def test_exact_successor_restores_routes_without_expanding_authority(self):
    from types import SimpleNamespace
    from unittest.mock import patch
    from advisory_search import (written_loader_routes, loader_routes,
        _LOADER_PAGE, _LOADER_PAGE_SUCCESSOR, _LOADER_SUCCESSOR_PART,
        _LOADER_SUCCESSOR_PART_REVISION, _BOOTSTRAP, _BOOTSTRAP_REVISION)
    from manifest_observations import ENTRY_PAGE, ASSET_OWNER, READERS

    core='js/config/manifest/scripts.parts/00-core.js'
    part=_LOADER_SUCCESSOR_PART
    stats='js/config/manifest/scripts.parts/06-library-stats.js'
    targets=['js/fixture-core.js','js/fixture-stats.js','js/fixture-part.js']
    owners=[core,stats,part]
    def obj(oid):return dict(mode='100644',oid=oid)
    exact={p:obj('%040x'%i) for i,p in enumerate([ASSET_OWNER,*owners,*targets],1)}
    exact.update({ENTRY_PAGE:obj(_LOADER_PAGE_SUCCESSOR),
                  part:obj(_LOADER_SUCCESSOR_PART_REVISION),
                  _BOOTSTRAP:obj(_BOOTSTRAP_REVISION)})
    exact.update({p:obj(oid) for p,oid in READERS.values()})
    known={p:dict(kind='script-chunk',assets=[target]) for p,target in zip(owners,targets)}
    boot=dict(opaque=[],assetOwners={},orderedDeclarations=owners,
              dependencies=owners,readers={k:p for k,(p,_) in READERS.items()},
              mixedScriptDeclarations={},earlyScripts={})
    def replay(objects,population=boot,*,called=True):
        entries=[SimpleNamespace(path=p,**record) for p,record in objects.items()]
        with patch('manifest_observations.inventory',return_value=(known,population)) as inventory:
            routes=written_loader_routes(None,entries)
            self.assertEqual(inventory.called,called)
        self.assertEqual(routes,loader_routes(objects,known,population))
        return routes

    new=replay(exact)
    self.assertEqual(len(new),6)
    self.assertEqual(new[(targets[1],exact[targets[1]]['oid'])]['manifestOrdinal'],2)
    self.assertEqual(new[(stats,exact[stats]['oid'])]['firstOrdinal'],2)
    old_exact={**exact,ENTRY_PAGE:obj(_LOADER_PAGE)}
    old=replay(old_exact)
    self.assertEqual(old.keys(),new.keys())
    self.assertNotEqual(old[(stats,exact[stats]['oid'])]['assemblySha256'],
                        new[(stats,exact[stats]['oid'])]['assemblySha256'])
    for key in old:
        self.assertEqual({k:v for k,v in old[key].items() if k!='assemblySha256'},
                         {k:v for k,v in new[key].items() if k!='assemblySha256'})
    # Any new page (including token-only drift), wrong mode, or substituted
    # successor chunk is refused before parsing; do not normalize unknown pages.
    for key,record in ((ENTRY_PAGE,obj('a'*40)),
                       (ENTRY_PAGE,dict(mode='100755',oid=_LOADER_PAGE_SUCCESSOR)),
                       (part,obj('b'*40)),
                       (part,dict(mode='100755',oid=_LOADER_SUCCESSOR_PART_REVISION))):
        with self.subTest(key=key,record=record):
            self.assertEqual(replay({**exact,key:record},called=False),{})
    missing=dict(exact);missing.pop(part)
    self.assertEqual(replay(missing,called=False),{})
    # Keep the existing reader, bootstrap, opaque, multiplicity, first
    # declaration, and regular-file dependency constraints intact.
    for key in (_BOOTSTRAP,*(p for p,_ in READERS.values())):
        self.assertEqual(replay({**exact,key:obj('c'*40)}),{})
    self.assertEqual(replay(exact,{**boot,'opaque':['inline-script']}),{})
    self.assertEqual(replay(exact,{**boot,'assetOwners':{targets[0]:owners[:2]}}),{})
    self.assertEqual(replay(exact,{**boot,'orderedDeclarations':owners[1:]}),{})
    self.assertEqual(replay(exact,{**boot,'orderedDeclarations':owners[:-1]}),{})
    self.assertEqual(replay(exact,{**boot,'dependencies':owners[:-1]}),{})
    self.assertEqual(replay({**exact,ASSET_OWNER:dict(mode='120000',oid=exact[ASSET_OWNER]['oid'])}),{})
    # A regular non-pin assembly dependency still changes the exact scope;
    # the route contract has never claimed an unchanged assembly verdict.
    changed=replay({**exact,core:obj('d'*40)})
    self.assertNotEqual(changed[(stats,exact[stats]['oid'])]['assemblySha256'],
                        new[(stats,exact[stats]['oid'])]['assemblySha256'])


def test_parser_successor_binds_every_changed_chunk(self):
    from advisory_loader_routes import _RUNTIME_BATCH_PAGE_PINS, reviewed_page_pins, loader_routes
    from advisory_loader_routes import _BOOTSTRAP, _BOOTSTRAP_REVISION
    from manifest_observations import ENTRY_PAGE, ASSET_OWNER, READERS
    def obj(oid): return dict(mode='100644',oid=oid)
    core='js/config/manifest/scripts.parts/00-core.js'
    owners=[core,*[p for p in _RUNTIME_BATCH_PAGE_PINS if p!=ENTRY_PAGE]]
    targets=['js/parser-fixture-%d.js'%i for i in range(len(owners))]
    exact={p:obj('%040x'%i) for i,p in enumerate([ASSET_OWNER,*owners,*targets],1)}
    exact.update({p:obj(oid) for p,oid in _RUNTIME_BATCH_PAGE_PINS.items()})
    exact.update({p:obj(oid) for p,oid in READERS.values()});exact[_BOOTSTRAP]=obj(_BOOTSTRAP_REVISION)
    known={p:dict(kind='script-chunk',assets=[t]) for p,t in zip(owners,targets)}
    boot=dict(opaque=[],assetOwners={},orderedDeclarations=owners,dependencies=owners,
              readers={k:p for k,(p,_) in READERS.items()},mixedScriptDeclarations={},earlyScripts={})
    self.assertEqual(reviewed_page_pins(exact),_RUNTIME_BATCH_PAGE_PINS)
    self.assertIsNone(reviewed_page_pins({**exact,ENTRY_PAGE:obj('771ac08bdf94048af3338872f73012969099ddab')}))
    result=loader_routes(exact,known,boot)
    self.assertEqual(len(result),2*len(owners))
    for p in _RUNTIME_BATCH_PAGE_PINS:
        with self.subTest(path=p):
            self.assertIsNone(reviewed_page_pins({**exact,p:obj('0'*40)}))
            self.assertEqual(loader_routes({**exact,p:dict(mode='100755',oid=exact[p]['oid'])},known,boot),{})
            missing=dict(exact);missing.pop(p)
            self.assertEqual(loader_routes(missing,known,boot),{})
            if p!=ENTRY_PAGE:
                self.assertEqual(loader_routes(exact,known,{**boot,'dependencies':[x for x in owners if x!=p]}),{})
    self.assertEqual(loader_routes(exact,known,boot),result)

    from advisory_loader_routes import _INITIALIZER_BATCH_PAGE_PINS
    successor={**exact,**{p:obj(oid) for p,oid in _INITIALIZER_BATCH_PAGE_PINS.items()}}
    self.assertEqual(reviewed_page_pins(successor),_INITIALIZER_BATCH_PAGE_PINS)
    new=loader_routes(successor,known,boot)
    self.assertEqual(len(new),len(result))
    self.assertNotEqual(new[(core,exact[core]['oid'])]['assemblySha256'],result[(core,exact[core]['oid'])]['assemblySha256'])
    part='js/config/manifest/scripts.parts/11-scraper.features.js'
    for p in _INITIALIZER_BATCH_PAGE_PINS:
        for value in (obj('0'*40),dict(mode='100755',oid=successor[p]['oid'])):
            with self.subTest(path=p,value=value):
                self.assertIsNone(reviewed_page_pins({**successor,p:value}))
                self.assertEqual(loader_routes({**successor,p:value},known,boot),{})
        missing=dict(successor); missing.pop(p)
        self.assertEqual(loader_routes(missing,known,boot),{})
    for mixed in ({**successor,part:exact[part]},{**exact,part:successor[part]},
                  {**successor,ENTRY_PAGE:exact[ENTRY_PAGE]},{**exact,ENTRY_PAGE:successor[ENTRY_PAGE]}):
        self.assertIsNone(reviewed_page_pins(mixed))
        self.assertEqual(loader_routes(mixed,known,boot),{})
    self.assertEqual(loader_routes(successor,known,boot),new)
    self.assertEqual(loader_routes(exact,known,boot),result)

    # A8's intentional removal is one less late route, not a lost early owner.
    from itertools import product
    from advisory_loader_routes import _BOOT_OWNER_BATCH_PAGE_PINS
    feature='js/config/manifest/scripts.parts/03-feature-modules.js'
    queue='js/modules/features/audioflix/audioflix.audio.internal.queue.js'
    final={**successor,**{p:obj(oid) for p,oid in _BOOT_OWNER_BATCH_PAGE_PINS.items()},queue:obj('e'*40)}
    before={**successor,queue:obj('e'*40)}
    known_before={**known,feature:dict(kind='script-chunk',assets=[*known[feature]['assets'],queue])}
    boot_early={**boot,'earlyScripts':{queue:1}}
    prior_routes=loader_routes(before,known_before,boot_early)
    self.assertEqual(prior_routes[(queue,before[queue]['oid'])]['earlierDirectOrdinal'],1)
    final_routes=loader_routes(final,known,boot_early)
    self.assertEqual(len(final_routes),len(prior_routes)-1)
    self.assertNotIn((queue,final[queue]['oid']),final_routes)
    self.assertEqual(reviewed_page_pins(final),_BOOT_OWNER_BATCH_PAGE_PINS)
    generations=(_RUNTIME_BATCH_PAGE_PINS,_INITIALIZER_BATCH_PAGE_PINS,_BOOT_OWNER_BATCH_PAGE_PINS)
    varying=(ENTRY_PAGE,feature,part)
    accepted=0
    for values in product(*(sorted({g[p] for g in generations}) for p in varying)):
        candidate={**final,**{p:obj(v) for p,v in zip(varying,values)}}
        expected=next((g for g in generations if all(candidate[p]==obj(v) for p,v in g.items())),None)
        with self.subTest(generation=values):
            self.assertEqual(reviewed_page_pins(candidate),expected)
            if expected is None:
                self.assertEqual(loader_routes(candidate,known,boot_early),{})
            else:
                accepted+=1
    self.assertEqual(accepted,3)
    for p in _BOOT_OWNER_BATCH_PAGE_PINS:
        for value in (obj('0'*40),dict(mode='100755',oid=final[p]['oid'])):
            with self.subTest(final_path=p,value=value):
                self.assertIsNone(reviewed_page_pins({**final,p:value}))
                self.assertEqual(loader_routes({**final,p:value},known,boot_early),{})
        missing=dict(final);missing.pop(p)
        self.assertEqual(loader_routes(missing,known,boot_early),{})
        if p!=ENTRY_PAGE:
            self.assertEqual(loader_routes(final,known,{**boot_early,'dependencies':[x for x in owners if x!=p]}),{})
    self.assertEqual(loader_routes(final,known,boot_early),final_routes)
    self.assertEqual(loader_routes(before,known_before,boot_early),prior_routes)
