"""Project the single JavaScript sensor response into bounded advisory facts."""
import hashlib
from pathlib import PurePosixPath
import re
from cell_review import sha

def project_javascript(response, cid, entry, text, facts, record_flow, *, SYMBOL, SECRET_PATTERN):
    facts.update(symbols=response.get('symbols',[]),
                 deprecationLines=response.get('deprecationLines',[]),
                 symbolsOmitted=response.get('symbolsOmitted',0),
                 definitionState=response['state'])
    facts['definitions']=response['units']
    # Separate advisory occurrences, never added to measured definitions.
    leads=response.get('nestedCallableLeads',[])
    omissions=dict(response.get('nestedCallableOmissions',{}))
    retained=[lead for lead in leads if SYMBOL.fullmatch(lead['symbol'])
              and not SECRET_PATTERN.search(lead['symbol'])]
    omissions['redacted']=len(leads)-len(retained)
    revision=getattr(entry,'oid',None)
    mode=getattr(entry,'mode',None)
    source_bytes=text.encode('utf-8') if retained else b''
    binding_encoding=None
    if retained and isinstance(revision,str) and re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',revision) and mode in ('100644','100755'):
        # The ordinary scanner may remove a UTF-8 BOM. Verify the
        # decoded text against the exact Git object, not just its label.
        git_hash=hashlib.sha1 if len(revision)==40 else hashlib.sha256
        for raw,encoding in ((source_bytes,'UTF8'),(b'\xef\xbb\xbf'+source_bytes,'UTF8_BOM_REMOVED')):
            if git_hash(b'blob '+str(len(raw)).encode('ascii')+b'\0'+raw).hexdigest()==revision:
                binding_encoding=encoding
                break
    bound=binding_encoding is not None
    omissions['unbound']=0 if bound else len(retained)
    source_text_sha=sha(source_bytes) if bound else None
    facts['nestedCallableComparison']=dict(state=response.get('nestedCallableState',response['state']),
        omissions=omissions,sites=[dict(lead,path=entry.path,revision=revision,mode=mode,
            sourceTextSha256=source_text_sha,sourceEncoding=binding_encoding) for lead in retained] if bound else [])
    facts['writtenNodeChildLaunches']=[dict(caller=w['caller'],line=w['line'],scope=w['scope'],
        path=PurePosixPath(entry.path).with_name(w['leaf']).as_posix(),executionEstablished=False)
        for w in response.get('writtenNodeChildLaunches',[]) if SYMBOL.fullmatch(w['caller'])
        and not SECRET_PATTERN.search(w['caller']+' '+w['leaf'])]
    if entry.path.startswith(('tools/smoke/','tests/')):
        facts['writtenOrderPreconditionLeads']=response.get('writtenOrderPreconditionLeads',[])
    facts['storageWrites']=response.get('storageWrites',[])
    facts['storageWritesOmitted']=response.get('storageWritesOmitted',0)
    facts['globalBooleanSignals']=response.get('globalBooleanSignals',[])
    facts['globalBooleanSignalsOmitted']=response.get('globalBooleanSignalsOmitted',0)
    facts['protocolTags']=[tag for tag in response.get('protocolTags',[]) if not SECRET_PATTERN.search(tag['name'])]
    facts['literalsOmitted']+=int(response.get('protocolTagsOmitted',False))
    flow=response.get('flow')
    if flow is not None:
        record_flow(cid,'javascript',flow,facts)
