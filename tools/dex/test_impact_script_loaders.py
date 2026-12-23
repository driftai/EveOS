"""Candidate script-list relationships are bounded, not execution evidence."""
from pathlib import Path
import tempfile
import unittest

import impact
from impact_relationships import SCRIPT_LIST_EDGE, written_script_list
from snapshot import git


OWNER = 'js/panel/loader.js'
FIRST = 'js/panel/first.js'
SECOND = 'js/panel/deeper/second.js'
SOURCE = """
// A literal declarative loader using a deployment-root convention.
const BASE = (window.GEMINI_APP_ROOT || '') + 'js/panel';
const moduleScripts = [
    `${BASE}/first.js?v=123abc`,
    `${BASE}/deeper/second.js` // optional version
];
function loadScripts() {
    const fragment = document.createDocumentFragment();
    moduleScripts.forEach(scriptPath => {
        const script = document.createElement('script');
        script.src = scriptPath;
        script.defer = true;
        fragment.appendChild(script);
    });
    document.head.appendChild(fragment);
}
loadScripts();
"""


class ScriptListTests(unittest.TestCase):
    def test_bounded_list(self):
        self.assertEqual(written_script_list(OWNER, SOURCE),
                         (FIRST+'?v=123abc', SECOND))
        self.assertEqual(written_script_list(OWNER, SOURCE.replace(
            'script.defer = true;', 'script.onload = initialize;')),
            (FIRST+'?v=123abc', SECOND))

    def test_reject_unproven_loads(self):
        invalid = [
            ('wrong base', SOURCE.replace('js/panel', 'js/other')),
            ('ambiguous base', SOURCE + "\nconst BASE = 'other';"),
            ('dynamic root', SOURCE.replace('window.GEMINI_APP_ROOT', 'getRoot()')),
            ('dynamic item', SOURCE.replace('/first.js?v=123abc', '/${filename}')),
            ('wrong list', SOURCE.replace('moduleScripts.forEach', 'otherScripts.forEach')),
            ('unrelated src', SOURCE.replace('script.src =', 'image.src =')),
            ('wrong element', SOURCE.replace("createElement('script')", "createElement('img')")),
            ('not inserted', SOURCE.replace('fragment.appendChild(script);', 'fragment.appendChild(other);')),
            ('detached fragment', SOURCE.replace('document.head.appendChild(fragment);', 'consume(fragment);')),
            ('not invoked', SOURCE.replace('loadScripts();', '')),
            ('list rebound', SOURCE.replace('loadScripts();', 'moduleScripts.push(extra);\nloadScripts();')),
            ('function rebound', SOURCE.replace('loadScripts();', 'loadScripts = other;\nloadScripts();')),
            ('list alias', SOURCE.replace('loadScripts();', 'const other = moduleScripts;\nloadScripts();')),
            ('comment only', '/*' + SOURCE + '*/'),
            ('duplicate base', SOURCE + SOURCE),
            ('arbitrary array', SOURCE.split('function loadScripts')[0]),
            ('nested fake', 'function unused() {\n' + '\n'.join('    '+line for line in SOURCE.splitlines()) + '\n}'),
            ('nested call', SOURCE.replace('loadScripts();', 'function ignored() {\n    loadScripts();\n}')),
        ]
        for name, text in invalid:
            with self.subTest(name=name):
                self.assertEqual(written_script_list(OWNER, text), ())

    def test_committed_candidate_scope_and_gates(self):
        with tempfile.TemporaryDirectory() as work:
            repo = Path(work)
            git(repo, 'init', '-q')
            git(repo, 'config', 'user.name', 'Fixture')
            git(repo, 'config', 'user.email', 'fixture@example.invalid')
            for name, body in (
                (OWNER, SOURCE),
                (FIRST, 'window.first = true;'),
                (SECOND, 'window.second = true;'),
                ('js/panel/unlisted.js', 'window.unlisted = true;'),
                ('js/panel/unrelated.js', "const note = './loader.js';"),
                ('js/panel/invalid.js', SOURCE.replace('document.head.appendChild(fragment);', '')),
            ):
                path = repo/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body, encoding='utf8')
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'fixture')
            result = impact.report(repo, paths=[FIRST, SECOND])
            ids = {row['path']: row['id'] for row in result['changedCells']}
            affected = {row['path']:row for row in result['affectedCells']}
            self.assertIn(SCRIPT_LIST_EDGE, affected[OWNER]['relationshipKinds'])
            edges = {edge['changedId'] for edge in result['directRelationships']
                     if edge['kind'] == SCRIPT_LIST_EDGE
                     and edge['consumerId'] == affected[OWNER]['id']}
            self.assertEqual(edges, set(ids.values()))
            self.assertNotIn('js/panel/invalid.js', affected)
            self.assertNotIn('js/panel/unrelated.js', affected)
            self.assertEqual(result['gateInputPaths'], sorted((FIRST, SECOND)))
            self.assertEqual(result['gates'], result['directGates'])
            self.assertEqual(result['qualification'], 'NOT_QUALIFIED')
            self.assertEqual(result['completeness'], 'UNPROVEN')
            other = impact.report(repo, paths=['js/panel/unlisted.js'])
            self.assertNotIn(OWNER, {row['path'] for row in other['affectedCells']})


if __name__ == '__main__':
    unittest.main()
