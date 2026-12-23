"""Bounded candidate previews preserve distinct written test-runner leads."""
import contextlib
import io
import json
import unittest

import test_checkout_discovery as fixtures


class CandidatePreview(unittest.TestCase):
    setUp = fixtures.CheckoutDiscovery.setUp
    write = fixtures.CheckoutDiscovery.write
    commit = fixtures.CheckoutDiscovery.commit
    lookup = fixtures.CheckoutDiscovery.lookup

    def test_bounded_preview_preserves_distinct_registered_runner_reference(self):
        subject = 'tools/recover/verify.py'
        fixture = 'tools/smoke/helpers/recovery_check.py'
        runner = 'tools/smoke/recovery_smoke.py'
        direct = ['tools/smoke/a_generic.py', 'tools/smoke/b_generic.py', 'tools/smoke/c_generic.py']
        self.write(subject, 'def verify(): pass')
        self.write(fixture, "def check(root):\n    return root / 'tools/recover/verify.py'\n")
        self.write(runner, 'from helpers.recovery_check import check\n')
        for path in direct:
            self.write(path, "target = 'tools/recover/verify.py'\n")
        scripts = {f'smoke:generic-{i}': f'python {p}' for i, p in enumerate(direct)}
        scripts['smoke:recovery'] = f'python {runner}'
        self.write('package.json', json.dumps({'scripts': scripts}))
        self.commit()
        one = self.lookup('advisory-cell', '--key', subject, '--limit', '1')
        self.assertEqual([r['path'] for r in one['candidateTests']], direct[:1])
        short = self.lookup('advisory-cell', '--key', subject, '--limit', '2')
        self.assertEqual([r['path'] for r in short['candidateTests']], [direct[0], fixture])
        self.assertEqual(short['counts']['tests'], 4)
        row = short['candidateTests'][1]
        self.assertEqual(row['registeredScripts'], [])
        self.assertEqual(row['registeredTestReferences'], [
            {'path': runner, 'registeredScripts': ['smoke:recovery']}
        ])
        full = self.lookup('advisory-cell', '--key', subject, '--limit', '5')
        self.assertEqual([r['path'] for r in full['candidateTests']], direct + [fixture])
        self.assertEqual(full['qualification'], 'NOT_ASSESSED')


class ImpactPreview(unittest.TestCase):
    def test_indirect_reference_preview_reports_hidden_registered_lane(self):
        import impact

        references = [
            dict(path=f'tools/smoke/{index}.js', registeredScripts=[lane])
            for index, lane in enumerate(['smoke:bridge', 'smoke:bridge', 'smoke:bridge',
                                          'smoke:state', 'smoke:state'])
        ]
        discovery = dict(state='LINKS_FOUND', tests=[
            dict(path='tools/smoke/helpers/core.cjs', registeredScripts=[],
                 evidence=[dict(basis='STATIC_CANDIDATE')], registeredTestReferences=references,
                 documentedTestReferences=['docs/a.md', 'docs/b.md', 'docs/c.md'])
        ])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            impact.render_test_discovery(discovery, 'Test discovery')
        text = out.getvalue()
        self.assertEqual(text.count('Mentioned by registered test:'), 2)
        self.assertIn('3 more registered-test references (invocation unverified)', text)
        self.assertIn('additional lanes: smoke:state (see --json)', text)
        self.assertNotIn('tools/smoke/4.js', text)
        self.assertEqual(text.count('Documentation reference:'), 2)
        self.assertIn('not a registered or verified test route', text)
        self.assertIn('1 more documentation references (see --json)', text)
        self.assertNotIn('docs/c.md', text)



if __name__ == "__main__":
    unittest.main()
