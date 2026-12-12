"""Exact destination evidence for a conservative subset of Markdown file links."""
from collections import Counter
import ast
from pathlib import PurePosixPath
import posixpath
import re

from markdown_fragments import apply_fragments
from relationships import written_argparse_subcommand_options
from snapshot import blob_prefixes
UNIT = 'literal-relative-markdown-file-destination'
CAP = 512 * 1024
COMMAND_LIMIT = 12
DEFERRED_OWNER_LIMIT = 12
BACKTICK = chr(96)
FENCE = re.compile(r'^[ ]{0,3}('+BACKTICK+r'{3,}|~{3,})')
FRAGMENT = r'#(?:[\w.:-]|%[0-9A-Fa-f]{2}){1,120}'
SUFFIX = r'\.[A-Za-z0-9]{1,12}(?:'+FRAGMENT+')?'
DESTINATION = (r'(?:(?P<plain>(?:[A-Za-z0-9._/-]|%20){1,320}'+SUFFIX+'|'+FRAGMENT+
               r')|<(?P<wrapped>[A-Za-z0-9._/-](?:[A-Za-z0-9._ /-]|%20){0,319}'+SUFFIX+r')>)')
TITLE = r"""(?:[ \t]+(?:"[^"\\\r\n]{0,200}"|'[^'\\\r\n]{0,200}'|\([^()\\\r\n]{0,200}\)))?"""
LINK = re.compile(r'(?<![!\\])\[[^\[\]\\<>]{1,120}\]\('+DESTINATION+TITLE+r'[ \t]*\)')
REFERENCE_DEFINITION = re.compile(r'^ {0,3}\[([^\[\]\\<>^]{1,120})\]:[ \t]*(.*)$')
REFERENCE_USE = re.compile(r'(?<![!\\])\[([^\[\]\\<>^]{1,120})\]\[([^\[\]\\<>^]{0,120})\]')
TARGET = re.compile(DESTINATION+TITLE)
ATX = re.compile(r'^ {0,3}#{1,6}(?:[ \t]|$)')
RAW_HTML_START = re.compile(r'^ {0,3}<(pre|script|style|textarea)(?=[ \t>]|$)',re.IGNORECASE)
# GFM type 6 starts at a block tag and ends at the first blank line.
BLOCK_TAGS = (
    'address article aside base basefont blockquote body caption center col colgroup dd details dialog dir div dl dt '
    'fieldset figcaption figure footer form frame frameset h1 h2 h3 h4 h5 h6 head header hr html iframe legend li link '
    'main menu menuitem nav noframes ol optgroup option p param section source summary table tbody td tfoot th thead '
    'title tr track ul'
).split()
BLOCK_HTML_START = re.compile(r'^ {0,3}</?(?:'+'|'.join(BLOCK_TAGS)+r')(?=[ \t>]|/>|$)',re.IGNORECASE)
TICKS = re.compile(BACKTICK+'+')
CODE_MASK = chr(31)
COMMAND_FENCES = frozenset({'bash','sh','shell','powershell','pwsh','cmd','bat'})
PYTHON_COMMAND = re.compile(
    r'(?:python(?:3)?|py(?: -3(?:\.\d+)?)?)(?: -B)? (?P<path>tools/[A-Za-z0-9_./-]+\.py)(?P<args>(?: [^\x60]*)?)')
LONG_OPTION = re.compile(r'(?:^|[ \t])(--[a-z][a-z0-9-]*)(?=[ \t=]|$)')
OPTION_NAME = re.compile(r'--[a-z][a-z0-9-]*')
FIRST_SELECTOR = re.compile(r'^[ \t]*([a-z][a-z0-9-]{0,40})(?:[ \t]|$)')
BASIC_ARG_TYPES = frozenset({'int','str','float'})
SIMPLE_ARG = re.compile(r'(?:[^\s"]+="[^"]*"|"[^"]*"|[^\s"]+)(?=[ \t]|$)')
SHELL_AMBIGUITY = re.compile(r"""['$%^#<>&\\]|[\x00-\x08\x0a-\x1f]""")
DOC_VALUE = re.compile(r'(?<=[ \t])(?:<[A-Za-z][A-Za-z0-9 _.-]{0,95}>|"\$(?:HOME|PWD)(?:\\[A-Za-z0-9 _.()-]+)*")(?=[ \t]|$)')

def document_lines(lines, *, command_examples=False, only_fences=None):
    fence = None
    pending = []
    language = ''
    comment = False
    raw_html = None
    block_html = False
    for number,line in enumerate(lines,1):
        match = FENCE.match(line)
        if fence:
            if match and match[1][0]==fence[0] and len(match[1])>=len(fence) and not line[match.end():].strip():
                fence = None
                yield from pending
                pending.clear()
            elif command_examples and language in (COMMAND_FENCES if only_fences is None else only_fences):
                if only_fences is None:
                    yield number,line
                else:
                    pending.append((number,line))
            continue
        if comment:
            comment = line.rfind('<!--') > line.rfind('-->')
            if '<!--' not in line and '-->' not in line:
                comment = True
            continue
        if block_html:
            if line.strip(' \t'):
                continue
            block_html = False
        if html := RAW_HTML_START.match(line):
            raw_html = raw_html or html[1].lower()
        if raw_html:
            if f'</{raw_html}>' in line.lower():
                raw_html = None
            continue
        if BLOCK_HTML_START.match(line):
            block_html = True
            continue
        if match:
            fence = match[1]
            language = line[match.end():].strip().casefold()
            continue
        if line.lstrip(' ').startswith('<!--') and not line.startswith(('    ',chr(9))):
            comment = '-->' not in line
            continue
        if '<!--' in line and BACKTICK not in line and not line.startswith(('    ',chr(9))):
            comment = line.rfind('<!--') > line.rfind('-->')
            continue
        if line.startswith(('    ',chr(9))):
            continue
        if only_fences is None:
            yield number,line


def inline_code_mask(line):
    runs = list(TICKS.finditer(line))
    if not runs:
        return line
    next_close, length_indexes = {},{}
    for index in reversed(range(len(runs))):
        length = len(runs[index][0])
        next_close[index] = length_indexes.get(length)
        length_indexes[length] = index
    parts, offset, cursor = [],0,0
    while cursor<len(runs):
        opening = runs[cursor]
        closing = next_close[cursor]
        if closing is None or (opening.start()>0 and line[opening.start()-1]==chr(92)):
            return None
        prefix = line[offset:opening.start()]
        if prefix.rfind('<')>prefix.rfind('>'):
            return None
        end = runs[closing].end()
        parts.extend((prefix,CODE_MASK*(end-opening.start())))
        offset,cursor = end,closing+1
    return ''.join([*parts,line[offset:]])


def selector_chain(args):
    selectors=[]
    for _ in range(3):
        match=FIRST_SELECTOR.match(args)
        if not match:
            break
        selectors.append(match[1])
        args=args[match.end():]
    return tuple(selectors)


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
                return (written_argparse_subcommand_options(steps,owner,selectors),False,True) if partial else None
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


def command_references(lines, exact, read, *, document=None):
    """Find literal command documentation and verify bounded argparse declarations."""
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
                declarations[key]=literal_cli_options(sources[path],key[1])
            declared=declarations[key] if literal is not None else None
            if options:
                declared, exhaustive, abbrev = declared if declared is not None else (set(),False,True)
                observed = options & declared
                unresolved = options-observed
                # A remainder may forward option-looking tokens; default argparse also permits prefixes.
                unknown = (unresolved if not exhaustive or opaque else
                           {name for name in unresolved if abbrev and any(flag.startswith(name) for flag in declared)})
                results.append(dict(path=path,line=number,options=sorted(options),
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
    return results


def inline_safe_lines(lines):
    paragraph = []
    previous = 0
    for number,line in document_lines(lines):
        if number!=previous+1 or not line.strip():
            if all(value is not None for _,value in paragraph):
                yield from paragraph
            paragraph = []
        if line.strip():
            paragraph.append((number,inline_code_mask(line)))
        previous = number
    if all(value is not None for _,value in paragraph):
        yield from paragraph


def reference_key(value):
    return ' '.join(value.split()).casefold()


def link_destinations(lines):
    relevant=list(inline_safe_lines(lines))
    continued_definitions=set()
    references={}
    definition_lines=set()
    for number,line in relevant:
        definition=REFERENCE_DEFINITION.fullmatch(line)
        if definition and CODE_MASK not in definition[1]:
            definition_lines.add(number)
            key=reference_key(definition[1])
            previous = lines[number-2] if number>1 else ''
            boundary = not previous.strip() or ATX.match(previous) or number-1 in continued_definitions
            match=TARGET.fullmatch(definition[2].rstrip()) if boundary else None
            if match:
                continued_definitions.add(number)
            references[key]=(match['plain'] or match['wrapped']) if key not in references and match else None
    for number,line in relevant:
        if number in definition_lines:
            continue
        inline = list(LINK.finditer(line))
        remaining = LINK.sub(lambda link: ' '*len(link[0]),line)
        if '<' in remaining or '>' in remaining:
            continue
        targets=[(link.start(),link['plain'] or link['wrapped']) for link in inline]
        targets.extend((link.start(),references.get(reference_key(link[2] or link[1])))
                       for link in REFERENCE_USE.finditer(remaining) if CODE_MASK not in link[0])
        for _,target in sorted(targets,key=lambda row:row[0]):
            if target and not target.startswith('//'):
                yield number,target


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
