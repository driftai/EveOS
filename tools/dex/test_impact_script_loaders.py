"""Candidate script-list relationships are bounded, not execution evidence."""
import json
from pathlib import Path
import tempfile
import unittest

import impact
from impact_relationships import (SCRIPT_LIST_EDGE, PYTHON_SCRIPT_PATH_EDGE,
                                  written_script_list, written_python_script_paths,
                                  WORKER_SCRIPT_EDGE, written_worker_scripts)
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


class PythonScriptPathTests(unittest.TestCase):
    SOURCE = ('import os\nfrom server_modules.runtime import _project_root\n'
              'def render():\n'
              '    helper = os.path.join(_project_root(), "server_modules", "render.js")\n'
              '    return helper\n')
    HELPER = 'server_modules/render.js'
    OWNER = 'server_modules/upgrade.py'

    def test_precise_written_construction(self):
        self.assertEqual(written_python_script_paths(self.SOURCE), (self.HELPER,))
        for label, source in (
            ('unknown root', self.SOURCE.replace('_project_root()', 'unknown()')),
            ('dynamic segment', self.SOURCE.replace('"render.js"', 'name')),
            ('absolute', self.SOURCE.replace('"server_modules"', '"/server_modules"')),
            ('traversal', self.SOURCE.replace('"server_modules"', '"../server_modules"')),
            ('comment', self.SOURCE.replace('    helper =', '    # helper =')),
            ('shadowed os', self.SOURCE.replace('def render():', 'def render(os):')),
            ('shadowed root', self.SOURCE.replace('def render():', 'def render(_project_root):')),
            ('unbound os', self.SOURCE.replace('import os\n', '')),
            ('other suffix', self.SOURCE.replace('render.js', 'render.json')),
        ):
            with self.subTest(label=label):
                self.assertEqual(written_python_script_paths(source), ())

    def test_existing_impact_graph_exposes_actual_python_helper_candidate(self):
        with tempfile.TemporaryDirectory() as work:
            repo = Path(work)
            git(repo, 'init', '-q')
            git(repo, 'config', 'user.name', 'Fixture')
            git(repo, 'config', 'user.email', 'fixture@example.invalid')
            for name, body in (
                (self.OWNER, self.SOURCE),
                (self.HELPER, 'console.log("fixture");'),
                ('server_modules/runtime.py', 'def _project_root(): return "."\n'),
                ('server_modules/consumer.py', 'from server_modules.upgrade import render\n'),
                ('server_modules/other.py', self.SOURCE.replace('"render.js"', '"other.js"')),
                ('js/render.js', 'console.log("nonmatching path");'),
            ):
                path = repo/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body, encoding='utf8')
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'fixture')
            result = impact.report(repo, paths=[self.HELPER])
            affected = {row['path']: row for row in result['affectedCells']}
            self.assertIn(PYTHON_SCRIPT_PATH_EDGE, affected[self.OWNER]['relationshipKinds'])
            self.assertNotIn('server_modules/other.py', affected)
            self.assertNotIn('server_modules/consumer.py', affected)
            self.assertEqual(result['gateInputPaths'], [self.HELPER])
            self.assertEqual(result['gates'], result['directGates'])
            self.assertEqual(result['qualification'], 'NOT_QUALIFIED')
            other = impact.report(repo, paths=['js/render.js'])
            self.assertNotIn(self.OWNER, {row['path'] for row in other['affectedCells']})


class WorkerScriptTests(unittest.TestCase):
    SOURCE = ("'use strict';\nif (typeof importScripts === 'function') {\n"
              "  importScripts('first.js');\n  // comment\n"
              '  importScripts("content/second.js");\n}\n'
              "importScripts('later.js');\n")

    def test_only_initial_literal_sequence(self):
        self.assertEqual(written_worker_scripts(self.SOURCE),
                         ('./first.js', './content/second.js'))
        self.assertEqual(written_worker_scripts("importScripts('one.js');"),
                         ('./one.js',))
        for source in (
            "// importScripts('one.js');", "/*\nimportScripts('one.js');\n*/",
            "const template = `\nimportScripts('one.js');\n`;",
            "importScripts(name);\nimportScripts('one.js');",
            "importScripts('/one.js');", "importScripts('../one.js');",
            "const importScripts = other;\nimportScripts('one.js');",
        ):
            with self.subTest(source=source):
                self.assertEqual(written_worker_scripts(source), ())

    def test_worker_paths_are_relative_and_advisory(self):
        with tempfile.TemporaryDirectory() as work:
            repo = Path(work)
            git(repo, 'init', '-q')
            git(repo, 'config', 'user.name', 'Fixture')
            git(repo, 'config', 'user.email', 'fixture@example.invalid')
            owner = 'tools/extension/service-worker.js'
            first = 'tools/extension/first.js'
            second = 'tools/extension/content/second.js'
            decoy = 'content/second.js'
            for name, source in (
                (owner, self.SOURCE), (first, 'self.first = true;'),
                (second, 'self.second = true;'), (decoy, 'self.other = true;'),
            ):
                path = repo/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding='utf8')
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'fixture')
            result = impact.report(repo, paths=[first, second])
            ids = {row['path']: row['id'] for row in result['changedCells']}
            affected = {row['path']: row for row in result['affectedCells']}
            edges = {edge['changedId'] for edge in result['directRelationships']
                     if edge['kind'] == WORKER_SCRIPT_EDGE
                     and edge['consumerId'] == affected[owner]['id']}
            self.assertEqual(edges, set(ids.values()))
            self.assertEqual(result['gates'], result['directGates'])
            self.assertEqual(result['qualification'], 'NOT_QUALIFIED')
            unrelated = impact.report(repo, paths=[decoy])
            self.assertFalse(any(edge['kind'] == WORKER_SCRIPT_EDGE
                                 for edge in unrelated['directRelationships']))


    def test_registered_named_global_export_links_exact_test_reference(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        repo = Path(temp.name)
        git(repo, 'init', '-q')
        git(repo, 'config', 'user.name', 'Fixture')
        git(repo, 'config', 'user.email', 'fixture@example.invalid')
        def commit():
            git(repo, 'add', '-A')
            git(repo, 'commit', '-qm', 'fixture')
        owner = 'js/owner.js'
        fixture = 'tools/smoke/contract_smoke.js'
        files = {
            'EveOS.html': '<script src="js/owner.js"></script>\n',
            owner: ('function runContract() {}\n'
                    'window.runContract = runContract;\n'
                    'window.unbound = unbound;\n'),
            fixture: ('runScope({\n    runner: window.runContract,\n});\n'),
            'tools/smoke/nearby_smoke.js': ('// runner: window.runContract,\n'
                                          '    runner: window.runContractElse,\n'
                                          '    runner: window.unbound,\n'),
            'tools/smoke/stubbed_smoke.js': ('window.runContract = () => {};\n'
                                           '    runner: window.runContract,\n'),
            'package.json': json.dumps({'scripts': {'smoke:contract': f'node {fixture}'}}),
        }
        for name, body in files.items():
            file = repo / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(body, encoding='utf-8')
        commit()
        result = impact.report(repo, paths=[owner])
        row, = result['testDiscovery']['tests']
        self.assertEqual(row['path'], fixture)
        self.assertEqual(row['registeredScripts'], ['smoke:contract'])
        self.assertEqual(row['evidence'], [{
            'basis': 'STATIC_CANDIDATE', 'subjects': [owner],
            'relationship': 'test-browser-export-reference-candidate',
        }])
        self.assertNotIn(fixture, result['gateInputPaths'])
        self.assertEqual(result['testDiscovery']['currentCoverage'], 'NOT_VERIFIED')
        changed_test = impact.report(repo, paths=[fixture])['testDiscovery']
        self.assertEqual(changed_test['currentCoverage'], 'NOT_VERIFIED')
        row, = changed_test['tests']
        self.assertEqual((row['path'], row['registeredScripts']), (fixture, ['smoke:contract']))
        self.assertIn('WRITTEN_TEST_SUBJECT_REGISTRATION', {e['basis'] for e in row['evidence']})
        self.assertEqual(impact.report(repo, paths=['tools/smoke/nearby_smoke.js'])['testDiscovery']['state'], 'UNKNOWN')
        # Competing writes do not establish a unique owner.
        (repo / 'js/other.js').write_text('window.runContract = replacement;\n', encoding='utf-8')
        commit()
        self.assertEqual(impact.report(repo, paths=[owner])['testDiscovery']['tests'], [])
        (repo / 'js/other.js').write_text('', encoding='utf-8')
        (repo / 'EveOS.html').write_text('', encoding='utf-8')
        commit()
        self.assertEqual(impact.report(repo, paths=[owner])['testDiscovery']['tests'], [])

class FacadeMemberImpactTests(unittest.TestCase):
    def test_guarded_member_is_a_direct_registered_review_candidate(self):
        owner, facade = 'js/compat.js', 'js/force-reload.js'
        base = 'window.ForceReload = window.ForceReload || {};\n'
        definition = base + 'ForceReload.ensureBrowserCompatibility = function () {\n    return true;\n};\n'
        caller = base + ("ForceReload.init = function () {\n"
            "    if (typeof this.ensureBrowserCompatibility === 'function') {\n"
            "        this.ensureBrowserCompatibility();\n    }\n};\n")
        files = {owner:definition, facade:caller, 'js/unrelated.js':caller.replace('ForceReload','Other'),
                 'js/unknown.js':caller.split('\n',1)[1],
                 'js/local.js':base+'const ForceReload = local;\n'+caller.split('\n',1)[1],
                 'js/mismatch.js':caller.replace('this.ensureBrowserCompatibility();','this.unrelated();'),
                 'js/nested.js':base+('ForceReload.init = function () {\n'
                     '    function anotherReceiver() {\n'
                     "        if (typeof this.ensureBrowserCompatibility === 'function') {\n"
                     '            this.ensureBrowserCompatibility();\n        }\n    }\n};\n')}
        files['EveOS.html'] = '\n'.join(f'<script src="{path}"></script>' for path in files)
        files['js/unregistered.js'] = caller
        with tempfile.TemporaryDirectory() as temp:
            repo=Path(temp); git(repo,'init','-q'); git(repo,'config','user.name','Fixture'); git(repo,'config','user.email','fixture@example.invalid')
            for path,source in files.items():
                file=repo/path; file.parent.mkdir(parents=True,exist_ok=True); file.write_text(source,encoding='utf-8')
            def commit():
                git(repo,'add','-A'); git(repo,'commit','-qm','fixture')
            commit()
            result=impact.report(repo,paths=[owner]); found={c['path']:c for c in result['affectedCells']}
            self.assertIn('browser-facade-member-call-candidate',found[facade]['relationshipKinds'])
            for path in files:
                if path not in (owner,facade,'EveOS.html'): self.assertNotIn(path,found)
            self.assertEqual(result['testDiscovery']['currentCoverage'],'NOT_VERIFIED')
            (repo/'js/duplicate.js').write_text(definition,encoding='utf-8'); commit()
            self.assertNotIn(facade,{c['path'] for c in impact.report(repo,paths=[owner])['affectedCells']})

if __name__ == '__main__':
    unittest.main()
