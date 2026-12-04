"""Exact destination evidence for a conservative subset of Markdown file links."""
from collections import Counter
from pathlib import PurePosixPath
import posixpath
import re

from snapshot import blob_prefixes

UNIT = 'literal-relative-markdown-file-destination'
CAP = 512 * 1024
BACKTICK = chr(96)
FENCE = re.compile(r'^[ ]{0,3}('+BACKTICK+r'{3,}|~{3,})')
LINK = re.compile(r'(?<![!\\])\[[^\[\]\\<>]{1,120}\]\('
                  r'(?:(?P<plain>[A-Za-z0-9._/-]{1,320}\.[A-Za-z0-9]{1,12})'
                  r'|<(?P<wrapped>[A-Za-z0-9._/-][A-Za-z0-9._ /-]{0,319}\.[A-Za-z0-9]{1,12})>)\)')


def link_destinations(lines):
    fence = None
    comment = False
    for number,line in enumerate(lines,1):
        match = FENCE.match(line)
        if fence:
            if match and match[1][0]==fence[0] and len(match[1])>=len(fence) and not line[match.end():].strip():
                fence = None
            continue
        if comment:
            comment = line.rfind('<!--') > line.rfind('-->')
            if '<!--' not in line and '-->' not in line:
                comment = True
            continue
        if match:
            fence = match[1]
            continue
        if '<!--' in line and BACKTICK not in line and not line.startswith(('    ',chr(9))):
            comment = line.rfind('<!--') > line.rfind('-->')
            continue
        if line.startswith(('    ',chr(9))) or BACKTICK in line:
            continue
        if '<' in line or '>' in line:
            remaining = LINK.sub('',line)
            if '<' in remaining or '>' in remaining:
                continue
        for link in LINK.finditer(line):
            target = link['plain'] or link['wrapped']
            if not target.startswith('/'):
                yield number,target


def observations(repo, entries, selected=None):
    paths = {entry.path:entry for entry in entries}
    docs = [entry for entry in entries if (selected is None or entry.path in selected)
            and entry.kind=='blob' and entry.mode in ('100644','100755')
            and PurePosixPath(entry.path).suffix.lower()=='.md']
    text = blob_prefixes(repo,docs,limit=CAP,prefix_lines=None)
    report = {}
    counts = Counter(documents=len(docs),documentsRead=0,unresolvedDocuments=0,
                     documentsWithEligibleLinks=0,eligibleLinks=0,passedLinks=0,failedLinks=0)
    for document in docs:
        lines = text.get(document.oid,(None,None))[0]
        if lines is None:
            counts['unresolvedDocuments'] += 1
            continue
        counts['documentsRead'] += 1
        links = []
        for number,value in link_destinations(lines):
            destination = posixpath.normpath(posixpath.join(posixpath.dirname(document.path),value))
            if destination.startswith('../') or destination=='..':
                continue
            target = paths.get(destination)
            result = 'PASS' if target is not None and target.mode in ('100644','100755') else 'FAIL'
            links.append(dict(line=number,declared=value,destination=destination,result=result,
                              targetRevision=target.oid if target else None))
            counts['passedLinks' if result=='PASS' else 'failedLinks'] += 1
        if links:
            counts['documentsWithEligibleLinks'] += 1
            counts['eligibleLinks'] += len(links)
            report[document.path] = dict(unit=UNIT,revision=document.oid,links=links)
    return report, dict(counts)
