from copy import deepcopy

import pytest

from tests.w3c.audit import ci_blockers


def reports():
    test = {'id': 'urn:xml', 'manifest': 'xml.ttl', 'status': 'failed',
            'reason': 'known mismatch', 'action_sha256': 'fixture'}
    suite = {'category': 'syntax', 'rdf_version': 'rdf11', 'format': 'xml',
             'tests': [test], 'total': 1,
             'counts': {'passed': 0, 'failed': 1, 'unsupported': 0, 'error': 0}}
    report = {'snapshot': 'pin', 'execution_profile': 'default', 'suites': [suite]}
    baseline = {'snapshots': ['pin'], 'failures': [
        {'execution': ['syntax', 'rdf11', 'xml', 'urn:xml', 'xml.ttl', 0],
         'reason': test['reason'], 'action_sha256': 'fixture', 'result_sha256': None}]}
    return report, baseline


def test_ci_keeps_known_failure_in_report():
    report, baseline = reports()
    original = deepcopy(report)
    assert ci_blockers(report, baseline) == []
    assert report == original


@pytest.mark.parametrize('change', ['fixture', 'reason', 'error', 'unsupported', 'profile', 'probe', 'suite', 'snapshot'])
def test_ci_blocks_unexpected_results(change):
    report, baseline = reports()
    suite = report['suites'][0]
    test = suite['tests'][0]
    if change == 'fixture':
        test['action_sha256'] = 'new bytes'
    elif change == 'reason':
        test['reason'] = 'different failure'
    elif change in ('error', 'unsupported'):
        test['status'] = change
        suite['counts'].update(failed=0, **{change: 1})
    elif change == 'profile':
        report['execution_profile'] = 'legacy-w3c-xml'
    elif change == 'probe':
        report['semantic_coverage'] = {'additional_probes': [{'status': 'failed'}]}
    elif change == 'suite':
        suite['suite_error'] = 'fixture missing'
    else:
        report['snapshot'] = 'new pin'
    assert ci_blockers(report, baseline)
