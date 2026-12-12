"""Written unittest assertion operands and conservative expected exception bindings."""
import ast
import re


def exception_identity(tree, name, line):
    """Classify a written expectation, never its runtime value or exception origin."""
    import builtins
    from relationships import python_binding_obscured

    bindings = [(node, alias.name) for node in tree.body
                if isinstance(node, ast.ImportFrom) and not node.level
                for alias in node.names if (alias.asname or alias.name) == name]
    if len(bindings)>1:
        return 'UNKNOWN'
    origin, symbol = bindings[0] if bindings else (None, name)
    if python_binding_obscured(tree, name, origin):
        return 'UNKNOWN'
    if origin:
        if origin.lineno >= line or any(isinstance(n, ast.Name) and n.id == name and n.lineno <= origin.lineno
                                         for n in ast.walk(tree)):
            return 'UNKNOWN'
        if any(alias.name == '*' for alias in origin.names):
            return 'UNKNOWN'
        if origin.module == 'subprocess' and symbol == name == 'CalledProcessError':
            return 'SPECIFIC'
        if origin.module != 'builtins':
            return 'UNKNOWN'
    if symbol in ('BaseException','Exception'):
        return 'BROAD'
    cls = vars(builtins).get(symbol)
    if symbol != name or not isinstance(cls, type) or not issubclass(cls, BaseException):
        return 'UNKNOWN'
    return 'SPECIFIC'


def written_rejection_operand(stmt):
    """A written unittest rejection around one direct call or one named callable."""
    if isinstance(stmt,ast.With) and len(stmt.items)==1 and len(stmt.body)==1:
        item,=stmt.items
        if item.optional_vars is not None:
            return None
        ctx=item.context_expr
        body,=stmt.body
        if not isinstance(body,ast.Expr) or not isinstance(body.value,ast.Call):
            return None
        target,form=body.value,'context'
    elif isinstance(stmt,ast.Expr):
        ctx=stmt.value
        target,form=None,'callable'
    else:
        return None
    if (not isinstance(ctx,ast.Call) or not isinstance(ctx.func,ast.Attribute)
            or not isinstance(ctx.func.value,ast.Name) or ctx.func.value.id!='self'
            or ctx.func.attr not in {'assertRaises','assertRaisesRegex'}):
        return None
    count=2 if ctx.func.attr=='assertRaisesRegex' else 1
    if (len(ctx.args)<count or not isinstance(ctx.args[0],ast.Name)
            or ctx.args[0].id in {'BaseException','Exception'}):
        return None
    if form=='context':
        if len(ctx.args)!=count or ctx.keywords:
            return None
    else:
        reserved={None,'self','expected_exception'}|({'expected_regex'} if count==2 else set())
        if (len(ctx.args)<=count or not isinstance(target:=ctx.args[count],ast.Name)
                or any(kw.arg in reserved for kw in ctx.keywords)):
            return None
    name=ctx.args[0].id
    if ctx.func.attr=='assertRaisesRegex':
        pattern=ctx.args[1]
        if not isinstance(pattern,ast.Constant) or not isinstance(pattern.value,str) or not 0<len(pattern.value)<=160:
            return None
        try:
            re.compile(pattern.value)
        except (re.error,OverflowError,RecursionError):
            return None
        label=f'assertRaisesRegex({name}, {pattern.value!r})'
    else:
        label=f'assertRaises({name})'
    return target,name,label if form=='context' else f'{label} callable'


def written_literal_result_projection(stmt):
    """Bind an actual operand to the direct call result selected by literal keys."""
    if not isinstance(stmt, ast.Expr) or not isinstance(check:=stmt.value, ast.Call) or not check.args:
        return None
    if (not isinstance(func:=check.func, ast.Attribute) or not isinstance(func.value, ast.Name)
            or func.value.id!='self' or not func.attr.startswith('assert')):
        return None
    actual, keys = check.args[0], []
    while isinstance(actual, ast.Subscript):
        key = actual.slice
        if (len(keys)==4 or not isinstance(key, ast.Constant)
                or type(key.value) not in (str,int) or len(repr(key.value))>42):
            return None
        keys.append(repr(key.value))
        actual = actual.value
    if keys and isinstance(actual, ast.Call) and isinstance(actual.func, ast.Name):
        return actual, 'literal return path'+''.join(f'[{key}]' for key in reversed(keys))
    return None


def written_local_result_operands(tree, cases):
    """Bind an adjacent local assignment to an assertion's literal actual operand."""
    from collections import defaultdict

    operands=defaultdict(list)
    for cls in tree.body:
        if not isinstance(cls,ast.ClassDef):
            continue
        for method in cls.body:
            if not isinstance(method,ast.FunctionDef) or f'{cls.name}.{method.name}' not in cases:
                continue
            external={name for node in ast.walk(method) if isinstance(node,(ast.Global,ast.Nonlocal))
                      for name in node.names}
            for assign,assertion in zip(method.body,method.body[1:]):
                if (not isinstance(assign,ast.Assign) or len(assign.targets)!=1
                        or not isinstance(target:=assign.targets[0],ast.Name) or target.id in external
                        or not isinstance(call:=assign.value,ast.Call) or not isinstance(assertion,ast.Expr)
                        or not isinstance(check:=assertion.value,ast.Call) or not check.args):
                    continue
                actual=check.args[0]
                if isinstance(actual,ast.Name) and actual.id==target.id:
                    selector='whole binding'
                elif (isinstance(actual,ast.Subscript) and isinstance(actual.value,ast.Name)
                        and actual.value.id==target.id and isinstance(actual.slice,ast.Constant)
                        and type(key:=actual.slice.value) in (str,int) and len(repr(key))<=42):
                    selector=f'literal field {key!r}'
                else:
                    continue
                operands[call.lineno,call.col_offset].append((assertion.lineno,None,f'local {selector}'))
    return operands
