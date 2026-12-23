"""Per-case carried passes inside Python unittest suites (loaded in observed Python children).

When a check reruns because part of its footprint changed, each unittest case still carries its own
last pass if nothing that case executed or read has changed: it is reported as a success without
running, and `DEX_CASES` says how many carried. Every case that does run records its own footprint:
the files whose functions it entered and the files it opened, plus the suite-level inputs no case
owns (files read while loading, modules imported that no case called into). Granularity is the file:
a case that only reads a constant from a module some other case calls into is the known gap. Needs Python 3.12+
(sys.monitoring); older interpreters simply run every case.
"""
import atexit, json, os, sys

TOOL = 4  # sys.monitoring tool id 3 is the line observer.


def install():
    state, root = os.environ.get('DEX_CASE_STATE'), os.environ.get('DEX_OBSERVE_ROOT')
    if not state or not root or not hasattr(sys, 'monitoring'):
        return
    import unittest
    try:
        carry = set(json.load(open(os.path.join(state, 'carry.json'))))
    except (OSError, ValueError):
        carry = set()
    current, cases, counts = [''], {'': dict(files=set(), reads=set())}, dict(carried=0, ran=0)
    prefix = root + os.sep
    m = sys.monitoring
    try:
        m.use_tool_id(TOOL, 'dex-cases')
    except ValueError:
        return

    def rel(path):
        full = os.path.abspath(path)
        return full[len(prefix):].replace(os.sep, '/') if full.startswith(prefix) else None

    def started(code, offset):
        r = rel(code.co_filename)
        if r:
            cases[current[0]]['files'].add(r)
        return m.DISABLE  # Re-armed at every case start, so each case sees its own first entries.

    def audit(event, args):
        if event != 'open' or not isinstance(args[0], str):
            return
        try:  # An audit hook must never raise: that would abort the open itself.
            if 'importlib' in sys._getframe(1).f_code.co_filename:
                return  # Source opened by an import is code, owned by whoever calls into it.
        except ValueError:
            pass
        r = rel(args[0])
        if r:
            cases[current[0]]['reads'].add(r)

    m.register_callback(TOOL, m.events.PY_START, started)
    m.set_events(TOOL, m.events.PY_START)
    sys.addaudithook(audit)
    original = unittest.TestCase.run

    def run(self, result=None):
        case = self.id()
        if not isinstance(result, unittest.TestResult):
            return original(self, result)  # pytest and direct calls bring their own result: run as usual.
        if case in carry:
            counts['carried'] += 1
            result.startTest(self)
            result.addSuccess(self)
            result.stopTest(self)
            return result
        before = len(result.failures) + len(result.errors) + len(getattr(result, 'skipped', []))
        current[0] = case
        cases[case] = dict(files=set(), reads=set())
        m.restart_events()
        try:
            return original(self, result)
        finally:
            after = len(result.failures) + len(result.errors) + len(getattr(result, 'skipped', []))
            cases[case]['outcome'] = 'pass' if after == before else 'fail'
            counts['ran'] += 1
            current[0] = ''

    unittest.TestCase.run = run

    @atexit.register
    def dump():
        rows = {k: dict(files=sorted(v['files']), reads=sorted(v['reads']), outcome=v.get('outcome'))
                for k, v in cases.items()}
        with open(os.path.join(state, f'cases-{os.getpid()}.json'), 'w') as fh:
            json.dump(dict(cases=rows, **counts), fh)
