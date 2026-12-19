"""Run the optional local GitHub-mode fragment reference renderer."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import unquote

from cell_review import HEX, canonical, require, unique_fields

ADAPTER = 'tools/dex/markdown_renderer.ps1'
POLICY = 'tools/dex/markdown_renderer.py'
EVIDENCE = 'tools/dex/markdown_reference_evidence.py'
INVALID_ESCAPE = re.compile(r'%(?![0-9A-Fa-f]{2})')
INERT_CONTENT = frozenset({'template','textarea','title','xmp','iframe','noembed','noframes','noscript','plaintext'})


class RenderedAnchors(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.names=set()
        self.links=[]
        self.inert=[]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if not self.inert:
            self.names.update(value for key,value in attrs if value and (key=='id' or tag=='a' and key=='name'))
            if tag=='a':
                self.links.extend(value for key,value in attrs if key=='href' and value)
        if tag in INERT_CONTENT:
            self.inert.append(tag)

    def handle_endtag(self, tag):
        if self.inert and self.inert[-1]==tag and tag!='plaintext':
            self.inert.pop()


def render_documents(executable, adapter, bodies):
    env={key:value for key,value in os.environ.items() if key.upper() not in ('PSMODULEPATH','DOTNET_STARTUP_HOOKS')}
    keys={str(index):path for index,path in enumerate(bodies)}
    result=subprocess.run([str(executable),'-NoLogo','-NoProfile','-NonInteractive','-File',str(adapter)],
                          input=canonical({key:bodies[path] for key,path in keys.items()}),
                          capture_output=True,check=True,timeout=90,env=env)
    data=json.loads(result.stdout.decode('utf-8-sig'),object_pairs_hook=unique_fields)
    require(data.get('engine')=='Markdig' and data.get('profile')=='GitHub'
            and HEX.fullmatch(data.get('binarySha256','')) and data['html'].keys()==keys.keys(),
            'Optional renderer result does not bind the requested Markdown population')
    identity={name:data[name] for name in ('engine','profile','version','binarySha256')}
    return {keys[key]:RenderedAnchors(html) for key,html in data['html'].items()},identity


def render_fragments(executable, adapter, bodies):
    documents,identity=render_documents(executable,adapter,bodies)
    return {path:document.names for path,document in documents.items()},identity


def bind_reference(repo, entries, executable):
    from cohort_populations import require_evaluator

    exact={entry.path:dict(mode=entry.mode,oid=entry.oid) for entry in entries}
    adapter=require_evaluator(repo,exact,ADAPTER)
    require_evaluator(repo,exact,POLICY)
    require_evaluator(repo,exact,EVIDENCE)
    executable=Path(executable).resolve(strict=True)
    require(executable.is_file(),'Reference renderer requires a PowerShell executable')

    def render(bodies):
        documents,identity=render_documents(executable,adapter,bodies)
        return ({path:document.names for path,document in documents.items()},
                {path:document.links for path,document in documents.items()},
                dict(identity,adapterBlob=exact[ADAPTER]['oid'],policyBlob=exact[POLICY]['oid'],
                     evidencePolicyBlob=exact[EVIDENCE]['oid']))

    return render


def checked_reference(fragment, target, anchors):
    if target not in anchors or INVALID_ESCAPE.search(fragment):
        return 'UNASSESSED'
    try:
        value=unquote(fragment,encoding='utf-8',errors='strict')
    except UnicodeDecodeError:
        return 'UNASSESSED'
    return 'PASS' if value in anchors[target] else 'FAIL'
