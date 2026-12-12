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


BOOT_GUIDE = 'docs/DEVELOPMENT.md'
BOOT_GUIDE_REVISION = 'b80e219e0ce63798e1b88e354ef306cf987c9434'
BOOT_GUIDE_EVALUATOR = 'tools/dex/markdown_reference_evidence.py'
BOOT_GUIDE_MARKDOWN = 'tools/dex/markdown_fragments.py'
BOOT_GUIDE_PINS = {
    'EveOS.html':'f856ccc2ee55264a8afb4d4d1e79489107fa5cba',
    'js/config/manifest.js':'2a294956cae623fa256e39271af001d1a6e63dff',
    'js/config/manifest/scripts.js':'dc8fc1bbae51dbab486a7684904ee972e70249f6',
    'js/config/manifest/styles.js':'c79880ec7664a0adbd60dcdb6889b6fb8691b891',
    'js/script-loader.js':'3adba367c01f013853812550d253dac127a8b62a',
    'js/style-loader.js':'6575d8c3a0b95f63414033f1ffcc1284a32f2a9b',
}
BOOT_GUIDE_MEMBER = {
    'js/script-loader.js':'js/config/manifest/scripts.js',
    'js/style-loader.js':'js/config/manifest/styles.js',
}
BOOT_GUIDE_SHARED = ('EveOS.html','js/config/manifest.js')
BOOT_GUIDE_CLAIM = (
    '6. Load order updates:',
    '   - `js/config/manifest.js` now loads split modules before their orchestrators.',
)


def unique_visible_claim(lines, claim):
    """Return one contiguous written claim, without inferring omissions or paraphrases."""
    from markdown_fragments import document_lines
    if not isinstance(claim,tuple) or not 1<=len(claim)<=16:
        return ()
    visible=dict(document_lines(lines))
    matches=[tuple(range(i,i+len(claim))) for i,line in visible.items()
             if line==claim[0] and tuple(visible.get(i+j) for j in range(len(claim)))==claim]
    return matches[0] if len(matches)==1 else ()


def boot_guide_claims(lines):
    return unique_visible_claim(lines,BOOT_GUIDE_CLAIM)


def boot_guide_witness(source, reader):
    """Bind one shared written claim set; never close Documentation Vitality."""
    from cell_review import canonical, sha
    from snapshot import git

    if source is None or reader not in BOOT_GUIDE_MEMBER:
        return None
    exact=source.exact
    membership=(reader,BOOT_GUIDE_MEMBER[reader])
    if (not all(exact.get(p)==dict(mode='100644',oid=BOOT_GUIDE_PINS[p]) for p in (*BOOT_GUIDE_SHARED,*membership))
            or not {BOOT_GUIDE,BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN}<=exact.keys()
            or exact[BOOT_GUIDE]!=dict(mode='100644',oid=BOOT_GUIDE_REVISION)):
        return None
    if not hasattr(source,'_boot_guide_claims'):
        source.verify_policy(BOOT_GUIDE_EVALUATOR)
        source.verify_policy(BOOT_GUIDE_MARKDOWN)
        repo,oid=source.arguments[0],exact[BOOT_GUIDE]['oid']
        if int(git(repo,'cat-file','-s',oid))>CAP:
            return None
        try:
            raw=git(repo,'cat-file','blob',oid).decode('utf-8')
        except UnicodeDecodeError:
            return None
        source._boot_guide_claims=boot_guide_claims(raw.splitlines())
    claims=source._boot_guide_claims
    if not claims:
        return None
    shared={p:exact[p] for p in (BOOT_GUIDE,*BOOT_GUIDE_SHARED)}
    local={p:exact[p] for p in membership}
    inputs={**shared,**local,**{p:exact[p] for p in (BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN)}}
    identity=sha(canonical(dict(claim=BOOT_GUIDE_CLAIM,lines=claims,inputs=shared)))
    return dict(scope='WRITTEN_BOOT_RESPONSIBILITIES_ONLY',wholeClauseCarried=False,
                claimSha256=identity,membershipSha256=sha(canonical(dict(claim=identity,inputs=local))),
                guide=BOOT_GUIDE,guideRevision=exact[BOOT_GUIDE]['oid'],lines=claims,inputs=inputs)


def attach_boot_guide(source, reader, result):
    if guide:=boot_guide_witness(source,reader):
        result['dependencies']=sorted(set(result['dependencies'])|guide['inputs'].keys())
        result['measurement']['writtenBootGuide']=guide
        result['observations']['written-boot-guide-responsibility']=dict(
            result='FAIL',reason='The exact guide assigns loading to the list-publishing manifest. The dedicated loaders own requests. This is one shared, bounded role mismatch, not whole documentation adequacy or runtime.')
