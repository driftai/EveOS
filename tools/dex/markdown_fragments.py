"""Bounded GitHub fragment evidence over renderer-visible Markdown lines."""
from pathlib import PurePosixPath
import re
import unicodedata
from urllib.parse import unquote

from snapshot import blob_prefixes

ATX_START = re.compile(r'^ {0,3}#{1,6}(?:[ \t]+|$)')
CLOSING = re.compile(r'[ \t]+#+[ \t]*$')
EXPLICIT = re.compile(r'^ {0,3}<a name=(["\'])([\w.:-]{1,120})\1></a>[ \t]*$')
COMPLEX_BLOCK = re.compile(r'^\s*(?:>|[-+*][ \t]|[0-9]+[.)][ \t]|<|(?:=+|-+)[ \t]*$)')
HIDDEN_HEADING = re.compile(r'^(?:[ ]{4,}|\t)#{1,6}(?:[ \t]|$)')


def heading_slug(line):
    marker=ATX_START.match(line)
    if not marker:
        return None
    title=CLOSING.sub('',line[marker.end():]).strip()
    if not title or '  ' in title or any(
            char not in ' -' and unicodedata.category(char)[0] not in 'LNM' for char in title):
        return None
    return title.lower().replace(' ','-')


def anchors(lines, visible):
    """Record verified anchors and whether absence may safely be assessed."""
    used=set()
    known={}
    custom={}
    incomplete=any(HIDDEN_HEADING.match(line) for line in lines)
    for number,line in visible:
        explicit=EXPLICIT.fullmatch(line)
        if explicit:
            custom.setdefault(explicit[2],[]).append(number)
            continue
        if ATX_START.match(line):
            base=heading_slug(line)
            if base is None:
                incomplete=True
            elif not incomplete:
                slug=base
                index=1
                while slug in used:
                    slug=f'{base}-{index}'
                    index+=1
                used.add(slug)
                known[slug]=number
        elif COMPLEX_BLOCK.match(line):
            incomplete=True
    for name,numbers in custom.items():
        if len(numbers)==1 and name not in known:
            known[name]=numbers[0]
        else:
            known.pop(name,None)
            incomplete=True
    return known,not incomplete


def fragment_result(fragment, index):
    try:
        value=unquote(fragment,encoding='utf-8',errors='strict')
    except UnicodeDecodeError:
        return dict(fragmentStatus='UNASSESSED')
    if index is not None:
        known,complete=index
        if value in known:
            return dict(fragmentStatus='PASS',fragmentLine=known[value])
        if complete:
            return dict(fragmentStatus='FAIL')
    return dict(fragmentStatus='UNASSESSED')


def apply_fragments(repo, paths, text, report, counts, document_lines, cap):
    links=[link for row in report.values() for link in row['links'] if 'fragment' in link]
    targets={link['destination'] for link in links if link['result']=='PASS'
             and PurePosixPath(link['destination']).suffix.lower()=='.md'}
    missing=[paths[path] for path in sorted(targets) if paths[path].oid not in text]
    text.update(blob_prefixes(repo,missing,limit=cap,prefix_lines=None) if missing else {})
    indexes={}
    for path in sorted(targets):
        lines=text.get(paths[path].oid,(None,))[0]
        if lines is not None:
            indexes[path]=anchors(lines,document_lines(lines))
    for status in ('passedFragments','failedFragments','unresolvedFragments'):
        counts[status]=0
    for link in links:
        link.update(fragment_result(link['fragment'],indexes.get(link['destination'])))
        counts[dict(PASS='passedFragments',FAIL='failedFragments',UNASSESSED='unresolvedFragments')[link['fragmentStatus']]]+=1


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
        if '<!--' in line and not line.startswith(('    ',chr(9))):
            visible = inline_code_mask(line, stop_at_comment=True)
            if visible is not None and '<!--' in visible:
                comment = visible.rfind('<!--') > visible.rfind('-->')
                continue
        if line.startswith(('    ',chr(9))):
            continue
        if only_fences is None:
            yield number,line


def inline_code_mask(line, *, stop_at_comment=False):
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
        if stop_at_comment and line.find('<!--', offset, opening.start()) != -1:
            # After a live comment opener, its backticks are not Markdown delimiters.
            return ''.join([*parts,line[offset:]])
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
