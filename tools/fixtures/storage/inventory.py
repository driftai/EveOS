"""Read-only literal consumer inventory of an explicit Git source."""
import hashlib,os,subprocess
from storage_support import need

def inventory(clone,commit):
    routes=('load','status','path','save','pick-folder','normalize-filenames','backup-layer','import-layer','gemini-context','progress')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1',GIT_NO_LAZY_FETCH='1',GIT_OPTIONAL_LOCKS='0',GIT_TERMINAL_PROMPT='0')
    base=['git','-c','core.fsmonitor=false','-C',str(clone)]
    results={};total=0
    def collect(needle):
        nonlocal total
        needle=needle.encode()
        proc=subprocess.run(base+['grep','-l','-z','-I','-F','-e',needle.decode(),commit,'--','js','EveOS.html'],env=env,capture_output=True,timeout=30)
        need(proc.returncode in (0,1) and len(proc.stdout)<=1024*1024,'Endpoint inventory failed')
        rows=[]
        for entry in proc.stdout.split(b'\0'):
            if not entry:continue
            prefix=commit.encode()+b':';need(entry.startswith(prefix),'Unexpected grep source')
            name=entry[len(prefix):].decode('utf-8');need(name=='EveOS.html' or name.startswith('js/'),'Unexpected inventory path')
            need(all(x not in ('','.','..') for x in name.split('/')) and '\\' not in name and ':' not in name,'Unsafe inventory path')
            result=subprocess.run(base+['cat-file','blob',commit+':'+name],env=env,capture_output=True,timeout=30)
            need(result.returncode==0 and len(result.stdout)<=8*1024*1024,'Source inventory blob unavailable')
            raw=result.stdout;lines=[i for i,line in enumerate(raw.splitlines(),1) if needle in line]
            need(lines,'Source inventory mismatch');total+=len(lines);need(total<=5000,'Inventory hit budget exceeded')
            rows.append({'path':name,'gitBlob':hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest(),'lines':lines})
        return rows
    for route in routes: results[route]=collect('/api/eve-state/modular/'+route)
    literal_total=total
    # Literal public API names catch indirect consumers that endpoint-only grep misses.
    symbols=('setStorePath','getStorePath','pickFolderPath','backupLayer','importLayer','normalizeBookmarkFilenames','inspectTransactionRecovery','resolveTransactionRecovery')
    calls={symbol:collect(symbol) for symbol in symbols}
    need(results['save'] and results['path'],'Missing expected endpoint consumers')
    return {'status':'PASS','commit':commit,'literalHits':literal_total,'routes':results,'apiSymbolHits':total-literal_total,'apiSymbols':calls,'limitations':'Literal endpoint and API symbol references only; declarations and comments may match. Dynamic calls and actual UI execution require separate analysis. No source text exported.'}
