"""Lexical module scope and explicit built-in exception import identities."""
import ast
import copy
from relationships import python_binding_obscured
from unittest_observations import exception_identity


def _module_scope(tree):
    # Keep module declarations and imports. Only bodies of ordinary top-level
    # definitions are separate lexical scopes. Defaults and decorators still run.
    body = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stmt = copy.copy(stmt)
            stmt.body = []
        body.append(stmt)
    module = ast.Module(body=body, type_ignores=[])
    return module


def method_scope(tree):
    """Ignore sibling locals while preserving module-wide writes."""
    return tree if any(isinstance(n,ast.Global) for n in ast.walk(tree)) else _module_scope(tree)


def _mutation_names(call):
    """Fence literal attribute writers, including bound and unbound special methods."""
    fn = call.func
    name = getattr(fn, 'id', getattr(fn, 'attr', None))
    if isinstance(fn, ast.Call) and getattr(fn.func, 'id', getattr(fn.func, 'attr', None)) == 'getattr':
        name = getattr(fn.args[1], 'value', None) if len(fn.args) >= 2 else None
    if name in ('setattr', 'delattr'):
        indices = (1,)
    elif name in ('__setattr__', '__delattr__'):
        indices = (0, 1)
    else:
        return set()
    names = {arg.value for i, arg in enumerate(call.args) if i in indices
             and isinstance(arg, ast.Constant) and isinstance(arg.value, str)}
    return names or {None}


def module_names(tree, target):
    """Cache module-level exception identities independently of sibling method locals."""
    masked = set()
    writes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            masked.update(node.names)
        elif isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            writes.add(node.attr)
        elif isinstance(node, ast.Call):
            writes.update(_mutation_names(node))
    module = _module_scope(tree)
    origins = {}
    for stmt in tree.body:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            for alias in stmt.names:
                origins[alias.asname or alias.name.split('.')[0]] = (stmt, alias.name)
    cache = {}

    def lookup(name, line):
        local, dot, attr = name.partition('.')
        origin, symbol = origins.get(local, (None, local))
        if local in masked or origin and origin.lineno >= line:
            return None
        if name not in cache:
            if (not dot and isinstance(origin, ast.Import) and symbol == 'builtins'
                    and sum((a.asname or a.name.split('.')[0]) == local for a in origin.names) == 1
                    and not python_binding_obscured(module, local, origin)):
                cache[name] = ('module', local)
            elif (not dot and isinstance(origin, ast.ImportFrom) and not origin.level
                  and origin.module == target and not python_binding_obscured(module,local,origin)):
                # Preserve the import spelling. The relationship owner revalidates
                # source, import identity and target scope at the actual call site.
                cache[name] = ('symbol', local)
            elif (None not in writes and (attr or symbol) not in writes
                  and exception_identity(module, name, line) == 'SPECIFIC'):
                cache[name] = ('exception', attr or symbol)
            elif not dot and symbol in ('Exception','BaseException') and exception_identity(module,name,line)=='BROAD':
                cache[name] = ('broad',symbol)
            else:
                cache[name] = None
        return cache[name]
    def imported(method, stmt, external):
        """Only a direct, unique builtins binding may start a new local trail."""
        if len(stmt.names) != 1 or stmt not in method.body:
            return {}
        alias = stmt.names[0]
        local = alias.asname or alias.name
        if local in external or local in masked or python_binding_obscured(method, local, stmt):
            return {}
        if isinstance(stmt, ast.Import) and alias.name == 'builtins':
            return {local: ('local_module', local)}
        if (isinstance(stmt, ast.ImportFrom) and stmt.module == 'builtins' and not stmt.level
                and None not in writes and alias.name not in writes and exception_identity(method, local, stmt.lineno+1) == 'SPECIFIC'):
            return {local: ('exception', alias.name)}
        return {}

    def member(method, name, attr, line):
        if None not in writes and attr not in writes and exception_identity(method, name+'.'+attr, line) == 'SPECIFIC':
            return ('exception', attr)
        return None

    return lookup, imported, member
