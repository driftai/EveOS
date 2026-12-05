"""Observe local rendered links without following URLs or accepting remote requests."""

from collections import Counter
from pathlib import PurePosixPath
import posixpath
from urllib.parse import unquote, urlsplit

from documentation_observations import CAP, UNIT
from markdown_renderer import INVALID_ESCAPE, checked_reference
from snapshot import blob_prefixes

RENDER_CAP = 8 * 1024 * 1024
REGULAR = ('100644','100755')


def repository_target(source, href):
    if INVALID_ESCAPE.search(href) or any(ord(char)<32 for char in href):
        return None
    try:
        url = urlsplit(href)
        if url.scheme or url.netloc or href.startswith('//'):
            return None
        parts = [unquote(part,encoding='utf-8',errors='strict') for part in url.path.split('/')]
    except (ValueError,UnicodeError):
        return None
    if any('/' in part or '\\' in part or any(ord(char)<32 for char in part) for part in parts):
        return None
    literal = '/'.join(parts)
    if not literal and url.fragment:
        return source,url.fragment
    if not PurePosixPath(literal).suffix or literal.endswith('/'):
        return None
    base = '' if literal.startswith('/') else posixpath.dirname(source)
    destination = posixpath.normpath(posixpath.join(base,literal.lstrip('/')))
    if destination=='..' or destination.startswith('../'):
        return None
    return destination,url.fragment


def compare(repo, paths, text, documents, report, render):
    entries = [entry for entry in paths.values() if entry.mode in REGULAR
               and PurePosixPath(entry.path).suffix.lower()=='.md']
    remaining = RENDER_CAP
    prioritized = {entry.path for entry in documents}
    chosen = []
    for entry in sorted(entries,key=lambda row:(row.path not in prioritized,row.path)):
        if entry.size is None or entry.size>min(CAP,remaining):
            continue
        chosen.append(entry)
        remaining -= entry.size
    missing = [entry for entry in chosen if entry.oid not in text]
    if missing:
        text.update(blob_prefixes(repo,missing,limit=CAP,prefix_lines=None))
    bodies = {entry.path:'\n'.join(lines) for entry in chosen
              if (lines:=text.get(entry.oid,(None,))[0]) is not None}
    if not bodies:
        return dict(documents=0,documentsOutsideScope=len(entries),results={},renderedLinks={})
    anchors,hrefs,identity = render(bodies)
    native_fragments, rendered = Counter(),Counter()
    for document in documents:
        path = document.path
        row = report.get(path,dict(unit=UNIT,revision=document.oid,links=[]))
        for link in row['links']:
            if 'fragment' in link:
                label = checked_reference(link['fragment'],link['destination'],anchors)
                link['referenceFragmentStatus'] = label
                native_fragments[label]+=1
        links = []
        for ordinal,href in enumerate(hrefs.get(path,()),1):
            target = repository_target(path,href)
            if target is None:
                continue
            destination,fragment = target
            entry = paths.get(destination)
            valid = entry is not None and entry.mode in REGULAR
            result = 'PASS' if valid else 'UNASSESSED' if entry else 'FAIL'
            link = dict(ordinal=ordinal,declared=href,destination=destination,result=result,
                        targetRevision=entry.oid if entry else None)
            if fragment:
                link.update(fragment=fragment,fragmentStatus=checked_reference(fragment,destination,anchors))
            links.append(link)
            rendered[result]+=1
        if links:
            row['referenceLinks'] = links
            report[path] = row
    return dict(identity,documents=len(bodies),documentsOutsideScope=len(entries)-len(bodies),
                results=dict(native_fragments),renderedLinks=dict(rendered))
