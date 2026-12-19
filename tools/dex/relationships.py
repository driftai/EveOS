"""Conservative relationship candidates from tracked text, never executable imports."""
from pathlib import PurePosixPath
from collections import Counter
import ast
import posixpath
import re

def written_argparse_subcommand_options(steps, root, selectors):
    """Positive source-only fallback on a direct, literal child of a guarded argparse main."""
    if len(selectors)!=1 or not steps or len(steps)>160:
        return set()
    def assigned(node, owner, method):
        if (isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name)
                and isinstance(call:=node.value,ast.Call) and isinstance(call.func,ast.Attribute)
                and isinstance(call.func.value,ast.Name) and (call.func.value.id,call.func.attr)==(owner,method)):
            return node.targets[0].id,call
    parser=assigned(steps[0],'argparse','ArgumentParser')
    collection=assigned(steps[1],root,'add_subparsers') if len(steps)>1 else None
    if not parser or parser[0]!=root or not collection:
        return set()
    found=[(i,hit[0]) for i,node in enumerate(steps[2:],2)
           if (hit:=assigned(node,collection[0],'add_parser')) and len(hit[1].args)==1
           and isinstance(hit[1].args[0],ast.Constant) and hit[1].args[0].value==selectors[0]]
    if len(found)!=1:
        return set()
    start,receiver=found[0]
    owned={root,collection[0],receiver}
    for name in owned:
        if sum(isinstance(n,ast.Name) and n.id==name and isinstance(n.ctx,ast.Store)
               for step in steps for n in ast.walk(step))!=1:
            return set()
    if any(isinstance(n,ast.Name) and n.id in owned and isinstance(n.ctx,ast.Del)
           or isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id in owned and not isinstance(n.ctx,ast.Load)
           for step in steps for n in ast.walk(step)):
        return set()
    def argument(node):
        call=node.value if isinstance(node,ast.Expr) else None
        return call.args if (isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute)
            and isinstance(call.func.value,ast.Name) and (call.func.value.id,call.func.attr)==(receiver,'add_argument')) else ()
    flags=set()
    for step in steps[start+1:]:
        flags.update(v.value for v in argument(step) if isinstance(v,ast.Constant) and isinstance(v.value,str))
        if (isinstance(step,ast.For) and not step.orelse and isinstance(step.target,ast.Name)
                and isinstance(step.iter,ast.Tuple) and len(step.iter.elts)<=24 and len(step.body)==1
                and all(isinstance(x,ast.Constant) and isinstance(x.value,str) for x in step.iter.elts)):
            args=argument(step.body[0])
            if (len(args)==1 and isinstance(v:=args[0],ast.BinOp) and isinstance(v.op,ast.Add)
                    and isinstance(v.left,ast.Constant) and isinstance(v.left.value,str) and v.left.value.startswith('--')
                    and isinstance(v.right,ast.Name) and v.right.id==step.target.id):
                flags.update(v.left.value+x.value for x in step.iter.elts)
    return {flag for flag in flags if re.fullmatch(r'--[a-z][a-z0-9-]*',flag)}

JS = {'.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx'}
SUFFIXES = ('', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.json', '.py',
            '/index.js', '/index.ts', '/__init__.py')
# Literal references are candidates, not proofs of execution. No source snippets exported.
LITERAL = re.compile(r'''["']((?:\.{1,2}/|/|[\w.-]+/)[\w./@+ -]{1,300})["']''')
JS_MODULE = re.compile(r'''\b(?:from\s*|import\s*\(?\s*|require\s*\(\s*)["']([^"'\n]{1,300})["']''')
JS_CALL = re.compile(r'\b(?:import|require)\s*\(')
JS_LITERAL_ARGUMENT = re.compile(r'''\s*["'][^"'\n]{1,300}["']\s*(?:,|\))''')
JS_EXPORT = re.compile(r'(?m)^\s*export\s+(?:default\s+)?(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_$][\w$]*)')
MD_LINK = re.compile(r'\]\(([^\s)#]{1,300})(?:#[^)]*)?\)')
GENERIC = {'main','init','setup','run','start','stop','test','config','default','handler','index','render'}

# These patterns only produce candidate relationships. Scope, dispatch,
# service origin and indirect callers cannot be established lexically.
ROLE_CALLS = (
    ('event','write',re.compile(r'\bnew\s+CustomEvent\s*\(')),
    ('event','read',re.compile(r'\baddEventListener\s*\(')),
    ('browser-storage','write',re.compile(r'\b(?:window\.)?localStorage\.(?:setItem|removeItem)\s*\(')),
    ('browser-storage','read',re.compile(r'\b(?:window\.)?localStorage\.getItem\s*\(')),
)
ROLE_LITERAL = re.compile(r"""\s*(['"])([A-Za-z0-9_.:-]{1,160})\1\s*(?=[,)])""")
# Explicit classic-script global function roles. Lexical candidates only;
# comments, strings, dynamic dispatch and competing definitions remain uncertain.
GLOBAL_DEF = re.compile(r'\b(?:window|globalThis)\.([A-Za-z_$][\w$]{0,159})\s*=\s*(?:async\s+)?function\b')
GLOBAL_CALL = re.compile(r'\b(?:window|globalThis)\.([A-Za-z_$][\w$]{0,159})\s*(?:\?\.\s*)?\(')
GLOBAL_NATIVE = {'dispatchEvent','addEventListener','removeEventListener','fetch','setTimeout',
                 'clearTimeout','setInterval','clearInterval','requestAnimationFrame','cancelAnimationFrame'}
ROLE_LIMIT = 256
ROLE_EDGE_BUDGET = 100000

def literal_browser_roles(path, text):
    if PurePosixPath(path).suffix.lower() not in JS and not path.endswith('.js.part'):
        return set(), set()
    roles, flags = set(), set()
    for family, action, call in ROLE_CALLS:
        for occurrence in call.finditer(text):
            literal = ROLE_LITERAL.match(text, occurrence.end())
            if literal:
                roles.add((family, action, literal[2]))
            else:
                flags.add('computed-'+family+'-reference-candidate')
    definitions = {m.group(1) for m in GLOBAL_DEF.finditer(text)}
    calls = {m.group(1) for m in GLOBAL_CALL.finditer(text)} - GLOBAL_NATIVE
    roles.update(('global-function','write',name) for name in definitions)
    roles.update(('global-function','read',name) for name in calls)
    if definitions or calls: flags.add('global-function-lexical-candidate')
    return roles,flags

def connected_browser_roles(registry):
    """Join same-literal data producers and consumers with bounded coverage."""
    edges, unknown = set(), set()
    for (family, _), actors in sorted(registry.items()):
        readers, writers = actors['read'], actors['write']
        if (len(readers | writers)>ROLE_LIMIT or
                len(readers)*len(writers)+len(edges)>ROLE_EDGE_BUDGET):
            unknown.update(readers | writers)
            continue
        if family=='global-function' and len(writers)!=1:
            unknown.update(readers | writers)
            continue
        kind = {'event':'script-event-candidate','browser-storage':'shared-browser-storage-candidate',
                'global-function':'global-function-call-candidate'}[family]
        edges.update((reader,writer,kind) for reader in readers for writer in writers if reader!=writer)
    return edges,unknown

def resolve(paths, source, value, *, relative=False):
    if ':' in value or '\\' in value or '\x00' in value:
        return []
    parent = posixpath.dirname(source)
    if value.startswith('/'):
        bases = [value.lstrip('/')]
    elif value.startswith('.') or relative:
        bases = [posixpath.join(parent, value)]
    else:
        bases = [posixpath.join(parent, value), value]
    result = set()
    for base in bases:
        normal = posixpath.normpath(base)
        if normal == '..' or normal.startswith('../'):
            continue
        for suffix in SUFFIXES:
            candidate = normal + suffix
            if candidate in paths and candidate != source:
                result.add(candidate)
    return sorted(result)
def python_binding_obscured(scope, wanted, allowed=None, *, parameter=None, attributes=False):
    nodes=tuple(ast.walk(scope))
    def mutates(call):
        fn=call.func
        name=getattr(fn,'id',getattr(fn,'attr',None))
        if isinstance(fn,ast.Call) and getattr(fn.func,'id',None)=='getattr' and len(fn.args)>=2:
            name=getattr(fn.args[1],'value',None)
            if not isinstance(name,str): return True
        if name not in ('setattr','delattr','__setattr__','__delattr__'): return False
        if call.keywords or any(isinstance(a,ast.Starred) for a in call.args): return True
        return any(getattr(x,'id',None)==wanted for arg in (fn,*call.args[:1]) for x in ast.walk(arg))
    if attributes and any(mutates(n) for n in nodes if isinstance(n,ast.Call)):
        return True
    iterations={target for node in nodes if isinstance(node,ast.comprehension) for target in ast.walk(node.target)}
    parameters={parameter} if parameter is None else {parameter}|{arg for node in nodes if node is not scope
        and isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.Lambda)) for arg in ast.iter_child_nodes(node.args)
        if isinstance(arg,ast.arg)}
    for node in nodes:
        if (isinstance(getattr(node,'ctx',None),(ast.Store,ast.Del)) and node not in iterations
                and (getattr(node,'id',None)==wanted or attributes and isinstance(node,ast.Attribute)
                     and getattr(node.value,'id',None)==wanted)):
            return True
        if (isinstance(node,ast.arg) and node not in parameters and node.arg==wanted
                or isinstance(node,(ast.ExceptHandler,ast.MatchAs,ast.MatchStar,ast.FunctionDef,
                                    ast.AsyncFunctionDef,ast.ClassDef)) and node.name==wanted
                or isinstance(node,ast.MatchMapping) and node.rest==wanted):
            return True
        if node is not allowed and isinstance(node,(ast.Import,ast.ImportFrom)) and any(
                alias.name=='*' or (alias.asname or alias.name.split('.')[0])==wanted for alias in node.names):
            return True
    return False
def explicit_unittest_methods(text, *, additional_suites=None):
    """Written unittest checks, not test registration, invocation or outcome."""
    if len(text)>262144: return ()
    try:
        tree=ast.parse(text)
    except (SyntaxError, ValueError, RecursionError): return ()
    bindings = {}
    for wanted,expression in (('unittest','unittest.TestCase'),('TestCase','TestCase')):
        imports=[node for node in tree.body if (
            isinstance(node,ast.Import) and wanted=='unittest' and any(a.name==wanted and a.asname is None for a in node.names)
            or isinstance(node,ast.ImportFrom) and wanted=='TestCase' and node.level==0 and node.module=='unittest'
            and len(node.names)==1 and node.names[0].name==wanted and node.names[0].asname is None)]
        if wanted=='unittest' and (python_binding_obscured(tree,wanted,imports[0] if len(imports)==1 else None,attributes=True)
                or any(isinstance(n,ast.Import) and any(a.name.split('.')[0]=='unittest' and a.asname for a in n.names)
                       for n in ast.walk(tree))): return ()
        if (len(imports)==1 and sum((a.asname or a.name.split('.')[0])==wanted for a in imports[0].names)==1
                and not python_binding_obscured(tree,wanted,imports[0],attributes=wanted=='TestCase')):
            bindings[ast.dump(ast.parse(expression,mode='eval').body)]=imports[0].lineno
    cases=[]
    checks={'assertEqual','assertNotEqual','assertTrue','assertFalse','assertIsNone','assertIsNotNone',
            'assertIn','assertNotIn','assertRaises','assertRaisesRegex','assertIs','assertIsNot'}
    for node in tree.body:
        if (not isinstance(node,ast.ClassDef) or node.decorator_list or node.keywords
                or len(node.bases)!=1 or bindings.get(ast.dump(node.bases[0]),node.lineno)>=node.lineno):
            continue
        for method in node.body:
            if (not isinstance(method,ast.FunctionDef) or not method.name.startswith('test')
                    or method.decorator_list or not method.args.args or method.args.args[0].arg!='self'
                    or python_binding_obscured(method,'self',parameter=method.args.args[0])): continue
            calls,pending=[],list(method.body)
            while pending:
                stmt=pending.pop()
                if isinstance(stmt,ast.Expr): calls.append(stmt.value)
                elif isinstance(stmt,ast.With):
                    calls.extend(item.context_expr for item in stmt.items)
                    pending.extend(stmt.body)
                elif additional_suites: pending.extend(additional_suites(method,stmt))
            if any(isinstance(call,ast.Call) and isinstance(call.func,ast.Attribute)
                   and isinstance(call.func.value,ast.Name) and call.func.value.id=='self'
                   and call.func.attr in checks for call in calls):
                cases.append((node.name,method.name,method.lineno))
    return tuple(sorted(set(cases)))
def written_import_call_sites(expression):
    """Inspect calls in the current lexical expression, never an inner binding scope."""
    pending = [expression] if expression is not None else []
    calls = []
    for _ in range(256):
        if not pending:
            return calls
        node = pending.pop()
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name):
            calls.append(node)
        if isinstance(node,(ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)):
            # Only the first iterable is evaluated in the enclosing lexical scope.
            if node.generators and not node.generators[0].is_async:
                pending.append(node.generators[0].iter)
        elif isinstance(node,(ast.Call,ast.keyword,ast.BoolOp,ast.IfExp,ast.Tuple,ast.List,ast.Dict,ast.Set,
                              ast.Compare,ast.UnaryOp,ast.BinOp)):
            pending.extend(ast.iter_child_nodes(node))
    return calls if not pending else []
def bounded_written_calls(pools, limit):
    """Give an exact consumer one candidate before taking another from a dense one."""
    from itertools import islice, zip_longest
    return tuple(islice((record for group in zip_longest(*pools)
                         for record in group if record is not None),limit))

def explicit_python_calls(text, module, *, class_methods=False, loop_globals=False,
                          try_globals=False, guarded_locals=False, expression_sites=False, with_site=False, context_operand=None, method_scope=None, aliases=None):
    """Literal calls under explicitly supported, conservative lexical bindings."""
    if len(text)>262144:
        return ()
    try:
        tree=ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return ()

    def imports(body):
        return [(node,alias.name,alias.asname or alias.name) for node in body
                if isinstance(node,ast.ImportFrom) and node.level==0 and node.module==module
                for alias in node.names if alias.name!='*']

    def unambiguous(origin,local,scope):
        return (sum((alias.asname or alias.name)==local for alias in origin.names)==1
                and not python_binding_obscured(scope,local,origin))

    found=set()
    scope=method_scope(tree) if method_scope else tree
    globals_=[item for item in imports(tree.body) if unambiguous(item[0],item[2],scope)]
    functions=(ast.FunctionDef,ast.AsyncFunctionDef)
    callers=[(node.name,node) for node in tree.body if isinstance(node,functions)]
    nested=set()
    if expression_sites:
        outer_counts=Counter(name for name,_ in callers)
        for name,node in tuple(callers):
            if outer_counts[name]!=1 or node.decorator_list:
                continue
            inner=[child for child in node.body if isinstance(child,functions)]
            inner_counts=Counter(child.name for child in inner)
            for child in inner:
                if inner_counts[child.name]==1 and not child.decorator_list:
                    callers.append((f'{name}.{child.name}',child))
                    nested.add(child)
    if class_methods:
        callers.extend((f'{cls.name}.{node.name}',node) for cls in tree.body
                       if isinstance(cls,ast.ClassDef) and not cls.decorator_list
                       for node in cls.body if isinstance(node,functions) and not node.decorator_list)
    for caller_name,caller in callers:
        nonlocal_names={name for node in ast.walk(caller) if isinstance(node,(ast.Global,ast.Nonlocal))
                        for name in node.names} if guarded_locals else set()
        visible=globals_ if method_scope is None else [item for item in globals_
                 if caller not in nested and not python_binding_obscured(caller,item[2])]
        pending=[(caller.body,0,False,())]
        while pending:
            body,depth,uses_global,inherited=pending.pop()
            if depth>64:
                continue
            # Conditional imports stay in their direct statement list. Only
            # a distinct, unshadowed module binding propagates into opted-in blocks.
            scope=caller if not depth else ast.Module(body=body,type_ignores=[])
            local_bindings=[(origin,name,local) for origin,name,local in imports(body)
                            if caller not in nested and not uses_global and unambiguous(origin,local,scope)]
            external=visible if not depth or uses_global or expression_sites else ()
            calls=[]
            for stmt in body:
                value=stmt.value if isinstance(stmt,(ast.Expr,ast.Assign,ast.AnnAssign,ast.Return)) else None
                if context_operand is not None and (context:=context_operand(stmt)):
                    value=context[0]
                    if isinstance(value,ast.Name):
                        calls.append(value)
                        continue
                if expression_sites and isinstance(stmt,ast.If):
                    value=stmt.test
                if expression_sites:
                    calls.extend(written_import_call_sites(value))
                elif isinstance(value,ast.Call) and isinstance(value.func,ast.Name):
                    calls.append(value)
            for origin,name,local in (*external,*local_bindings,*inherited):
                for call in calls:
                    called=(aliases or {}).get((call.lineno,call.col_offset),call.id if isinstance(call,ast.Name) else call.func.id)
                    if called==local and call.lineno>origin.lineno:
                        found.add((caller_name,name,call.lineno,call.col_offset,origin.lineno) if with_site else (caller_name,name,call.lineno))
            for stmt in body:
                if isinstance(stmt,ast.If):
                    # Only imports preceding this branch can dominate a call within it.
                    earlier=tuple(binding for binding in local_bindings
                                  if guarded_locals and binding[2] not in nonlocal_names and binding[0].lineno<stmt.lineno
                                  and unambiguous(binding[0],binding[2],caller))
                    pending.extend((arm,depth+1,uses_global,(*inherited,*earlier))
                                   for arm in (stmt.body,stmt.orelse) if arm)
                elif loop_globals and isinstance(stmt,(ast.For,ast.AsyncFor)):
                    pending.extend((arm,depth+1,True,()) for arm in (stmt.body,stmt.orelse) if arm)
                elif (expression_sites or try_globals and not depth) and isinstance(stmt,ast.Try):
                    # Protected body only; no inference about exception or finally paths.
                    pending.append((stmt.body,depth+1,True,()))
    return tuple(sorted(found))

def python_direct_call_absence(owner, consumer, symbol, caller):
    """Bound a lexical negative to a unique caller and declared function, never runtime routing."""
    if not owner or not consumer or max(len(owner),len(consumer))>262144:
        return None
    functions=(ast.FunctionDef,ast.AsyncFunctionDef)
    try:
        module=ast.parse(consumer)
        definitions=ast.parse(owner).body
    except (SyntaxError,ValueError,RecursionError):
        return None
    if sum(isinstance(node,functions) and node.name==symbol for node in definitions)!=1:
        return None
    body=module.body
    if '.' in caller:
        cls,caller=caller.split('.',1)
        classes=[n for n in body if isinstance(n,ast.ClassDef) and n.name==cls]
        if len(classes)!=1:
            return None
        body=classes[0].body
    matches=[n for n in body if isinstance(n,functions) and n.name==caller]
    if len(matches)!=1:
        return None
    # A possible call outside the positive detector's grammar forces abstention.
    names={symbol}
    for node in ast.walk(module):
        if isinstance(node,ast.ImportFrom):
            for alias in node.names:
                if alias.name=='*':
                    return None
                if alias.name==symbol:
                    names.add(alias.asname or symbol)
    for node in ast.walk(matches[0]):
        if isinstance(node,ast.Name) and node.id in names:
            return None
        if isinstance(node,ast.Attribute) and node.attr in names:
            return None
        if isinstance(node,ast.Constant) and isinstance(node.value,str) and node.value in names:
            return None
    return dict(startLine=matches[0].lineno,endLine=matches[0].end_lineno,
                scope='NO_LITERAL_NAME_OR_IMPORT_ALIAS_REFERENCE_IN_CALLER')

def python_delegation_sites(owner, consumer, module):
    """Written same-module delegation to unique definitions; not runtime binding."""
    try:
        definitions = Counter(node.name for node in ast.parse(owner).body
                              if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)))
    except (SyntaxError,ValueError,RecursionError):
        return ()
    return tuple(site for site in explicit_python_calls(consumer,module,class_methods=True,try_globals=True,guarded_locals=True)
                 if definitions[site[1]]==1)


def inspect(path, text, paths, category):
    """Return resolved candidate edges, named capability hints and coverage flags."""
    suffix = PurePosixPath(path).suffix.lower()
    edges, names, flags = set(), set(), set()
    def add(value, kind, relative=False):
        found = resolve(paths, path, value, relative=relative)
        if len(found) > 1:
            flags.add('ambiguous-reference')
        if not found and value.startswith('.'):
            flags.add('unresolved-relative-reference')
        for dest in found:
            edges.add((dest, kind))
    if suffix == '.py':
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            flags.add('python-parse-unavailable')
        else:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith('_'):
                    names.add(node.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        add(alias.name.replace('.', '/'), 'python-import-candidate')
                elif isinstance(node, ast.ImportFrom):
                    module = (node.module or '').replace('.', '/')
                    prefix = ('./' + '../' * (node.level - 1)) if node.level else ''
                    if module:
                        add(prefix + module, 'python-import-candidate')
                    for alias in node.names:
                        if alias.name != '*':
                            add(prefix + (module+'/' if module else '') + alias.name, 'python-import-candidate')
                elif isinstance(node, ast.Call):
                    callee = node.func
                    if ((isinstance(callee, ast.Name) and callee.id in {'__import__', 'import_module'})
                            or (isinstance(callee, ast.Attribute) and callee.attr == 'import_module')):
                        flags.add('dynamic-module-reference-candidate')
            flags.add('python-static-only')
    elif suffix in JS or path.endswith('.js.part'):
        if any(not JS_LITERAL_ARGUMENT.match(text, match.end()) for match in JS_CALL.finditer(text)):
            flags.add('computed-module-reference-candidate')
        for match in JS_MODULE.finditer(text):
            call = JS_CALL.match(text, match.start())
            if call and not JS_LITERAL_ARGUMENT.match(text, call.end()):
                continue
            value = match[1]
            if value.startswith(('.', '/')):
                add(value, 'js-module-candidate')
        names.update(m[1] for m in JS_EXPORT.finditer(text))
        flags.add('javascript-lexical-only')
    else:
        flags.add('literal-only')
    kind = ('test-reference-candidate' if category == 'test-candidate' else
            'documentation-reference-candidate' if category == 'documentation' else 'literal-reference-candidate')
    for match in LITERAL.finditer(text):
        add(match[1], kind)
    if suffix == '.md':
        for match in MD_LINK.finditer(text):
            add(match[1], 'documentation-reference-candidate', relative=True)
    # Names are hints only; short/generic identifiers are deliberately excluded.
    keys = {re.sub(r'[^a-z0-9]', '', name.lower()) for name in names}
    keys = {key for key in keys if len(key) >= 6 and key not in GENERIC}
    return sorted(edges), sorted(keys), sorted(flags)
