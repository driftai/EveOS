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
