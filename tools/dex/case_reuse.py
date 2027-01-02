"""Per-case carried passes inside Python unittest suites (loaded in observed Python children).

When a check reruns because part of its footprint changed, each unittest case still carries its own
last pass if nothing that case executed or read has changed: it is reported as a success without
running, and `DEX_CASES` says how many carried. Every case that does run records its own footprint:
the files whose functions it entered and the files it opened, plus every suite-level input: code run
outside a case (suite fixtures, shared setup), files read then, and all suite-level imports.
Class fixtures remain shared within their class. A test class is one unit: its cases carry only
together, since they share setup, state and order. Granularity is the file; module imports cannot
be assigned exclusively to cases calling into them, since others may read constants or aliases.
Actual cached imports and failed module lookups also contribute inputs. Arbitrary shared state
across independent test classes is not comprehensively tracked.
Needs Python 3.12+
(sys.monitoring); older interpreters simply run every case.
"""
import atexit, builtins, importlib, importlib.util, json, os, stat, sys, types

TOOL = 4  # sys.monitoring tool id 3 is the line observer.


def module_namespace(module):
    # Module subclasses can define __getattr__; read only the actual namespace.
    return object.__getattribute__(module, '__dict__') if isinstance(module, types.ModuleType) else {}


def module_origin(module):
    return module_namespace(module).get('__file__')


def requested_name(name, package_globals, level):
    if not level:
        return name
    supplied = package_globals if isinstance(package_globals, dict) else {}
    package = dict.get(supplied, '__package__')
    if package is None:
        spec = dict.get(supplied, '__spec__')
        if type(spec) is importlib.machinery.ModuleSpec:
            package = spec.parent
        else:
            package = dict.get(supplied, '__name__', '')
            if not dict.__contains__(supplied, '__path__'):
                package = package.rpartition('.')[0]
    if type(package) is not str or not package:
        raise ValueError('relative import origin unavailable')
    return importlib.util.resolve_name('.' * level + name, package)


def install():
    state, root = os.environ.get('DEX_CASE_STATE'), os.environ.get('DEX_OBSERVE_ROOT')
    if not state or not root or not hasattr(sys, 'monitoring'):
        return
    import unittest
    try:
        carry = set(json.load(open(os.path.join(state, 'carry.json'))))
    except (OSError, ValueError):
        carry = set()
    current, cases, counts = [''], {'': dict(files=set(), reads=set(), imports=set())}, dict(carried=0, ran=0)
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
        if r:  # A suite-level module body may supply values to any case.
            cases[current[0]]['imports' if code.co_name == '<module>' and not current[0] else 'files'].add(r)
        return m.DISABLE  # Re-armed at every case start, so each case sees its own first entries.

    def audit(event, args):
        if event != 'open' or not isinstance(args[0], str):
            return
        try:  # An audit hook must never raise: that would abort the open itself.
            if 'importlib' in sys._getframe(1).f_code.co_filename:
                return  # The module-body event records the import in its current scope.
        except ValueError:
            pass
        r = rel(args[0])
        if r:
            cases[current[0]]['reads'].add(r)

    import_capture_incomplete = [False]

    def remember_module(module):
        file = module_origin(module)
        if type(file) is str and (r := rel(file)):
            cases[current[0]]['files' if current[0] else 'imports'].add(r)

    def startup_probe():
        frame = sys._getframe(1)
        while frame is not None:
            if frame.f_code.co_name in ('execsitecustomize', 'execusercustomize') and \
                    frame.f_code.co_filename in ('<frozen site>', getattr(sys.modules.get('site'), '__file__', None)):
                return True
            frame = frame.f_back
        return False

    def remember_failed_lookup(name):
        if type(name) is not str or not name:
            raise ValueError('missing import name unavailable')
        if name in ('sitecustomize', 'usercustomize') and startup_probe():
            return  # site's own interpreter startup probe, not an import the check made.
        locations = sys.path
        parts = name.split('.')
        # For a missing child, Python searches the existing parent package,
        # not every unrelated top-level import directory.
        for depth in range(len(parts) - 1, 0, -1):
            parent = sys.modules.get('.'.join(parts[:depth]))
            if not isinstance(parent, types.ModuleType):
                continue
            remember_module(parent)
            package_paths = module_namespace(parent).get('__path__')
            if package_paths is not None:
                namespace_type = getattr(importlib._bootstrap_external, '_NamespacePath', None)
                if type(package_paths) is namespace_type:
                    # Read the path computed by the actual import attempt;
                    # iterating a namespace path could invoke discovery again.
                    package_paths = object.__getattribute__(package_paths, '_path')
                locations = package_paths
            break
        if type(locations) not in (list, tuple):
            raise ValueError('unsupported import search locations')
        reads, local, external_verified, unknown_entry = cases[current[0]]['reads'], False, 0, False
        home = os.path.normcase(os.path.abspath(root))
        for location in locations:
            if type(location) is not str:
                unknown_entry = True
                continue  # Non-string search entry cannot be proven outside the repository.
            path = os.path.abspath(location)
            normalized = os.path.normcase(path)
            if normalized != home and not normalized.startswith(home + os.sep):
                resolved = os.path.normcase(os.path.realpath(path))
                if resolved == home or resolved.startswith(home + os.sep):
                    raise ValueError('redirected import search location')
                external_verified += 1
                continue
            # A nonexistent search entry can become a package/directory/zip.
            # Its nearest existing ancestor's listing observes that creation.
            while True:
                resolved = os.path.normcase(os.path.realpath(path))
                if resolved != home and not resolved.startswith(home + os.sep):
                    raise ValueError('redirected import search location')
                try:
                    mode = os.stat(path).st_mode
                    break
                except (FileNotFoundError, NotADirectoryError):
                    ancestor = os.path.dirname(path)
                    if ancestor == path or os.path.normcase(path) == home:
                        raise ValueError('unavailable repository search location')
                    path = ancestor
            relative = os.path.relpath(path, root).replace(os.sep, '/')
            relative = '' if relative == '.' else relative
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError('unsupported import search location')
            reads.add('dir:' + relative if stat.S_ISDIR(mode) else relative)
            local = True
        if not local and (unknown_entry or external_verified == 0):
            reads.add('git:')  # Empty or unverified search context falls back fail-closed to git:.

    def observe_failed_lookup(error):
        try:
            remember_failed_lookup(error.name)
        except Exception:
            import_capture_incomplete[0] = True
    original_import = builtins.__import__
    original_import_module = importlib.import_module

    def observed_import(name, globals=None, locals=None, fromlist=(), level=0):
        try:
            module = original_import(name, globals, locals, fromlist, level)
        except ModuleNotFoundError as error:
            observe_failed_lookup(error)
            raise
        try:
            remember_module(module)
            # __import__('pkg.child') returns pkg; the requested child may be
            # cached, so function-entry events will not identify its file.
            if type(name) is not str or type(level) not in (int, bool):
                raise ValueError('unsupported import argument shape')
            remember_module(sys.modules.get(requested_name(name, globals, level)))
            namespace = module_namespace(module)
            base = namespace.get('__name__')
            if fromlist is not None and type(fromlist) not in (tuple, list):
                raise ValueError('unsupported fromlist shape')
            if type(base) is str:
                for item in fromlist or ():
                    if type(item) is not str:
                        raise ValueError('unsupported fromlist entry')
                    if item == '*':
                        # A star import can expose existing module objects.
                        for value in namespace.values():
                            if isinstance(value, types.ModuleType):
                                remember_module(value)
                    else:
                        child = sys.modules.get(base + '.' + item)
                        remember_module(child)
                        remember_module(namespace.get(item))
                        # FROM_IMPORT can raise after __import__ returned the
                        # package. An absent attribute may become a submodule.
                        if child is None and item not in namespace and '__path__' in namespace:
                            remember_failed_lookup(base + '.' + item)
        except Exception:
            import_capture_incomplete[0] = True
        return module

    def observed_import_module(name, package=None):
        try:
            module = original_import_module(name, package)
        except ModuleNotFoundError as error:
            observe_failed_lookup(error)
            raise
        try:
            remember_module(module)
        except Exception:
            import_capture_incomplete[0] = True
        return module

    builtins.__import__ = observed_import
    importlib.import_module = observed_import_module
    m.register_callback(TOOL, m.events.PY_START, started)
    m.set_events(TOOL, m.events.PY_START)
    sys.addaudithook(audit)
    original = unittest.TestCase.run

    def run(self, result=None):
        if not isinstance(result, unittest.TestResult):
            return original(self, result)  # pytest and direct calls bring their own result: run as usual.
        try:  # The test's own id() may be overridden; the observer never calls test code.
            prefix = f'{type(self).__module__}.{type(self).__qualname__}.'
            case = prefix + self._testMethodName
            # A test class is one qualification unit: its cases share setUpClass state and run order,
            # so they carry only together.
            unit = {prefix + name for name in unittest.TestLoader().getTestCaseNames(type(self))}
        except Exception:
            return original(self, result)
        if case in carry and unit <= carry:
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

    def scoped(original_hook, pick):  # Class fixtures belong to their own class's cases.
        def hook(self, test, result):
            cls = pick(test, result)
            if cls is None or current[0]:
                return original_hook(self, test, result)
            key = f'class:{cls.__module__}.{cls.__qualname__}'
            current[0] = key
            cases.setdefault(key, dict(files=set(), reads=set()))
            m.restart_events()
            try:
                return original_hook(self, test, result)
            finally:
                current[0] = ''
        return hook

    suite = unittest.suite.TestSuite
    if hasattr(suite, '_handleClassSetUp') and hasattr(suite, '_tearDownPreviousClass'):
        suite._handleClassSetUp = scoped(suite._handleClassSetUp, lambda test, result: type(test))
        suite._tearDownPreviousClass = scoped(suite._tearDownPreviousClass,
                                              lambda test, result: getattr(result, '_previousTestClass', None))

    @atexit.register
    def dump():
        rows = {k: dict(files=sorted(v['files']), reads=sorted(v['reads']), imports=sorted(v.get('imports', ())),
                        outcome=v.get('outcome'))
                for k, v in cases.items()}
        with open(os.path.join(state, f'cases-{os.getpid()}.json'), 'w') as fh:
            json.dump(dict(cases=rows, importCaptureIncomplete=import_capture_incomplete[0], **counts), fh)
