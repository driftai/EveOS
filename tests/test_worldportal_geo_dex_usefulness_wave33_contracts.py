"""Behavioral contracts for World-Portal country geography builder and DEX usefulness engines."""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / "tools" / "dex"
if str(DEX_DIR) not in sys.path:
    sys.path.insert(0, str(DEX_DIR))


class _FakePt:
    def __init__(self, x: float, y: float):
        self.x = float(x)
        self.y = float(y)


class _FakeCoords:
    def __init__(self, pts):
        self.coords = list(pts)


class _FakePoly:
    def __init__(self, coords, holes=None):
        self.geom_type = "Polygon"
        self.exterior = _FakeCoords(coords)
        self.interiors = [_FakeCoords(h) for h in (holes or [])]
        xs = [p[0] for p in coords]
        ys = [p[1] for p in coords]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))
        self.area = max(0.01, (self.bounds[2] - self.bounds[0]) * (self.bounds[3] - self.bounds[1]))
        self.is_empty = False
        self.is_valid = True
        self._cx = (self.bounds[0] + self.bounds[2]) / 2.0
        self._cy = (self.bounds[1] + self.bounds[3]) / 2.0

    def buffer(self, _d):
        return self

    def simplify(self, _tol, preserve_topology=True):
        return self

    def representative_point(self):
        return _FakePt(self._cx, self._cy)

    def intersects(self, other):
        ax0, ay0, ax1, ay1 = self.bounds
        bx0, by0, bx1, by1 = other.bounds
        return not (ax1 < bx0 or bx1 < ax0 or ay1 < by0 or by1 < ay0)

    def intersection(self, other):
        if not self.intersects(other):
            return _FakeEmpty()
        ax0, ay0, ax1, ay1 = self.bounds
        bx0, by0, bx1, by1 = other.bounds
        x0, y0 = max(ax0, bx0), max(ay0, by0)
        x1, y1 = min(ax1, bx1), min(ay1, by1)
        if x1 <= x0 or y1 <= y0:
            return _FakeEmpty()
        return _FakePoly([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])

    def union(self, other):
        return self


class _FakeEmpty:
    is_empty = True
    area = 0.0
    geom_type = "GeometryCollection"
    geoms = []


class _FakeMultiPoly:
    def __init__(self, polys):
        self.geom_type = "MultiPolygon"
        self.geoms = list(polys)
        self.is_empty = not self.geoms
        self.area = sum(p.area for p in self.geoms)
        self.bounds = self.geoms[0].bounds if self.geoms else (0, 0, 0, 0)

    def buffer(self, _d):
        return self

    def simplify(self, _tol, preserve_topology=True):
        return self

    def representative_point(self):
        return self.geoms[0].representative_point()

    def intersects(self, other):
        return any(p.intersects(other) for p in self.geoms)

    def intersection(self, other):
        hits = [p.intersection(other) for p in self.geoms]
        hits = [h for h in hits if not h.is_empty]
        return hits[0] if len(hits) == 1 else (_FakeMultiPoly(hits) if hits else _FakeEmpty())


class _FakeLine:
    geom_type = "LineString"
    is_empty = False

    def __init__(self, coords):
        self.coords = list(coords)
        self.length = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(coords, coords[1:]))

    def intersects(self, polygon):
        x, y = self.coords[0]
        left, bottom, right, top = polygon.bounds
        return left <= x <= right and bottom <= y <= top

    def intersection(self, polygon):
        return self if self.intersects(polygon) else _FakeEmpty()

    def simplify(self, tolerance, preserve_topology):
        return self


class _FakeGeod:
    def __init__(self, ellps):
        self.ellps = ellps

    def geometry_area_perimeter(self, poly):
        return (poly.area * 1e6, 1000.0)

    def geometry_length(self, line):
        return line.length * 1000

    def inv(self, x, y, x2, y2):
        return 0, 0, 1000 * (abs(x2 - x) + abs(y2 - y))


class _FakeBasemap:
    def __init__(self, **options):
        self.resolution = options["resolution"]

    def _readboundarydata(self, name, as_polygons):
        if name == "rivers" and not as_polygons:
            return [[(1, 12), (4, 12)], [(10, 12)], [(90, 80), (91, 80)]], []
        if name == "gshhs" and as_polygons:
            shore = [(0, 10), (3, 10), (3, 12), (0, 10)]
            lake = [(1, 11), (3, 11), (3, 12), (1, 12), (1, 11)]
            return [shore, lake, [(0, 0)]], [1, 2, 2]
        raise AssertionError((name, as_polygons))


def _install_geo_stubs(root):
    # Keep the input/output pipeline real. Substitute only external geometry and dataset packages.
    stubs = {"countryinfo": types.SimpleNamespace(__file__=str(root / "__init__.py"))}
    mpl = types.ModuleType("mpl_toolkits")
    bm = types.ModuleType("mpl_toolkits.basemap")
    bm.Basemap = _FakeBasemap
    mpl.basemap = bm
    stubs["mpl_toolkits"] = mpl
    stubs["mpl_toolkits.basemap"] = bm

    pyproj = types.ModuleType("pyproj")
    pyproj.Geod = _FakeGeod
    stubs["pyproj"] = pyproj

    shapely = types.ModuleType("shapely")
    affinity = types.ModuleType("shapely.affinity")
    affinity.translate = lambda g, xoff=0.0, yoff=0.0: g
    geom = types.ModuleType("shapely.geometry")
    geom_base = types.ModuleType("shapely.geometry.base")
    geom_base.BaseGeometry = _FakePoly
    geom.Polygon = lambda ext, holes=None: _FakePoly(ext, holes)
    geom.MultiPolygon = lambda ps: _FakeMultiPoly(ps)
    geom.LineString = lambda cs: _FakeLine(cs)
    geom.Point = lambda x, y: types.SimpleNamespace(buffer=lambda *a, **kw: (x, y))
    affinity.scale = lambda xy, xfact, yfact, origin: _FakePoly([
        (xy[0]-xfact, xy[1]-yfact), (xy[0]+xfact, xy[1]+yfact), (xy[0]-xfact, xy[1]-yfact)])
    geom.shape = lambda data: _FakePoly([(0, 10), (15, 10), (15, 25), (0, 25), (0, 10)])
    geom.box = lambda x0, y0, x1, y1: _FakePoly([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
    ops = types.ModuleType("shapely.ops")
    ops.unary_union = lambda gs: gs[0] if len(gs) == 1 else _FakeMultiPoly(gs)
    ops.polygonize = lambda lines: [_FakePoly([(0, 10), (15, 10), (15, 25), (0, 25), (0, 10)])]
    strtree = types.ModuleType("shapely.strtree")
    strtree.STRtree = lambda geoms: types.SimpleNamespace(query=lambda g: [i for i, x in enumerate(geoms) if x.intersects(g)])
    validation = types.ModuleType("shapely.validation")
    validation.make_valid = lambda g: g
    shapely.affinity = affinity
    shapely.geometry = geom
    shapely.ops = ops
    shapely.strtree = strtree
    shapely.validation = validation
    stubs["shapely"] = shapely
    stubs["shapely.affinity"] = affinity
    stubs["shapely.geometry"] = geom
    stubs["shapely.geometry.base"] = geom_base
    stubs["shapely.ops"] = ops
    stubs["shapely.strtree"] = strtree
    stubs["shapely.validation"] = validation

    return stubs


class WorldPortalGeoAndDexUsefulnessContracts(unittest.TestCase):
    def test_build_country_geography_helpers_and_build(self):
        script = ROOT / "tools/World-Book/tools/World-Portal/tools/build-country-geography.py"
        with tempfile.TemporaryDirectory(prefix="portal-geo-") as tmp:
            root = Path(tmp)
            inputs, data, output = root / "countries", root / "data", root / "out"
            inputs.mkdir()
            data.mkdir()
            with patch.dict(sys.modules, _install_geo_stubs(root)):
                spec = importlib.util.spec_from_file_location("portal_geo", script)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            mod.COUNTRY_DIR, mod.OUTPUT_DIR = inputs, output
            self.assertEqual(mod.COUNTRYINFO_DIR, data)
            (inputs / "index.js").write_text("not a country", encoding="utf8")
            countries = [dict(code="BO", name="Borealis", longitude=-30, latitude=55),
                         dict(code="AU", name="Aurelia", longitude=7, latitude=18)]
            (inputs / "test.js").write_text("const list=" + json.dumps(countries)[:-1] + ",];", encoding="utf8")
            self.assertEqual([c["code"] for c in mod.read_app_countries()], ["AU", "BO"])
            (data / "bad.json").write_text("{", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "CountryInfo"):
                mod.build_dataset()
            self.assertFalse(output.exists())

            def country(code, area, features):
                return json.dumps(dict(ISO={"alpha2": code}, area=area, geoJSON={"features": features}))

            (data / "one.json").write_text(country("AU", 225, [{"geometry": {"type": "Polygon"}}]))
            (data / "two.json").write_text(country("BO", 75, []))
            (data / "west_bank.json").write_text(country("", 10, [{"id": 1}]))
            (data / "gaza_strip.json").write_text(country("", 2, [{"id": 2}]))
            self.assertEqual(mod.special_countryinfo("PS")["area"], 12)
            self.assertEqual(mod.special_countryinfo("PS")["geoJSON"]["features"], [{"id": 1}, {"id": 2}])
            with redirect_stdout(io.StringIO()):
                mod.build_dataset()
            index = json.loads((output / "index.json").read_text())
            self.assertEqual(list(index), ["AU", "BO"])
            au, bo = [json.loads((output / f"{code}.json").read_text()) for code in index]
            self.assertEqual(index["AU"]["stats"], au["stats"])
            self.assertEqual([row["stats"]["areaRank"] for row in [au, bo]], [1, 2])
            self.assertEqual([row["stats"]["worldLandSharePercent"] for row in [au, bo]], [75, 25])
            self.assertEqual(au["stats"]["mappedRiverLengthKm"], 3)
            self.assertEqual(au["stats"]["mappedLakeAreaKm2"], 2)
            self.assertEqual(au["stats"]["coastlineEstimateKm"], 10)
            self.assertEqual(au["rivers"], [[[1, 12], [4, 12]]])
            self.assertEqual(len(au["lakes"]), 1)
            self.assertEqual(bo["rivers"] + bo["lakes"], [])
            self.assertIn("approximation", bo["source"]["boundary"])
            self.assertIn("CountryInfo", au["source"]["boundary"])
            self.assertEqual(mod.coordinate_sequence([(179, 0), (-179, 1)], 180), [[179, 0], [181, 1]])
            self.assertEqual(mod.compact_longitude(181, -180), -179)
            self.assertEqual(len(mod.polygon_parts(_FakeMultiPoly([_FakePoly([(0, 0), (1, 1)])]))), 1)

    def test_dex_usefulness_and_usefulness_fast_contracts(self):
        import usefulness as u
        import usefulness_fast as uf

        self.assertTrue(u.is_test("tests/foo.test.cjs"))
        self.assertTrue(u.is_test("tools/smoke/x.js"))
        self.assertTrue(u.is_test("tools/extensions/foo-browser.cjs"))
        self.assertFalse(u.is_test("js/modules/core/app.js"))

        self.assertEqual(u.area("js/modules/features/audioflix/x.js"), "js/audioflix")
        self.assertEqual(u.area("server_modules/a.py"), "server")
        self.assertEqual(u.area("tools/dex/x.py"), "tools/dex")
        self.assertIsNone(u.wilson(0, 0))
        lo, hi = u.wilson(18, 20)
        self.assertTrue(0.6 < lo < hi <= 1.0)

        self.assertEqual(u.runner("npm.cmd run --silent smoke:x"), "npm run --silent smoke:x")
        self.assertEqual(u.runner("node --test a.js :: node:tests/a.test.cjs"), "node --test tests/a.test.cjs")
        self.assertEqual(
            u.runner("python -m unittest discover -s tests :: test_mod.T.test_x", ("tests/test_mod.py",)),
            "unittest tests test_mod.T.test_x",
        )
        self.assertEqual(
            u.runner("python -m unittest :: test_mod.T.test_x", ("tools/dex/test_mod.py",)),
            "unittest tools/dex test_mod.T.test_x",
        )
        argv, env = u.command_of("unittest tools/dex test_mod.T.test_x", {"A": "1"})
        self.assertEqual(env["PYTHONPATH"], "tools/dex")
        self.assertIn("unittest", argv)
        argv_n, _ = u.command_of("node --test tests/a.test.cjs", {})
        self.assertEqual(argv_n[:2], ["node", "--test"])
        argv_p, _ = u.command_of("python tools/x.py", {})
        self.assertEqual(argv_p[0], sys.executable)

        # mutate & neutral for JS and Python
        js_src = "'use strict';\nconst x = 1;\nfoo(x);\n"
        self.assertIsNone(u.mutate(js_src, {"start": 0, "end": 13, "kind": "ExpressionStatement"}))
        mut_js = u.mutate(js_src, {"start": 27, "end": 34, "kind": "ExpressionStatement"})
        self.assertIn(";", mut_js)
        self.assertNotIn("foo(x)", mut_js)
        neu_js = u.neutral(js_src, {"start": 27, "end": 34, "kind": "ExpressionStatement"})
        self.assertIn("/*dex*/", neu_js)

        py_src = '"""doc"""\nif a:\n    x = 1\nelif b:\n    x = 2\n'
        self.assertIsNone(u.mutate(py_src, {"line": 1, "endLine": 1, "column": 0, "endColumn": 9, "kind": "Expr"}))
        self.assertIsNone(u.mutate(py_src, {"line": 4, "endLine": 5, "column": 0, "endColumn": 9, "kind": "If"}))
        mut_py = u.mutate(py_src, {"line": 3, "endLine": 3, "column": 4, "endColumn": 9, "kind": "Assign"})
        self.assertIn("pass", mut_py)
        self.assertIn("# dex", u.neutral(py_src, {"line": 3, "endLine": 3, "column": 4, "endColumn": 9}))
        self.assertIsNone(u.neutral("x = 1  # has comment\n", {"line": 1, "endLine": 1}))

        self.assertTrue(u.valid("a.py", "x = 1\n"))
        self.assertFalse(u.valid("a.py", "def (:\n"))
        self.assertTrue(u.valid("a.js", "const x = 1;\n"))
        self.assertFalse(u.valid("a.js", "const = ;\n"))

        # usefulness_fast helpers
        self.assertGreater(uf.compound_relevance("js/modules/features/data-state/core.js", "tests/datastate_contracts.test.cjs", u.STOP), 0)
        routes = {
            "p1": (0, 0, -5, -2, 0.4, 1, "node --test tests/a.test.cjs"),
            "p2": (0, 1, -2, -1, 0.6, 5, "node --test tests/a.test.cjs tests/b.test.cjs"),
            "p3": (1, 3, 0, 0, 0.1, 1, "node tools/smoke/first_party_file_size_smoke.js"),
            "p4": (0, 0, -4, -2, 0.3, 1, "unittest tests test_alpha.C.test_one"),
            "p5": (0, 0, -3, -2, 0.3, 1, "unittest tests test_alpha.C.test_two"),
        }
        picked = uf.select_routes(routes, budget=5.0, max_checks=3)
        self.assertEqual(picked, ["unittest tests test_alpha.C.test_one", "node --test tests/a.test.cjs"])
        self.assertEqual(uf.adaptive_timeout(60.0, None), 60.0)
        self.assertEqual(uf.adaptive_timeout(60.0, 0.5), 12.0)

        batch_res = uf.batch_valid([("x.py", "a = 1"), ("bad.py", "if :"), ("x.js", "var a = 1;"), ("bad.js", "var = ;")], u.valid)
        self.assertEqual(batch_res, [True, False, True, False])

        sample = uf.spread_sample([
            {"area": "a", "path": "f1", "criticality": "HIGH", "unit": {"ordinal": 1}},
            {"area": "a", "path": "f1", "criticality": "HIGH", "unit": {"ordinal": 2}},
            {"area": "a", "path": "f2", "criticality": "CRITICAL", "unit": {"ordinal": 1}},
        ], per_area=2, seed=42, criticality_order={"CRITICAL": 0, "HIGH": 1, "STANDARD": 2})
        self.assertEqual([r["path"] for r in sample], ["f2", "f1"])

        # report + record + probe_bytes
        self.assertEqual(u.probe_bytes({"crlfCheckout": True}, "a\nb"), b"a\r\nb")
        with tempfile.TemporaryDirectory(prefix="w33-use-") as tmp:
            out_jsonl = Path(tmp) / "probes.jsonl"
            ctx = {
                "origin": {"commit": "a" * 40, "tree": "b" * 40},
                "out": out_jsonl,
            }
            probe = {"row": {"path": "js/a.js", "area": "js/core", "oid": "c" * 40, "unit": {"ordinal": 1, "line": 10, "kind": "Assign"}}}
            u.record(ctx, probe, ["node --test tests/a.test.cjs"], "KILLED", caught="node --test tests/a.test.cjs")
            u.record(ctx, probe, ["node --test tests/a.test.cjs"], "SURVIVED")
            buf = io.StringIO()
            with redirect_stdout(buf):
                u.report(str(out_jsonl), verbose=True)
            text = buf.getvalue()
            self.assertIn("DEX_USEFUL", text)
            self.assertIn("js/core", text)

            # run_probe_groups serial path with mocked hooks
            import time as _time
            called = []
            args = argparse.Namespace(max_seconds=30, timeout=10, group=2)
            fake_probe = {"row": {"path": "js/a.js", "checks": ["c1"]}}
            uf.run_probe_groups(
                ROOT, tmp, args, {}, ctx["origin"], out_jsonl,
                {("c1",): [fake_probe]}, _time.time(),
                lambda r: tmp, lambda r, w: None,
                lambda wt, k, e, t: 0,
                lambda wt: [],
                lambda c, chks, b: called.append((chks, len(b))),
                jobs=1,
            )
            self.assertEqual(called, [(["c1"], 1)])


if __name__ == "__main__":
    unittest.main()
