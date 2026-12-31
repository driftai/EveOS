"""Single DEX unittest discovery with isolated Git fixtures and optional named evidence."""
import hashlib
from inspect import getattr_static
import json
import os
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]


DISCOVERY = ('discover', '-s', 'tools/dex', '-q')
LOGICAL_ARGV = ('python', '-B', '-m', 'tools.qualification.eveos_named_unittest', *DISCOVERY)
ARTIFACT = 'dex-named-unittest-outcomes.json'
SCHEMA = 'eveos.dex.named-unittest-outcomes.v2'
LIMIT = 4096
BYTE_LIMIT = 1024 * 1024


def optional_unittest_result_type(limit):
    """Observe standard result callbacks without changing the test runner's disposition."""
    from inspect import getattr_static
    from unittest import TestCase, TextTestResult
    from weakref import ref
    class QualificationResult(TextTestResult):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            self.started, self.passed, self._entries = [], [], {}
            self.evidence_invalid = False

        @staticmethod
        def evidence_identity(case):
            if (type(cls := type(case)) is not type or getattr_static(case, 'id', None) is not TestCase.id
                    or getattr_static(case, '__getattribute__', None) is not object.__getattribute__
                    or getattr_static(case, '__getattr__', None) is not None
                    or getattr_static(case, '__class__', None) is not object.__dict__['__class__']):
                raise ValueError('Nonstandard testcase identity machinery')
            parts = cls.__module__, cls.__qualname__, getattr_static(case, '_testMethodName', None)
            if any(type(part) is not str for part in parts): raise ValueError('Nonstandard testcase identity components')
            return '.'.join(parts)

        def _observe(self, case, start=False):
            if self.evidence_invalid: return None
            try:
                name = self.evidence_identity(case)
                if start:
                    if len(self._entries) >= limit or id(case) in self._entries:
                        raise ValueError('Duplicate or unbounded testcase identity')
                    self._entries[id(case)] = ref(case), name
                    self.started.append(name)
                else:
                    original, expected = self._entries[id(case)]
                    if original() is not case or name != expected:
                        raise ValueError('Testcase identity changed after start')
                return name
            except Exception:  # Only optional evidence collection; never catch the unittest callback.
                self.evidence_invalid = True
                return None

        def evidence_case_id(self, case):
            return self._entries[id(case)][1]

        def startTest(self, case):
            self._observe(case, start=True)
            super().startTest(case)

        def stopTest(self, case):
            super().stopTest(case)
            if getattr(self, 'git_guard', None):
                self.git_guard()

        def addSuccess(self, case):
            if (name := self._observe(case)) is not None:
                self.passed.append(name)
            super().addSuccess(case)

        def addSkip(self, case, reason):
            self._observe(case)
            super().addSkip(case, reason)

        def addExpectedFailure(self, case, error):
            self._observe(case)
            super().addExpectedFailure(case, error)

    return QualificationResult

def seal_named_unittest_artifact(directory):
    """Bind optional bytes in the already-owned child directory, not their meaning."""
    name, limit = ARTIFACT, BYTE_LIMIT
    path = (directory / name).absolute()
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            return None
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
    except (OSError, RuntimeError):
        return None
    return dict(name=name, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()) if 0 < len(raw) <= limit else None


def _discovered_names(suite, identify):
    names, stack, seen = [], [(suite, 0)], set()
    while stack:
        item, depth = stack.pop()
        if type(item) is unittest.TestSuite:
            children = getattr_static(item, '_tests', None)
            if (depth >= 16 or id(item) in seen or type(children) is not list
                    or len(children) + len(stack) + len(names) > LIMIT):
                raise ValueError('Unbounded unittest discovery population')
            seen.add(id(item))
            stack.extend((test, depth + 1) for test in reversed(children))
        elif any(cls is unittest.TestCase for cls in type.__dict__['__mro__'].__get__(type(item))):
            names.append(identify(item))
        else:
            raise ValueError('Unexpected unittest discovery member')
    if (not 0 < len(names) <= LIMIT or len(set(names)) != len(names)
            or not all(0 < len(name) <= 512 and name.isprintable() for name in names)):
        raise ValueError('Invalid unittest discovery identities')
    return names


def execution_directory(value):
    if not value:
        return None
    directory = Path(value)
    expected = ROOT / 'data/runtime/smoke-results/timed-qualification'
    if not (directory.is_absolute() and directory.parent.parent == expected
            and directory.name == 'dex-contracts.child-reports'
            and re.fullmatch(r'affected-[0-9]{8}T[0-9]{12}Z', directory.parent.name)):
        return None
    return directory if directory.resolve(strict=True) == directory and directory.is_dir() else None


# Reviewed private Git histories only, heaviest first. Browser, service and unknown
# modules stay together in the original interpreter. Never split a module fixture.
_ISOLATED = tuple('test_' + name for name in """
ledger_depth_three current_asset_audit ledger_merge_lineage ledger structural_measurement producer_batches
qualification_event_bus ledger_derived_lineage scoped_review_read review_workbench review_pack dex
ledger_conflicts review_pack_measurement assessment qualification_evidence qualification_log_evidence
governed_subjects bulk_assessment identity_issuance admission_registry historical_qualification_evidence
""".split())


def _native_git_guard():
    """CPython on Windows drops empty native values when patch.dict restores os.environ."""
    if os.name != 'nt':
        return None
    keys = [key for key, value in os.environ.items()
            if not value and re.fullmatch(r'GIT_CONFIG_VALUE_[0-9]+', key)]
    if not keys:
        return None
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)

    def restore():
        for key in keys:
            # Only repair the empty -> missing CRT discrepancy. Never rewrite a
            # configured value or resurrect a key removed from the Python mapping.
            if os.environ.get(key) != '':
                continue
            ctypes.set_last_error(0)
            if not kernel.GetEnvironmentVariableW(key, None, 0) and ctypes.get_last_error() == 203:
                if not kernel.SetEnvironmentVariableW(key, ''):
                    raise ctypes.WinError(ctypes.get_last_error())
    return restore


class _CaseDescription(str):
    def shortDescription(self):
        return None


def _terminals(names, result):
    # Optional attribution cannot turn a passing unittest run into a failure.
    try:
        from runtime_python_trace import completed_named_outcomes
        return completed_named_outcomes(names, result)
    except Exception:
        return None


def _run_module(suite, names):
    """Run the already discovered suite. No second discovery or test-name lookup."""
    from io import StringIO
    from time import monotonic
    start = monotonic()
    result = optional_unittest_result_type(LIMIT)(StringIO(), False, 0)
    result.git_guard = _native_git_guard()
    suite(result)
    # Cases may own closed files or callbacks. Return only text to the stock reporter.
    details = {field: [(_CaseDescription(str(case)), text) for case, text in getattr(result, field)]
               for field in ('errors', 'failures', 'skipped', 'expectedFailures')}
    details['unexpectedSuccesses'] = [_CaseDescription(str(case)) for case in result.unexpectedSuccesses]
    if hasattr(result, 'collectedDurations'):
        details['collectedDurations'] = result.collectedDurations
    return result.testsRun, details, _terminals(names, result), monotonic() - start


def _partition(suite, identify):
    local, workers, seen = [], [], set()
    for group in suite:
        if type(group) is not unittest.TestSuite or not group.countTestCases():
            local.append(group)
            continue
        names = _discovered_names(group, identify)
        modules = {name.split('.', 1)[0] for name in names}
        if modules & seen:
            return None  # Never split a module across two processes.
        seen.update(modules)
        module = names[0].split('.', 1)[0]
        if len(modules) == 1 and module in _ISOLATED:
            workers.append((_ISOLATED.index(module), group, names))
        else:
            local.append(group)
    if not workers:
        return None
    serial = unittest.TestSuite(local)
    return serial, _discovered_names(serial, identify) if serial.countTestCases() else [], sorted(workers)


def _parallel_suite(parts, workers, terminals):
    from concurrent.futures import ProcessPoolExecutor
    import multiprocessing
    from time import monotonic
    serial, local_names, groups = parts

    def execute(result):
        started = monotonic()
        worker_seconds = 0
        with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context('spawn')) as pool:
            jobs = [pool.submit(_run_module, group, names) for _, group, names in groups]
            serial(result)
            local_seconds = monotonic() - started
            if local_names:
                terminals.append(_terminals(local_names, result))
            for (_, _, names), job in zip(groups, jobs):
                count, details, proof, seconds = job.result()
                worker_seconds += seconds
                for field, rows in details.items():
                    getattr(result, field).extend(rows)
                result.testsRun += count
                if count != len(names) and result.wasSuccessful():
                    raise RuntimeError('Incomplete isolated unittest module: ' + names[0])
                terminals.append(proof)
        print(f'DEX_ISOLATED modules={len(groups)} workers={workers} localSeconds={local_seconds:.2f} '
              f'workerSeconds={worker_seconds:.2f} wallSeconds={monotonic()-started:.2f}', file=sys.stderr)
    return execute


def _write_outcomes(directory, result, names, terminals):
    if not result.wasSuccessful() or result.testsRun != len(names) or any(not part for part in terminals):
        return
    outcomes = {name: state for part in terminals for name, state in part.items()}
    if set(outcomes) != set(names) or sum(map(len, terminals)) != len(names):
        return
    payload = dict(schema=SCHEMA, logicalArgv=LOGICAL_ARGV, testsRun=result.testsRun,
                   outcomes=outcomes)
    raw = (json.dumps(payload, sort_keys=True, separators=(',', ':')) + '\n').encode()
    if len(raw) <= BYTE_LIMIT:
        with (directory / ARTIFACT).open('xb') as stream:
            stream.write(raw)


def _optional_runner(directory, *, workers=None):
    observed = optional_unittest_result_type(LIMIT)
    if workers is None:
        workers = min(3, (os.cpu_count() or 1) - 1) if os.name == 'nt' else 0

    class NamedRunner(unittest.TextTestRunner):
        def _makeResult(self):
            result = super()._makeResult()
            result.git_guard = _native_git_guard()
            return result

        def run(self, suite):
            parts, terminals = None, []
            try:
                names = _discovered_names(suite, observed.evidence_identity)
                if workers and not self.failfast:
                    parts = _partition(suite, observed.evidence_identity)
            except Exception:
                names = None
            if names is not None:
                self.resultclass = observed
                self.durations = 12  # Print the stock timer's bounded ranking in this owned gate log.
            result = super().run(_parallel_suite(parts, workers, terminals) if parts else suite)
            if names is not None:
                try:
                    if not parts:
                        terminals.append(_terminals(names, result))
                    _write_outcomes(directory, result, names, terminals)
                except Exception:
                    pass  # This optional evidence never changes unittest disposition.
            return result

    return NamedRunner


def main():
    if tuple(sys.argv[1:]) != DISCOVERY:
        raise SystemExit('Unsupported named DEX discovery command')
    try:
        directory = execution_directory(os.environ.get('EVEOS_TIMED_CHILD_REPORT_DIR'))
    except (OSError, RuntimeError, ValueError):
        directory = None
    unittest.main(module=None, testRunner=_optional_runner(directory) if directory else None)


if __name__ == '__main__':
    main()
