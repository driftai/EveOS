"""Validate complete comparable disk fixture evidence."""
import math
from storage_support import need

def profile_valid(value,count,ops):
    need(value['status']=='PASS' and value['fixture']=='actual-storage' and value['bookmarks']==count and value['initialFiles']>=count,'Profile identity incomplete')
    need(all(value[k] is True for k in ('sourcePreserved','staleRejected','journalRetired','logicalProjectionMatches')),'Profile safety witness missing')
    need([x['operation'] for x in value['operations']]==ops,'Profile operation sequence drift')
    for row in value['operations']:
        need(type(row['wallSeconds']) in (float,int) and math.isfinite(row['wallSeconds']) and row['wallSeconds']>=0,'Invalid operation timing')
        for v in row['phases'].values():need(type(v['calls']) is int and v['calls']>=0 and type(v['seconds']) in (float,int) and math.isfinite(v['seconds']) and v['seconds']>=0,'Invalid phase timing')
    return value
