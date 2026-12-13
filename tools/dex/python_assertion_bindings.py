"""Bounded lexical provenance for written unittest assertions. Never executes input."""
import ast
import copy
from collections import defaultdict
from relationships import python_binding_obscured
from unittest_observations import exception_identity, written_rejection_operand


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


def _module_names(tree, target):
    """Cache module-level exception identities independently of sibling method locals."""
    masked = set()
    writes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            masked.update(node.names)
        elif isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            writes.add(node.attr)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id in {'setattr', 'delattr'} and len(node.args) > 1
              and isinstance(node.args[1], ast.Constant)):
            writes.add(node.args[1].value)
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
            elif ((attr or symbol) not in writes
                  and exception_identity(module, name, line) == 'SPECIFIC'):
                cache[name] = ('exception', attr or symbol)
            elif not dot and symbol in ('Exception','BaseException') and exception_identity(module,name,line)=='BROAD':
                cache[name] = ('broad',symbol)
            else:
                cache[name] = None
        return cache[name]
    return lookup


def _method_bindings(method, lookup, operands, guards, aliases):
    external = {name for node in method.body if isinstance(node, (ast.Global, ast.Nonlocal))
                for name in node.names}
    # A dormant nested nonlocal declaration is not a write. Invoking a
    # possible mutator below ends the proof for every captured binding.
    captured = {name for node in ast.walk(method) if isinstance(node, ast.Nonlocal) for name in node.names}
    external.update(name for node in ast.walk(method) if isinstance(node, ast.Global) for name in node.names)
    shadowed = {}

    def read(name, line, env):
        if name in env:
            return env[name]
        if name not in shadowed:
            shadowed[name] = name in external or python_binding_obscured(method, name)
        return None if shadowed[name] else lookup(name, line)

    def resolve(name, line, env):
        local, dot, attr = name.partition('.')
        value = read(local, line, env)
        if not dot:
            return value
        if value and value[0] == 'module':
            return lookup(value[1]+'.'+attr, line)
        return None

    def target_site(expr, env):
        name = expr.func if isinstance(expr, ast.Call) else expr
        if isinstance(name, ast.Name):
            bound = env.get(name.id)
            if bound and bound[0]=='symbol':
                aliases[expr.lineno,expr.col_offset] = bound[1]

    def simple_call(value):
        return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id not in {'exec', 'eval'} and not value.keywords
                and all(isinstance(arg, ast.Constant) for arg in value.args))

    def parallel(stmt, env):
        # All right operands are evaluated before any left name is rebound.
        targets, values = stmt.targets[0].elts, stmt.value.elts
        if (len(targets)!=len(values) or len(values)>16
                or any(not isinstance(t, ast.Name) or t.id in external for t in targets)):
            return {}
        if any(not isinstance(value, (ast.Name, ast.Constant))
               and not (simple_call(value) and not captured) for value in values):
            return {}
        incoming = {}
        for target,value in zip(targets,values):
            if isinstance(value,ast.Name):
                incoming[target.id] = read(value.id, value.lineno, env)
            elif simple_call(value):
                target_site(value,env)
                incoming[target.id] = ('reference',value)
            else:  # Validated constant.
                incoming[target.id] = None
        return incoming

    def walk(body, env, depth=0):
        # Missing means no reaching proof. None as the return value of walk
        # means this arm terminates and cannot reach the following assertion.
        if depth > 16:
            return {}
        previous = None
        for stmt in body:
            if isinstance(stmt, (ast.Return, ast.Raise)):
                return None
            if isinstance(stmt, ast.If):
                if not (isinstance(stmt.test, ast.Name) or
                        isinstance(stmt.test, ast.Attribute) and isinstance(stmt.test.value, ast.Name)):
                    env.clear()
                if isinstance(stmt.test,ast.Constant):
                    env = walk(stmt.body if stmt.test.value else stmt.orelse, {}, depth+1)
                    if env is None:
                        return None
                    previous = None
                    continue
                left = walk(stmt.body, env.copy(), depth+1)
                right = walk(stmt.orelse, env.copy(), depth+1)
                if left is None and right is None:
                    return None
                if left is None or right is None:
                    env = left if right is None else right
                else:
                    env = {k:v for k,v in left.items() if v is not None and right.get(k) == v}
            elif (isinstance(stmt,ast.Assign) and len(stmt.targets)==1 and isinstance(stmt.targets[0],ast.Tuple)
                  and isinstance(stmt.value,ast.Tuple)):
                env = parallel(stmt, env)
            elif (isinstance(stmt, ast.Assign) and len(stmt.targets)==1
                  and isinstance(target:=stmt.targets[0], ast.Name) and target.id not in external):
                value = stmt.value
                if isinstance(value, ast.Name):
                    bound = read(value.id, value.lineno, env)
                elif isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
                    bound = resolve(value.value.id+'.'+value.attr, value.lineno, env)
                elif isinstance(value, ast.Call):
                    target_site(value, env)
                    if not simple_call(value):
                        env.clear()
                    else:
                        # A separate call can change an earlier object's contents,
                        # but cannot replace a non-escaping local reference.
                        env = {key: ('reference', item[1]) if item and item[0]=='call' else item
                               for key,item in env.items() if key not in captured}
                    bound = ('call', value)
                else:
                    if not isinstance(value, ast.Constant):
                        env.clear()
                    bound = None
                env[target.id] = bound
                previous = value
                continue
            elif isinstance(stmt, ast.Try):
                normal = walk(stmt.body, env.copy(), depth+1)
                # Exceptions may arise before any assignment. Keep the normal
                # path only if every handler terminates before the next check.
                if stmt.orelse or any(not isinstance(h.body[-1],(ast.Return,ast.Raise)) for h in stmt.handlers):
                    normal = {}
                if stmt.finalbody:
                    # Finally also runs after exceptions and terminating paths.
                    # Only bindings established inside it are common proof.
                    env = walk(stmt.finalbody, {}, depth+1)
                else:
                    env = normal
                if normal is None or env is None:
                    return None
            elif (isinstance(stmt, ast.FunctionDef) and not stmt.decorator_list and not stmt.args.defaults
                  and not any(stmt.args.kw_defaults) and not stmt.returns and not getattr(stmt,'type_params',())
                  and not any(isinstance(n, ast.arg) and n.annotation for n in ast.walk(stmt.args))):
                env.pop(stmt.name, None)
            else:
                if rejection:=written_rejection_operand(stmt):
                    resolved = resolve(rejection[1], stmt.lineno, env)
                    if resolved and resolved[0] == 'exception':
                        # The context captures its expected class before entry.
                        # Only inert, resolved copies can precede the one call.
                        if isinstance(stmt,ast.With) and len(stmt.body)>1:
                            assigned = stmt.body[0]
                            rhs = assigned.value
                            updated = assigned.targets[0].id
                            if (updated in external or any(isinstance(n,ast.Name) and n.id==updated
                                                         for n in ast.walk(rejection[0]))
                                    or isinstance(rhs,ast.Name) and not read(rhs.id,rhs.lineno,env)):
                                env.clear()
                                continue
                        target_site(rejection[0],env)
                        guards.add(stmt)
                elif isinstance(stmt, ast.Expr) and isinstance(check:=stmt.value, ast.Call) and check.args:
                    _result_operand(check.args[0], stmt, env, previous, operands)
                env.clear()
            previous = None
        return env

    walk(method.body, {})


def _result_operand(actual, stmt, env, previous, operands):
    selector = 'whole binding'
    if (isinstance(actual, ast.Subscript) and isinstance(actual.slice, ast.Constant)
            and type(key:=actual.slice.value) in (str,int) and len(repr(key))<=42):
        actual = actual.value
        selector = f'literal field {key!r}'
    bound = env.get(actual.id) if isinstance(actual, ast.Name) else None
    if bound and (bound[0] == 'call' or bound[0]=='reference' and selector=='whole binding'):
        call = bound[1]
        if call is not previous:
            selector = 'retained '+selector
        operands[call.lineno,call.col_offset].append((stmt.lineno,None,f'local {selector}'))


def written_bindings(tree, cases, target):
    operands, guards = defaultdict(list), set()
    lookup = _module_names(tree,target)
    aliases = {}
    for cls in tree.body:
        if isinstance(cls, ast.ClassDef):
            for method in cls.body:
                if isinstance(method, ast.FunctionDef) and f'{cls.name}.{method.name}' in cases:
                    _method_bindings(method, lookup, operands, guards, aliases)
    return operands, guards, aliases
