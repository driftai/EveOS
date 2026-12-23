"""Test Vitality advisory presentation preserves independent evidence dimensions."""
import unittest

from impact_test_evidence import analyzer_test_dimensions
import test_checkout_discovery as fixtures


class AnalyzerTestDimensions(unittest.TestCase):
    def test_registered_route_is_not_execution_or_fault_sensitivity(self):
        row = dict(state='COVERED', lanes=['script:package.json#smoke:fixture'])
        dimensions = analyzer_test_dimensions({'test-runner': row, 'statement-execution': 'UNKNOWN'})
        self.assertEqual(dimensions['registration'], 'WRITTEN_TEST_ROUTE_CANDIDATE')
        self.assertEqual(dimensions['reachability'], 'WRITTEN_ROUTE_ONLY')
        self.assertEqual(dimensions['execution']['state'], 'NOT_ESTABLISHED_BY_ANALYZER_VIEW')
        self.assertIsNone(dimensions['execution']['observedStatements'])
        self.assertEqual(dimensions['faultSensitivity'], 'NOT_ESTABLISHED_BY_ANALYZER_VIEW')
        self.assertEqual(dimensions['wholeClause'], 'UNKNOWN')
        self.assertEqual(row['state'], 'COVERED')

    def test_documentation_does_not_hide_written_native_discovery(self):
        row = dict(state='MANUAL_ONLY', writtenDiscoveryCandidates=['native-discover:dex-contracts:tools/dex:test*.py'])
        dimensions = analyzer_test_dimensions({'test-runner': row})
        self.assertEqual(dimensions['registration'], 'NATIVE_DISCOVERY_CANDIDATE')
        self.assertTrue(dimensions['documentedReferenceReported'])
        self.assertTrue(dimensions['nativeDiscoveryCandidate'])
        self.assertEqual(analyzer_test_dimensions({'test-runner': dict(state='MANUAL_ONLY')})['registration'],
                         'DOCUMENTED_REFERENCE_ONLY')
        self.assertEqual(analyzer_test_dimensions({'test-runner': dict(state='UNKNOWN')})['registration'],
                         'UNRESOLVED')

    def test_observed_statement_is_not_test_invocation_or_target_coverage(self):
        dimensions = analyzer_test_dimensions({'test-runner': dict(state='UNKNOWN'),
                                               'statement-execution': dict(observedStatements=4)})
        self.assertEqual(dimensions['execution']['state'], 'BOUND_STATEMENTS_OBSERVED')
        self.assertEqual(dimensions['execution']['observedStatements'], 4)
        self.assertEqual(dimensions['execution']['testInvocation'], 'NOT_ESTABLISHED_BY_ANALYZER_VIEW')
        self.assertEqual(dimensions['targetCoverage'], 'NOT_ESTABLISHED_BY_ANALYZER_VIEW')
        self.assertIsNone(analyzer_test_dimensions({'test-runner': 'NOT_APPLICABLE'}))


class AnalyzerCellPresentation(unittest.TestCase):
    setUp = fixtures.CheckoutDiscovery.setUp
    write = fixtures.CheckoutDiscovery.write
    commit = fixtures.CheckoutDiscovery.commit
    lookup = fixtures.CheckoutDiscovery.lookup

    def test_opt_in_advisory_cell_retains_raw_state_and_separates_coverage(self):
        result = self.lookup('advisory-cell', '--key', 'tests/player.test.js', '--analyzer-evidence')
        evidence = result['analyzerEvidence']
        self.assertEqual(evidence['test-runner']['state'], 'COVERED')
        self.assertEqual(evidence['testVitalityEvidence']['registration'], 'WRITTEN_TEST_ROUTE_CANDIDATE')
        self.assertEqual(evidence['testVitalityEvidence']['execution']['state'], 'NOT_ESTABLISHED_BY_ANALYZER_VIEW')
        self.assertEqual(result['qualification'], 'NOT_ASSESSED')
        plain = self.lookup('advisory-cell', '--key', 'tests/player.test.js')
        self.assertNotIn('analyzerEvidence', plain)


if __name__ == '__main__':
    unittest.main()
