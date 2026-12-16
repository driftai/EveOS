"""Exact committed callable occurrence binding, not definition or outcome evidence."""
import hashlib
import re
from cell_review import canonical, require, sha
from snapshot import git

MAX_CALLABLE_READBACK_SITES=12
MAX_CALLABLE_SOURCE_BYTES=1024 * 1024

def _callable_site_span(self,site,cache):
    """Verify Acorn's half-open UTF-16 offsets against the committed blob."""
    cid=site['cell']
    row=self.rows[cid]
    record=self.locate(cid)
    require((site.get('path'),site.get('revision'),site.get('mode'))==
            (row['path'],row['revision'],row.get('mode')),
            'Callable site row binding differs')
    if cid not in cache:
        entry=self._review_entry(record)
        require((entry.path,entry.oid,entry.mode)==(row['path'],row['revision'],row.get('mode'))
                and entry.mode in ('100644','100755'), 'Callable site committed object differs')
        size=int(git(self.repo,'cat-file','-s',entry.oid).strip())
        require(0<=size<=MAX_CALLABLE_SOURCE_BYTES,'Callable site source exceeds readback bound')
        raw=git(self.repo,'cat-file','blob',entry.oid)
        require(len(raw)==size,'Callable site blob size differs')
        require(re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',entry.oid) is not None,
                'Callable site Git object identity invalid')
        git_hash=hashlib.sha1 if len(entry.oid)==40 else hashlib.sha256
        require(git_hash(b'blob '+str(size).encode('ascii')+b'\0'+raw).hexdigest()==entry.oid,
                'Callable site Git blob digest differs')
        encoding=site.get('sourceEncoding')
        if encoding=='UTF8_BOM_REMOVED':
            require(raw.startswith(b'\xef\xbb\xbf'),'Callable site BOM binding differs')
            raw=raw[3:]
        else:
            require(encoding=='UTF8','Callable site source encoding differs')
        try:
            text=raw.decode('utf-8',errors='strict')
            units=text.encode('utf-16-le')
        except UnicodeError as exc:
            raise ValueError('Callable site source is not strict UTF-8') from exc
        cache[cid]=(encoding,sha(raw),units)
    encoding,digest,units=cache[cid]
    require((site.get('sourceEncoding'),site.get('sourceTextSha256'))==(encoding,digest),
            'Callable site decoded source digest or encoding differs')
    start,end=site.get('startOffset'),site.get('endOffset')
    require(type(start) is int and type(end) is int and 0<=start<end<=len(units)//2,
            'Callable site UTF-16 offsets outside source')
    try:
        prefix=units[:start*2].decode('utf-16-le',errors='strict')
        occurrence=units[start*2:end*2].decode('utf-16-le',errors='strict')
        through_end=units[:end*2].decode('utf-16-le',errors='strict')
    except UnicodeError as exc:
        raise ValueError('Callable site UTF-16 offset splits a surrogate pair') from exc
    def location(text):
        lines=re.split(r'\r\n|[\r\n\u2028\u2029]',text)
        return len(lines),len(lines[-1].encode('utf-16-le'))//2
    for field in ('startLine','startColumn','endLine','endColumn'):
        require(type(site.get(field)) is int,'Callable site location is not integer')
    require(location(prefix)==(site['startLine'],site['startColumn']) and
            location(through_end)==(site['endLine'],site['endColumn']),
            'Callable site UTF-16 line or column differs')
    require(sha(occurrence.encode('utf-8'))==site.get('occurrenceSha256'),
            'Callable site occurrence digest differs')
    return dict(site,offsetBasis='UTF16_CODE_UNITS_HALF_OPEN',
                state='EXACT_COMMITTED_OCCURRENCE_SYNTAX_CANDIDATE_ONLY')

def callable_site_review(self,cid,limit=MAX_CALLABLE_READBACK_SITES,*,selected_group=None,preferred_peers=()):
    """Independent bounded site readback; never projected as definitions or outcomes."""
    from advisory import GROUP_LIMIT
    cap=max(0,min(limit,MAX_CALLABLE_READBACK_SITES))
    groups=[g for g in self.group_membership.get(cid,()) if g['kind']=='nested-callable-comparison'
            and (selected_group is None or g['id']==selected_group)]
    cache,results,seen={},[],set()
    total=shown=0
    for group in groups:
        members=group.get('members',[])
        sites=group.get('callableSites',[])
        require(isinstance(members,list) and isinstance(sites,list) and
                2<=len(members)<=len(sites)<=GROUP_LIMIT and len(set(members))==len(members)
                and set(members)<=self.rows.keys() and cid in members and
                {site.get('cell') for site in sites}==set(members),
                'Callable site group membership differs')
        require(group['id'] not in seen and group['id']==sha(canonical([group['kind'],group['key'],members]))
                and group.get('disposition')=='SYNTAX_CANDIDATE_ONLY' and
                all(group.get(flag) is False for flag in ('semanticEquivalenceEstablished',
                    'extractionSafetyEstablished','measurementCredit')),
                'Callable site group anchor differs')
        seen.add(group['id'])
        require(any(site.get('coveredByMeasuredDefinition') is True for site in sites),
                'Callable site group has no covered occurrence')
        keys=set()
        for site in sites:
            row=self.rows[site['cell']]
            partition='test' if row['category']=='test-candidate' else 'source'
            require(site.get('safeClass')=='LOCAL_SYNTAX_UNVERIFIED_AMBIENT' and
                    isinstance(site.get('shapeFingerprint'),str) and
                    re.fullmatch(r'[0-9a-f]{64}',site['shapeFingerprint']) is not None and
                    group['key']==':'.join((partition,site['safeClass'],site['shapeFingerprint'])) and
                    (site.get('path'),site.get('revision'),site.get('mode'))==
                    (row['path'],row['revision'],row.get('mode')),
                    'Callable site partition or row anchor differs')
            require(type(site.get('ordinal')) is int and site['ordinal']>=0 and
                    type(site.get('startOffset')) is int and type(site.get('endOffset')) is int,
                    'Callable site ordinal or offsets invalid')
            key=(site['cell'],site['ordinal'])
            require(key not in keys,'Duplicate callable site ordinal')
            keys.add(key)
        total+=len(sites)
        remaining=cap-shown
        if remaining<=0:
            continue
        own=sorted((s for s in sites if s['cell']==cid),key=lambda s:s['ordinal'])
        peers=sorted((s for s in sites if s['cell']!=cid),key=lambda s:(s['cell'] not in preferred_peers,s['path'],s['ordinal']))
        # Prioritize a direct occurrence and one peer before any extra sites.
        ordered=[own[0],peers[0],*own[1:],*peers[1:]]
        selected=[self._callable_site_span(site,cache) for site in ordered[:remaining]]
        shown+=len(selected)
        results.append(dict(groupId=group['id'],members=len(members),occurrences=len(sites),
                            callableSites=selected,sitesOmitted=len(sites)-len(selected)))
    return dict(state='BOUNDED_SYNTAX_CANDIDATE_READBACK' if groups else 'NO_REPORTED_CALLABLE_GROUPS',
                limit=cap,groups=results,
                groupsAvailable=len(groups),groupsOmitted=len(groups)-len(results),
                sitesAvailable=total,sitesReturned=shown,sitesOmitted=total-shown,
                globalOversizedOmissions=self.summary.get('advisory',{}).get('omittedOversizedGroups',{}).get(
                    'nested-callable-comparison'),
                semanticEquivalenceEstablished=False,extractionSafetyEstablished=False,measurementCredit=False)


def declaration_callable_projection(self,cid,routes,targets,limit):
    """Project syntax candidates through already replayed written route membership.

    Counts describe reported groups, never semantic duplication or whole-clause proof.
    Only shown occurrences receive exact committed UTF-16 span verification.
    """
    own=set(targets)
    route=routes[cid]
    cap=max(0,min(limit,MAX_CALLABLE_READBACK_SITES))
    seen,examples={},[]
    affected=set();shown=0;available=0
    for anchor in targets:
        for group in self.group_membership.get(anchor,()):
            if group['kind']!='nested-callable-comparison':
                continue
            gid=group['id']
            if gid in seen:
                require(seen[gid]==group,'Conflicting callable projection group')
                continue
            seen[gid]=group
            local=own.intersection(group['members'])
            peers={key for key in group['members'] if key in routes and routes[key]['role']=='local-target'
                   and routes[key]['owner']!=self.rows[cid]['path']}
            if not local or not peers:
                continue
            # Membership comes from the same native route replay used by declaration_peer_review.
            # The existing callable owner validates the selected group's anchors and spans.
            remaining=cap-shown
            review=callable_site_review(self,anchor,remaining if remaining>=2 else 0,
                                        selected_group=gid,preferred_peers=peers)
            require(review['groupsAvailable']==1,'Callable projection group identity differs')
            available+=1;affected.update(local)
            if not review['groups']:
                continue
            example=review['groups'][0]
            bound=[]
            for site in example['callableSites']:
                current=routes.get(site['cell'])
                written=None
                if current and current['role']=='local-target':
                    require(current['assemblySha256']==route['assemblySha256'], 'Callable route assembly differs')
                    written={k:current[k] for k in ('owner','ownerRevision','manifestOrdinal','localhostBucket')}
                bound.append(dict(site,writtenRoute=written))
            shown+=len(bound)
            examples.append(dict(example,callableSites=bound,reportedCrossOwnerTargets=len(peers)))
    return dict(state='WRITTEN_ROUTE_SYNTAX_CANDIDATES_ONLY',assemblySha256=route['assemblySha256'],
                localTargets=len(targets),reportedGroups=available,groupsReturned=len(examples),
                groupsOmitted=available-len(examples),targetsWithReportedCrossOwnerPeers=len(affected),
                sitesReturned=shown,limit=cap,examples=examples,wholeClauseCarried=False,
                semanticEquivalenceEstablished=False,extractionSafetyEstablished=False,measurementCredit=False)
