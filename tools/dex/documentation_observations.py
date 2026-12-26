"""Exact destination evidence for a conservative subset of Markdown file links."""
from collections import Counter
import ast
from pathlib import PurePosixPath
import posixpath
import re

from markdown_fragments import ATX, BACKTICK, apply_fragments, document_lines, link_destinations
from markdown_npm_evidence import npm_examples
from relationships import written_argparse_subcommand_options
from snapshot import blob_prefixes
UNIT = 'literal-relative-markdown-file-destination'
CAP = 512 * 1024
COMMAND_LIMIT = 12
DEFERRED_OWNER_LIMIT = 12
PYTHON_COMMAND = re.compile(
    r'(?:python(?:3)?|py(?: -3(?:\.\d+)?)?)(?: -B)? (?P<path>tools/[A-Za-z0-9_./-]+\.py)(?P<args>(?: [^\x60]*)?)')
LONG_OPTION = re.compile(r'(?:^|[ \t])(--[a-z][a-z0-9-]*)(?=[ \t=]|$)')
OPTION_NAME = re.compile(r'--[a-z][a-z0-9-]*')
FIRST_SELECTOR = re.compile(r'^[ \t]*([a-z][a-z0-9-]{0,40})(?:[ \t]|$)')
BASIC_ARG_TYPES = frozenset({'int','str','float'})
SIMPLE_ARG = re.compile(r'(?:[^\s"]+="[^"]*"|"[^"]*"|[^\s"]+)(?=[ \t]|$)')
SHELL_AMBIGUITY = re.compile(r"""['$%^#<>&\\]|[\x00-\x08\x0a-\x1f]""")
DOC_VALUE = re.compile(r'(?<=[ \t])(?:<[A-Za-z][A-Za-z0-9 _.-]{0,95}>|"\$(?:HOME|PWD)(?:\\[A-Za-z0-9 _.()-]+)*")(?=[ \t]|$)')

def selector_chain(args):
    selectors=[]
    for _ in range(3):
        match=FIRST_SELECTOR.match(args)
        if not match:
            break
        selectors.append(match[1])
        args=args[match.end():]
    return tuple(selectors)


def guarded_module_options(body, selectors):
    """Positive declarations in a direct module guard with a literal flag loop."""
    if selectors or len(body)<2 or not isinstance(guard:=body[-1],ast.If) or guard.orelse:
        return None
    if ast.unparse(guard.test)!="__name__ == '__main__'" or len(guard.body)>32:
        return None
    if sum(ast.unparse(n)=='import argparse' for n in body if isinstance(n,ast.Import))!=1:
        return None
    nodes=list(ast.walk(ast.Module(body=body,type_ignores=[])))
    if sum(isinstance(n,ast.alias) and (n.asname or n.name)=='argparse' for n in nodes)!=1:
        return None
    if any(isinstance(n,ast.alias) and (n.name=='*' or (n.asname or n.name)=='__name__')
           or isinstance(n,ast.Name) and n.id in ('argparse','__name__') and not isinstance(n.ctx,ast.Load)
           or getattr(n,'name',None)=='argparse' and not isinstance(n,ast.alias)
           or isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id=='argparse'
           and not isinstance(n.ctx,ast.Load) for n in nodes):
        return None
    match guard.body:
        case [ast.Assign(targets=[ast.Name(id=root)],value=ast.Call(
                func=ast.Attribute(value=ast.Name(id='argparse'),attr='ArgumentParser'))), *rest]:
            pass
        case _: return None
    flags=set()
    for step in rest:
        if isinstance(step,ast.Assign) and ast.unparse(step.value)==root+'.parse_args()':
            return flags,False,True
        match step:
            case ast.For(target=ast.Name(id=key),iter=ast.Tuple(elts=items),body=[ast.Expr(value=call)],orelse=[]):
                if key==root or not 0<len(items)<=24 or any(not isinstance(x,ast.Constant)
                        or not isinstance(x.value,str) for x in items):
                    return None
                if not isinstance(call,ast.Call) or len(call.args)!=1 or ast.unparse(call.args[0])!="'--' + "+key:
                    return None
                values=['--'+x.value for x in items]
            case ast.Expr(value=ast.Call(args=[ast.Constant(value=str() as value)]) as call):
                values=[value]
            case _: return None
        if ast.unparse(call.func)!=root+'.add_argument' or any(not OPTION_NAME.fullmatch(v) for v in values):
            return None
        flags.update(values)

def written_options(steps, root, selectors):
    """Specialize only a bounded literal command loop. Never infer option absence."""
    if [ast.unparse(s) for s in steps[:2]] == ['import cli_extensions', 'if cli_extensions.fast_dispatch():\n    return']:
        steps = steps[2:]
    if len(selectors)!=1 or not 2<len(steps)<=160:
        return set()
    selected=selectors[0]
    match steps[1]:
        case ast.Assign(targets=[ast.Name(id=sub)]): pass
        case _: return set()
    candidates=[]
    for index,step in enumerate(steps[2:],2):
        match step:
            case ast.For(target=ast.Name(id=key),iter=ast.Tuple(elts=items),body=[first,*rest],orelse=[]):
                if not 0<len(items)<=24 or any(not isinstance(x,ast.Constant) or not isinstance(x.value,str) for x in items):
                    continue
                if selected not in [x.value for x in items]:
                    continue
                match first:
                    case ast.Assign(targets=[ast.Name(id=receiver)],value=ast.Call(
                            func=ast.Attribute(value=ast.Name(id=parent),attr='add_parser'),
                            args=[ast.Name(id=arg)],keywords=[])) if (parent,arg)==(sub,key):
                        pass
                    case _: continue
                if len({x.value for x in items})!=len(items) or len({key,receiver,root,sub})!=4:
                    return set()
                scoped=[ast.parse(f'{receiver} = {sub}.add_parser({selected!r})').body[0]]
                for stmt in rest:
                    match stmt:
                        case ast.If(test=ast.Compare(left=ast.Name(id=var),ops=[ast.Eq()],
                                comparators=[ast.Constant(value=str() as label)])) if var==key:
                            scoped.extend(stmt.body if label==selected else stmt.orelse)
                        case ast.Expr() | ast.Assign(): scoped.append(stmt)
                        case _: return set()
                if any(isinstance(n,ast.Name) and n.id==key and not isinstance(n.ctx,ast.Load)
                       for stmt in rest for n in ast.walk(stmt)):
                    return set()
                candidates.append((receiver,scoped))
            case ast.Assign(targets=[ast.Name(id=receiver)],value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id=parent),attr='add_parser'),
                    args=[ast.Constant(value=label)])) if (parent,label)==(sub,selected):
                if any(isinstance(n,ast.Name) and n.id==receiver and not isinstance(n.ctx,ast.Load)
                       for s in steps[:index] for n in ast.walk(s)):
                    return set()
                candidates.append((receiver,steps[index:]))
    if len(candidates)!=1:
        return set()
    receiver,scope=candidates[0]
    for name in (root,sub):
        if sum(isinstance(n,ast.Name) and n.id==name and not isinstance(n.ctx,ast.Load)
               for step in steps for n in ast.walk(step))!=1:
            return set()
    if any(isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id in (root,sub)
           and not isinstance(n.ctx,ast.Load) for step in steps for n in ast.walk(step)):
        return set()
    normalized=[]
    groups=set()
    for stmt in scope:
        match stmt:
            case ast.Assign(targets=[ast.Name(id=name)],value=ast.Call(func=ast.Attribute(
                    value=ast.Name(id=source),attr='add_mutually_exclusive_group'),args=[],keywords=kwargs
                    )) if source==receiver and all(k.arg=='required' and isinstance(k.value,ast.Constant)
                        and type(k.value.value)==bool for k in kwargs):
                if name in (root,sub,receiver) or sum(isinstance(n,ast.Name) and n.id==name
                        and not isinstance(n.ctx,ast.Load) for s in scope for n in ast.walk(s))!=1:
                    return set()
                groups.add(name)
            case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=name),attr='add_argument')
                    ) as call) if name in groups:
                stmt=ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=receiver,ctx=ast.Load()),
                    attr='add_argument',ctx=ast.Load()),args=call.args,keywords=call.keywords))
        normalized.append(stmt)
    if any(isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name) and n.value.id in groups
           and not isinstance(n.ctx,ast.Load) for s in scope for n in ast.walk(s)):
        return set()
    return written_argparse_subcommand_options([*steps[:2],*normalized],root,selectors)


def main_cli_prefix(body):
    """Recognize declarations in the exact guarded main, before the first parse."""
    mains=[n for n in body if getattr(n,'name',None)=='main']
    imports={ast.unparse(n):n for n in body if isinstance(n,(ast.Import,ast.ImportFrom))}
    if (len(mains)!=1 or not isinstance(main:=mains[0],ast.FunctionDef)
            or main.decorator_list or ast.unparse(main.args) or 'import argparse' not in imports): return [],False
    if any(isinstance(n,(ast.Yield,ast.YieldFrom)) for n in ast.walk(main)): return [],False
    names={'main','argparse','Path','sys','__name__'}
    nodes=list(ast.walk(ast.Module(body=body,type_ignores=[])))
    aliases=Counter(n.asname or n.name for n in nodes if isinstance(n,ast.alias))
    if aliases['*'] or any(aliases[n]>int(n not in ('main','__name__')) for n in names): return [],False
    for n in nodes:
        if (isinstance(n,ast.Name) and n.id in names and not isinstance(n.ctx,ast.Load)
                or n is not main and getattr(n,'name',None) in names and not isinstance(n,ast.alias)
                or isinstance(n,ast.Attribute) and isinstance(n.value,ast.Name)
                and n.value.id in names and not isinstance(n.ctx,ast.Load)): return [],False
    match body[-1]:
        case ast.If(test=test,body=[call],orelse=[]) if ast.unparse(test)=="__name__ == '__main__'":
            if isinstance(call,ast.Try) and len(call.body)==1 and not (call.orelse or call.finalbody): call=call.body[0]
            if ast.unparse(call)!='main()' and (ast.unparse(call)!='sys.exit(main())' or 'import sys' not in imports): return [],False
        case _: return [],False
    for index,node in enumerate(main.body):
        if isinstance(node,(ast.Assign,ast.Expr)) and re.fullmatch(r'[A-Za-z_]\w*\.parse_args\(\)',ast.unparse(node.value)):
            return [imports['import argparse'],*main.body[:index],ast.Expr(value=node.value)],'from pathlib import Path' in imports
    return [],False

def literal_cli_options(source, selectors=()):
    # An exhaustive negative requires a complete literal parser population.
    try:
        body = ast.parse(source).body
        if body and isinstance(body[0],ast.Expr) and isinstance(body[0].value,ast.Constant):
            body = body[1:]
        partial=bool(body and not isinstance(body[-1],ast.Expr))
        if partial and (direct:=guarded_module_options(body,selectors)):
            return direct
        body,path_type=main_cli_prefix(body) if partial else (body,False)
    except (ValueError,SyntaxError,UnicodeError,RecursionError):
        return None
    match body:
        case [ast.Import(names=[ast.alias(name='argparse',asname=None)]), *steps,
              ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=owner),attr='parse_args'),
                                      args=[],keywords=[]))]:
            pass
        case _:
            return None
    parsers, forwarding = {},set()
    roots, positional, collections, children = set(),set(),{},{}
    abbrev, registered = {},{}
    taken = lambda name: name=='argparse' or name in BASIC_ARG_TYPES or name in parsers or name in collections
    is_abbrev = lambda k: k.arg=='allow_abbrev' and isinstance(k.value,ast.Constant) and type(k.value.value) is bool
    def add_parser(name, keywords):
        parsers[name]={'--help'}
        registered[name]={'--help','-h'}
        abbrev[name]=next((k.value.value for k in keywords if is_abbrev(k)),True)

    for statement in steps:
        value=getattr(statement,'value',None)
        if isinstance(value,ast.Call) and len({k.arg for k in value.keywords})!=len(value.keywords):
            return None
        match statement:
            case ast.Assign(targets=[ast.Name(id=name)],value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id='argparse'),attr='ArgumentParser'),args=[],keywords=keywords)):
                if taken(name) or any(not (is_abbrev(k) or partial and k.arg=='description'
                        and isinstance(k.value,ast.Name) and k.value.id=='__doc__') for k in keywords):
                    return None
                add_parser(name,keywords)
                roots.add(name)
            case ast.Assign(targets=[ast.Name(id=name)],value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id=root),attr='add_subparsers'),args=[],keywords=keywords)) if root in parsers:
                if (taken(name) or root in collections.values() or
                        any(k.arg not in ('dest','required') or not isinstance(k.value,ast.Constant)
                            or type(k.value.value) is not (bool if k.arg=='required' else str) for k in keywords)):
                    return None
                collections[name]=root
                children[name]={}
            case ast.Assign(targets=[ast.Name(id=name)],value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id=collection),attr='add_parser'),
                    args=[ast.Constant(value=command)],keywords=keywords)) if collection in collections:
                if (taken(name) or not isinstance(command,str) or command in children[collection] or
                        any(not is_abbrev(k) and (k.arg not in ('help','description')
                            or not isinstance(k.value,ast.Constant) or not isinstance(k.value.value,str)) for k in keywords)):
                    return None
                add_parser(name,keywords)
                children[collection][command]=name
            case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id=receiver),attr='add_argument'),
                                        args=args,keywords=keywords)) if receiver in parsers:
                if (not args or any(not isinstance(a,ast.Constant) or not isinstance(a.value,str) for a in args)
                        or any(not literal_argument_keyword(k,path_type,partial) for k in keywords)):
                    return None
                flags=[a.value for a in args if a.value.startswith('-')]
                if len(flags)!=len(set(flags)) or registered[receiver].intersection(flags):
                    return None
                registered[receiver].update(flags)
                if any(forwards_args(k) for k in keywords):
                    forwarding.add(receiver)
                if not args[0].value.startswith('-'):
                    positional.add(receiver)
                parsers[receiver].update(a.value for a in args if a.value.startswith('--'))
            case _:
                return (written_options(steps,owner,selectors),False,True) if partial else None
    if owner not in roots:
        return None
    grouped={root:children[collection] for collection,root in collections.items()}
    for selector in selectors:
        if owner not in grouped:
            break
        if owner in positional or owner in forwarding or selector not in grouped[owner]:
            return None
        owner=grouped[owner][selector]
    if owner in grouped:
        return None
    return parsers[owner],not partial and owner not in forwarding,abbrev[owner]

def literal_argument_keyword(k,path_type=False,partial=False):
    if k.arg is None:
        return False
    if k.arg=='type':
        return isinstance(k.value,ast.Name) and (k.value.id in BASIC_ARG_TYPES or path_type and k.value.id=='Path')
    return (isinstance(k.value,ast.Constant) or forwards_args(k) or
            partial and k.arg=='default' and isinstance(k.value,ast.List) and not k.value.elts or
            k.arg=='choices' and isinstance(k.value,(ast.List,ast.Tuple))
            and all(isinstance(item,ast.Constant) for item in k.value.elts))


def forwards_args(keyword):
    if keyword.arg!='nargs':
        return False
    match keyword.value:
        case ast.Constant(value='...'|'A...') | ast.Attribute(value=ast.Name(id='argparse'),attr='REMAINDER'|'PARSER'):
            return True
    return False


def documented_long_options(args):
    # Do not apply a POSIX tokenizer to examples that may use Windows shells.
    if SHELL_AMBIGUITY.search(args):
        return None
    remaining = args.lstrip(' \t')
    options = set()
    while remaining:
        token = SIMPLE_ARG.match(remaining)
        if not token:
            return None
        remaining = remaining[token.end():].lstrip(' \t')
        value = token[0]
        if value.startswith('"'):
            value = value[1:-1]
        if value=='--':
            return options
        name = value.partition('=')[0]
        if OPTION_NAME.fullmatch(name):
            options.add(name)
    return options


# Exact reviewed handoff in dex.main: from producer_batches import arguments, execute
# followed by arguments(sub). Recheck the two owners if either changes.
def delegated_options(path, source, selectors, exact, read):
    from hashlib import sha256
    helper='tools/dex/producer_batches.py'
    if (path!='tools/dex/dex.py' or selectors!=('produce-cell-assessments',)
            or exact.get(helper,{}).get('mode')!='100644'
            or sha256(source.encode()).hexdigest()!='77340eb25b0561ee0fba8930361965fa2ee3ce83940bc702ac35aceab85ed06f'):
        return None
    raw=read(helper)
    if sha256(raw.encode()).hexdigest()!='06f68f1051944c79d51a2a77c02eb9a6c98f05c4936c788b0c8bb63c7911e07a':
        return None
    function,=[n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef) and n.name=='arguments']
    flags=set()
    for stmt in function.body:
        match stmt:
            case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id='cmd'),attr='add_argument'),
                                         args=[ast.Constant(value=str() as flag)])):
                flags.add(flag)
            case ast.For(target=ast.Name(id=key),iter=ast.Tuple(elts=items),body=[ast.Expr(value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id='cmd'),attr='add_argument'),args=[expr]))]):
                suffixes={"'--' + "+key:'',"'--' + "+key+" + '-sha256'":'-sha256'}
                if ast.unparse(expr) in suffixes:
                    flags.update('--'+x.value+suffixes[ast.unparse(expr)] for x in items)
    return flags,helper


def command_references(lines, exact, read, *, document=None):
    """Find bounded written argparse options and npm alias declarations."""
    lines = tuple(lines) if document is not None else lines
    results, declarations, sources, deferred, omitted = [], {}, {}, {}, 0
    for number,line in document_lines(lines,command_examples=True):
        if '<!--' in line:
            continue
        for span in [line.strip(),*re.findall(r'(?<![\\\x60])\x60([^\x60]+)\x60(?!\x60)',line)]:
            match=PYTHON_COMMAND.fullmatch(span)
            if not match or any(token in span for token in ('&&','||',';','|','\x00')):
                continue
            path=match['path']
            if exact.get(path,{}).get('mode') not in ('100644','100755'):
                continue
            args,opaque=DOC_VALUE.subn('document-value',match['args'])
            literal=documented_long_options(args)
            options=literal if literal is not None else set(LONG_OPTION.findall(match['args']))
            if not options:
                continue
            if len(results)>=COMMAND_LIMIT:
                omitted+=1
                deferred.setdefault(path,number)
                continue
            key=(path,selector_chain(match['args']))
            if key not in declarations:
                if path not in sources:
                    sources[path]=read(path)
                delegated=delegated_options(path,sources[path],key[1],exact,read)
                declarations[key]=((delegated[0],False,True),delegated[1]) if delegated else (
                    literal_cli_options(sources[path],key[1]),None)
            declared,helper=declarations[key] if literal is not None else (None,None)
            if options:
                declared, exhaustive, abbrev = declared if declared is not None else (set(),False,True)
                observed = options & declared
                unresolved = options-observed
                # A remainder may forward option-looking tokens; default argparse also permits prefixes.
                unknown = (unresolved if not exhaustive or opaque else
                           {name for name in unresolved if abbrev and any(flag.startswith(name) for flag in declared)})
                results.append(dict(path=path,line=number,options=sorted(options),**({'helper':helper} if helper else {}),
                    observed=sorted(observed),absent=sorted(unresolved-unknown),unconfirmed=sorted(unknown)))
            if document is None and len(results)==COMMAND_LIMIT:
                return results
    if omitted:
        for index,(path,line) in enumerate(sorted(deferred.items())[:DEFERRED_OWNER_LIMIT],1):
            results.append(dict(path=path,line=line,observed=[],absent=[],subject=f'cli-documentation-deferred-owner-{index}',
                contract='Bind an exact owner of one or more unassessed documented commands.',unconfirmed=['command assessment limit']))
        results.append(dict(path=document,line=0,observed=[],absent=[],subject='cli-documentation-population',
            contract='Expose deferred literal command references and any unbound deferred owners.',
            unconfirmed=[f'{omitted} eligible references were not assessed after {COMMAND_LIMIT} command observations; '
                         f'{min(len(deferred),DEFERRED_OWNER_LIMIT)} of {len(deferred)} deferred owners are bound']))
    return results + (npm_examples(lines, exact, read, document) if document is not None else [])


def resolve_destination(document, value):
    literal,_,fragment=value.partition('#')
    literal=literal.replace('%20',' ')
    # GitHub resolves a leading slash against the repository root for tracked Markdown files.
    base='' if literal.startswith('/') else posixpath.dirname(document)
    destination=posixpath.normpath(posixpath.join(base,literal.lstrip('/'))) if literal else document
    return destination,fragment


def observations(repo, entries, selected=None, *, reference=None, scans=None):
    paths = {entry.path:entry for entry in entries}
    docs = [entry for entry in entries if (selected is None or entry.path in selected)
            and entry.kind=='blob' and entry.mode in ('100644','100755')
            and PurePosixPath(entry.path).suffix.lower()=='.md']
    text = blob_prefixes(repo,docs,limit=CAP,prefix_lines=None)
    scans = {} if scans is None else scans
    report = {}
    counts = Counter(documents=len(docs),documentsRead=0,unresolvedDocuments=0,
                     documentsWithEligibleLinks=0,eligibleLinks=0,passedLinks=0,failedLinks=0)
    for document in docs:
        lines = text[document.oid][0] if document.size is not None and document.size<=CAP else None
        if lines is None:
            scans[document.path] = ('SIZE_UNAVAILABLE' if document.size is None else
                                    'BYTE_LIMIT' if document.size>CAP else 'UNSUPPORTED_TEXT')
            counts['unresolvedDocuments'] += 1
            continue
        counts['documentsRead'] += 1
        links = []
        for number,value in link_destinations(lines):
            destination,fragment=resolve_destination(document.path,value)
            if destination.startswith('../') or destination=='..':
                continue
            target = paths.get(destination)
            result = 'PASS' if target is not None and target.mode in ('100644','100755') else 'FAIL'
            observation=dict(line=number,declared=value,destination=destination,result=result,
                             targetRevision=target.oid if target else None)
            if fragment:
                observation['fragment']=fragment
            links.append(observation)
            counts['passedLinks' if result=='PASS' else 'failedLinks'] += 1
        scans[document.path] = 'MEASURED' if links else 'EMPTY'
        if links:
            counts['documentsWithEligibleLinks'] += 1
            counts['eligibleLinks'] += len(links)
            report[document.path] = dict(unit=UNIT,revision=document.oid,links=links)
    apply_fragments(repo,paths,text,report,counts,document_lines,CAP)
    if reference is not None:
        from markdown_reference_evidence import compare
        counts['referenceRenderer'] = compare(repo,paths,text,docs,report,reference)
    return report, dict(counts)
