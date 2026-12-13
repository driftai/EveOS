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

def _expr(node, shape):
    return ast.dump(node)==ast.dump(ast.parse(shape,mode='eval').body)

def _assignment(statement):
    if (isinstance(statement,ast.Assign) and len(statement.targets)==1
            and isinstance(statement.targets[0],ast.Name)):
        return statement.targets[0].id,statement.value
    return None,None

def _unchanged(scope, name, assignment):
    """Require one lexical store, namely the explicit assignment."""
    return (not python_binding_obscured(ast.Module(body=[s for s in scope.body if s is not assignment],
                                                   type_ignores=[]),name,attributes=True)
            and not python_binding_obscured(assignment.value,name))


def _only_read_output(statements, name):
    """Reject aliases, writes and handing the output directory to other calls."""
    bundle=ast.Module(body=statements,type_ignores=[])
    parents={kid:node for node in ast.walk(bundle) for kid in ast.iter_child_nodes(node)}
    for use in (n for n in parents if isinstance(n,ast.Name) and n.id==name):
        dest=parents[use]
        reader=parents.get(dest)
        call=parents.get(reader)
        if (not isinstance(dest,ast.BinOp) or dest.left is not use or not isinstance(dest.op,ast.Div)
                or not isinstance(dest.right,ast.Constant) or dest.right.value not in ('impact.json','summary.json','cell-scorecard.jsonl')
                or not isinstance(reader,ast.Attribute) or reader.attr not in ('read_bytes','read_text')
                or not isinstance(call,ast.Call) or call.func is not reader):
            return False
    return True

def dex_cli_dispatches(text, module):
    """Resolve a direct written argparse branch and its exact imported run owner."""
    from documentation_observations import literal_cli_options, main_cli_prefix
    if len(text)>262144:
        return {}
    try:
        tree=ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    if not main_cli_prefix(tree.body)[0]:
        return {}
    main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
    parsed=[s for s in main.body if (hit:=_assignment(s))[0]=='args' and _expr(hit[1],'p.parse_args()')]
    if len(parsed)!=1 or not _unchanged(main,'args',parsed[0]):
        return {}
    commands=defaultdict(list)
    for node in main.body:
        while isinstance(node,ast.If):
            test=node.test
            if (isinstance(test,ast.Compare) and len(test.ops)==1 and isinstance(test.ops[0],ast.Eq)
                    and _expr(test.left,'args.command') and len(test.comparators)==1
                    and isinstance(token:=test.comparators[0],ast.Constant) and isinstance(token.value,str)):
                commands[token.value].append(node)
            node=node.orelse[0] if len(node.orelse)==1 else None
    results={}
    for token,nodes in commands.items():
        if len(nodes)!=1:
            continue
        branch=nodes[0]
        imported=[(s,a.asname or a.name) for s in branch.body if isinstance(s,ast.ImportFrom) and not s.level
                  and s.module==module for a in s.names if a.name=='run']
        if len(imported)!=1:
            continue
        owner,alias=imported[0]
        body=ast.Module(body=branch.body,type_ignores=[])
        if python_binding_obscured(body,alias,allowed=owner,attributes=True):
            continue
        calls=[]
        for stmt in branch.body:
            call=stmt.value if isinstance(stmt,(ast.Assign,ast.Expr)) else None
            if (isinstance(call,ast.Call) and isinstance(call.func,ast.Name) and call.func.id==alias
                    and call.lineno>owner.lineno and call.args and _expr(call.args[0],'args.repo')):
                calls.append(call)
        options=literal_cli_options(text,(token,)) if len(calls)==1 else None
        if options and {'--out','--repo','--ledger'}<=options[0]:
            results[token]=dict(importLine=owner.lineno,dispatchLine=calls[0].lineno)
    return results


def _cli_path(node, method, before):
    shape="Path(__file__).with_name('dex.py')"
    if _expr(node,shape):
        return True
    if not isinstance(node,ast.Name):
        return False
    choices=[s for s in method.body[:before] if (a:=_assignment(s))[0]==node.id and _expr(a[1],shape)]
    return len(choices)==1 and _unchanged(method,node.id,choices[0])


def _scorecard_suffix(statements, command):
    """Only known fixed-arity lineage options may extend the written argv."""
    arity={'--prior-branch-step':3,'--prior-replay-step':2}
    for stmt in statements:
        if (not isinstance(stmt,ast.For) or stmt.orelse or len(stmt.body)!=1
                or not isinstance(stmt.iter,ast.Name) or not isinstance(stmt.body[0],ast.Expr)
                or any(isinstance(n,ast.Name) and n.id==command for n in ast.walk(stmt.target))):
            return False
        call=stmt.body[0].value
        if (not isinstance(call,ast.Call) or not _expr(call.func,command+'.extend') or call.keywords
                or len(call.args)!=1 or not isinstance(values:=call.args[0],ast.List) or not values.elts
                or not isinstance(flag:=values.elts[0],ast.Constant) or not isinstance(flag.value,str)
                or arity.get(flag.value)!=len(values.elts)-1
                or any(not (isinstance(a,(ast.Name,ast.Constant)) or isinstance(a,ast.Call) and _expr(a.func,'str')
                            and len(a.args)==1 and isinstance(a.args[0],ast.Name) and not a.keywords) for a in values.elts[1:])):
            return False
    return True


def written_dex_cli_outputs(text, dispatches):
    """Bounded written relationships to JSON fields, not executed commands or effects."""
    from relationships import explicit_unittest_methods
    if len(text)>262144 or not dispatches or not (cases:=set(explicit_unittest_methods(text))):
        return ()
    tree=ast.parse(text)
    module=method_scope(tree)
    if any(python_binding_obscured(module,name) for name in ('str','__file__')): return ()
    for owner,origin in (('sys','import sys'),('subprocess','import subprocess'),('json','import json'),
                         ('Path','from pathlib import Path')):
        entries=[s for s in module.body if ast.dump(s)==ast.dump(ast.parse(origin).body[0])]
        if len(entries)!=1 or python_binding_obscured(module,owner,allowed=entries[0],attributes=True): return ()
    result=[]
    for cls in (n for n in tree.body if isinstance(n,ast.ClassDef)):
        for method in (n for n in cls.body if isinstance(n,ast.FunctionDef)
                       and (cls.name,n.name,n.lineno) in cases):
            if any(python_binding_obscured(method,name,attributes=True) for name in ('sys','subprocess','json','Path','str','__file__')):
                continue
            for i,stmt in enumerate(method.body):
                argv,values=_assignment(stmt)
                if (not isinstance(values,ast.List) or len(values.elts)<6 or not _unchanged(method,argv,stmt)
                        or not _expr(values.elts[0],'sys.executable') or not _expr(values.elts[1],"'-B'")
                        or not isinstance(flag:=values.elts[3],ast.Constant) or not isinstance(flag.value,str)
                        or flag.value not in dispatches or not isinstance(entry:=values.elts[2],ast.Call)
                        or not _expr(entry.func,'str') or len(entry.args)!=1 or entry.keywords
                        or not _cli_path(entry.args[0],method,i) or any(isinstance(n,ast.Starred) for n in values.elts)):
                    continue
                # Argparse accepts inline and abbreviated options unless disabled.
                options=[(j,node.value) for j,node in enumerate(values.elts[4:],4)
                         if isinstance(node,ast.Constant) and isinstance(node.value,str)
                         and node.value.startswith('--') and '--out'.startswith(node.value.split('=',1)[0])]
                if (len(options)!=1 or options[0][1]!='--out' or options[0][0]+1>=len(values.elts)
                        or not isinstance(directory:=values.elts[options[0][0]+1],ast.Call)):
                    continue
                if (not _expr(directory.func,'str') or directory.keywords or len(directory.args)!=1
                        or not isinstance(directory.args[0],ast.Name)):
                    continue
                dirname=directory.args[0].id
                assigned=[s for s in method.body[:i] if _assignment(s)[0]==dirname]
                if len(assigned)!=1 or not _unchanged(method,dirname,assigned[0]):
                    continue
                for j in range(i+1,min(i+5,len(method.body))):
                    receiver,run=_assignment(method.body[j])
                    between=method.body[i+1:j]
                    if (not isinstance(run,ast.Call) or not _expr(run.func,'subprocess.run') or len(run.args)!=1
                            or not _expr(run.args[0],argv) or receiver is None
                            or any(k.arg not in ('capture_output','text','timeout','check') for k in run.keywords)
                            or between and (flag.value!='scorecard' or not _scorecard_suffix(between,argv))):
                        continue
                    success=method.body[j+1:j+2]
                    if not success or not isinstance(success[0],ast.Expr) or not _expr(
                            success[0].value,f'self.assertEqual({receiver}.returncode, 0, {receiver}.stderr)'):
                        continue
                    for l,read in enumerate(method.body[j+1:j+15],j+1):
                        if not _only_read_output(method.body[j+1:l+1],dirname):
                            break
                        report,value=_assignment(read)
                        if not isinstance(value,ast.Call) or not _expr(value.func,'json.loads') or len(value.args)!=1 or value.keywords:
                            continue
                        for artifact in ('impact.json','summary.json'):
                            if not _expr(value.args[0],f"({dirname} / {artifact!r}).read_bytes()"):
                                continue
                            for check in method.body[l+1:l+6]:
                                if not _unchanged(ast.Module(body=method.body[l:l+6],type_ignores=[]),report,read):
                                    break
                                assertion=check.value if isinstance(check,ast.Expr) else None
                                if (not isinstance(assertion,ast.Call) or not _expr(assertion.func,'self.assertEqual')
                                        or len(assertion.args)!=2 or not isinstance(field:=assertion.args[0],ast.Subscript)
                                        or not _expr(field.value,report) or not isinstance(key:=field.slice,ast.Constant)
                                        or not isinstance(key.value,str) or not 0<len(key.value)<=80
                                        or any(isinstance(n,ast.Name) and n.id==report for n in ast.walk(assertion.args[1]))):
                                    if any(isinstance(n,ast.Name) and n.id==report for n in ast.walk(check)):
                                        break
                                    continue
                                result.append(dict(case=cls.name+'.'+method.name,command=flag.value,
                                    commandLine=run.lineno,artifact=artifact,field=key.value,assertionLine=assertion.lineno,
                                    **dispatches[flag.value]))
    return tuple(result[:12])
