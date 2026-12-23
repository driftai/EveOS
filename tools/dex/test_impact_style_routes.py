"""Bounded stylesheet routes are written candidates, not execution or gate proof."""
import unittest

import impact
from asset_discovery import extract
from impact_relationships import CSS_ASSET_EDGE, HTML_STYLE_EDGE, STYLE_MANIFEST_EDGE, PageScriptSources
from manifest_observations import ASSET_ASSEMBLY, STYLES_START
import test_impact as fixtures


class StyleRouteTests(unittest.TestCase):
    setUp = fixtures.ImpactTests.setUp
    commit = fixtures.ImpactTests.commit

    def write(self, name, body):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf8')

    def test_import_url_query_and_comment_controls(self):
        paths = {'css/main.css', 'css/leaf.css', 'css/quoted.css', 'css/comment.css'}
        links, _ = extract('css/main.css',
                           '@import url("./leaf.css?v=1");\n@import "./quoted.css";\n'
                           '/* @import url("./comment.css"); */', paths)
        self.assertEqual(links, {('css/leaf.css', 'css-asset'), ('css/quoted.css', 'css-asset')})

    def test_html_styles_ignore_inert_links_and_unresolved_base(self):
        source = ('<link href="a.css" rel="stylesheet"><link rel="preload" href="b.css">'
                  '<template><link rel="stylesheet" href="c.css"></template>'
                  '<!-- <link rel="stylesheet" href="d.css"> -->')
        self.assertEqual(PageScriptSources('EveOS.html', source).styles, ['a.css'])
        self.assertEqual(PageScriptSources('EveOS.html', '<base href="/other/">'+source).styles, [])

    def test_impact_uses_existing_style_manifest_and_written_import_routes(self):
        self.write('EveOS.html',
                   '<link rel="stylesheet" href="css/direct.css?v=123456789abc">'
                   '<template><link rel="stylesheet" href="css/inert.css"></template>'
                   '<script src="js/config/manifest/styles.js"></script>'
                   '<script src="js/config/manifest.js"></script>')
        self.write('js/config/manifest/styles.js', STYLES_START + "['css/main.css?v=123456789abc'];\n")
        self.write('js/config/manifest.js', '\n'.join(ASSET_ASSEMBLY))
        self.write('css/main.css', '@import url("./leaf.css?v=2");\n/* @import "comment.css"; */')
        for path in ('leaf', 'direct', 'inert', 'comment'):
            self.write(f'css/{path}.css', 'body { color: red; }')
        self.commit()
        result = impact.report(self.repo, paths=['css/leaf.css', 'css/direct.css'])
        by_path = {r['path']: r for r in result['affectedCells']}
        self.assertIn(CSS_ASSET_EDGE, by_path['css/main.css']['relationshipKinds'])
        self.assertIn(HTML_STYLE_EDGE, by_path['EveOS.html']['relationshipKinds'])
        self.assertEqual(result['gateInputPaths'], ['css/direct.css', 'css/leaf.css'])
        self.assertEqual(result['gates'], result['directGates'])
        self.assertEqual(result['qualification'], 'NOT_QUALIFIED')
        manifest = impact.report(self.repo, paths=['css/main.css'])
        rows = {r['path']: r for r in manifest['affectedCells']}
        self.assertIn(STYLE_MANIFEST_EDGE, rows['js/config/manifest/styles.js']['relationshipKinds'])
        self.assertEqual(manifest['gateInputPaths'], ['css/main.css'])
        negative = impact.report(self.repo, paths=['css/inert.css', 'css/comment.css'])
        self.assertFalse(any(e['kind'] in (CSS_ASSET_EDGE, HTML_STYLE_EDGE)
                             for e in negative['directRelationships']))


if __name__ == '__main__':
    unittest.main()
