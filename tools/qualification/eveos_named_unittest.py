"""Optional named evidence from the stock DEX unittest discovery run."""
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


def _write_outcomes(directory, result, names):
    # Load the existing terminal-correspondence implementation after discovery;
    # do not move unittest's import path or perform a second discovery.
    from runtime_python_trace import completed_named_outcomes

    outcomes = completed_named_outcomes(names, result)
    if outcomes is None:
        return
    payload = dict(schema=SCHEMA, logicalArgv=LOGICAL_ARGV, testsRun=result.testsRun,
                   outcomes=outcomes)
    raw = (json.dumps(payload, sort_keys=True, separators=(',', ':')) + '\n').encode()
    if len(raw) <= BYTE_LIMIT:
        with (directory / ARTIFACT).open('xb') as stream:
            stream.write(raw)


def _optional_runner(directory):
    observed = optional_unittest_result_type(LIMIT)

    class NamedRunner(unittest.TextTestRunner):
        def run(self, suite):
            try:
                names = _discovered_names(suite, observed.evidence_identity)
            except Exception:
                names = None
            if names is not None:
                self.resultclass = observed
                self.durations = 12  # Print the stock timer's bounded ranking in this owned gate log.
            result = super().run(suite)
            if names is not None:
                try:
                    _write_outcomes(directory, result, names)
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
