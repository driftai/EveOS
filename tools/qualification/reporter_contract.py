"""Strict verdict parsing; never depend on Node's terminal-dependent default reporter."""
import re

KEYS = ('tests', 'suites', 'pass', 'fail', 'cancelled', 'skipped', 'todo')


def verify_tap(log, expected):
    rows = re.findall(r'^# (tests|suites|pass|fail|cancelled|skipped|todo) ([0-9]+)[ \t]*\r?$', log, re.M)
    counts = dict((key, int(value)) for key, value in rows)
    required = dict(zip(KEYS, (expected, 0, expected, 0, 0, 0, 0)))
    verdicts = re.findall(r'^(ok|not ok) ([0-9]+)(?:[ \t]+[^\r\n]*)?\r?$', log, re.M)
    plans = re.findall(r'^1\.\.([0-9]+)[ \t]*\r?$', log, re.M)
    if not (log.startswith('TAP version 13') and len(rows) == len(KEYS)
            and counts == required and plans == [str(expected)]
            and verdicts == [('ok', str(i)) for i in range(1, expected+1)]):
        raise RuntimeError('Explicit TAP verdict/count drift')
    if re.search(r'^ok [0-9]+.*#\s*(?:SKIP|TODO)\b', log, re.M | re.I):
        raise RuntimeError('Unexpected TAP skip/todo')
    return counts


def verify_spec(log, expected):
    rows = re.findall(r'^\u2139 (tests|suites|pass|fail|cancelled|skipped|todo) ([0-9]+)[ \t]*\r?$', log, re.M)
    counts = dict((key, int(value)) for key, value in rows)
    if len(rows) != len(KEYS) or counts != dict(zip(KEYS, (expected, 0, expected, 0, 0, 0, 0))):
        raise RuntimeError('Prior spec reporter counts drift')
    if len(re.findall(r'^\u2714 ', log, re.M)) != expected or re.search(r'^[\u2716\u2718] ', log, re.M):
        raise RuntimeError('Prior spec reporter verdict drift')
    return counts


def self_test():
    tap = 'TAP version 13\nok 1 - a\nok 2 - b\n1..2\n# tests 2\n# suites 0\n# pass 2\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n'
    assert verify_tap(tap, 2)['pass'] == 2
    assert verify_tap(tap.replace('\n', '\r\n'), 2)['pass'] == 2
    for invalid in (tap.replace('# fail 0\n', ''), tap+'# pass 2\n', tap.replace('ok 2', 'not ok 2'), tap.replace('# fail 0', '# fail 1'), tap.replace('# skipped 0', '# skipped 1'), tap.replace('ok 2 - b','ok 2 - b # SKIP'), tap.replace('1..2','1..3'), tap.replace('ok 2','ok 1'), tap.replace('# todo 0','# todo 1'), tap.replace('# cancelled 0','# cancelled 1')):
        try: verify_tap(invalid, 2)
        except RuntimeError: continue
        raise AssertionError('Invalid TAP accepted')
    return 12

if __name__ == '__main__':
    print('REPORTER_CONTRACT_PASS', self_test())
