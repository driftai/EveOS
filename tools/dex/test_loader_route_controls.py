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
