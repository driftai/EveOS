"""Read-only capability and direct-statement evidence from the native Git scan."""
import ast
import json
import os
from pathlib import PurePosixPath
import re
import subprocess
import sys

from cell_review import canonical, require, sha
from flow_evidence import python_tree_sites
from js_measurement import EXTENSIONS, PARSER_SHA, SENSOR
from review_pack_measurement import StatementUnits
from structural_measurement import tree_definitions

SYMBOL = re.compile(r'[A-Za-z_$][\w$.]{0,139}',re.ASCII)
API_ROUTE = re.compile(r"""(["'])(/api/[a-zA-Z0-9][a-zA-Z0-9_./-]{0,150})\1""")
HEADING = re.compile(r'^ {0,3}#{1,6}\s+([^\r\n]{1,150})$')
SECRET_PATTERN = re.compile(r'AIza[0-9A-Za-z_-]{35}|AKIA[0-9A-Z]{16}|[0-9a-f]{40,}',re.I)
MAX_SYMBOLS = 256
MAX_LITERALS = 96
DEPRECATION = re.compile(r'^\s*(?:(?:/\*+|\*|//)\s*@deprecated\b|@(?:warnings\.)?deprecated\b)',re.I)


def written_json_decoder_policy(raw, callable_name):
    """Describe one explicitly spelled json.loads call, never execute a decoder."""
    if len(raw)>262144:
        return None
    try:
        tree=ast.parse(raw)
    except (SyntaxError,ValueError,RecursionError):
        return None
    if not any(isinstance(node,ast.Import) and any(alias.name=='json' and alias.asname is None
               for alias in node.names) for node in tree.body):
        return None
    funcs=[node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))
           and node.name==callable_name and not node.decorator_list]
    if len(funcs)!=1:
        return None
    pending=list(funcs[0].body)
    sites=[]
    while pending:
        node=pending.pop()
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef,ast.Lambda)):
            continue
        if (isinstance(node,ast.Call) and isinstance(node.func,ast.Attribute)
                and isinstance(node.func.value,ast.Name) and node.func.value.id=='json' and node.func.attr=='loads'):
            sites.append(node)
        pending.extend(ast.iter_child_nodes(node))
    if (len(sites)!=1 or len(sites[0].args)!=1 or isinstance(sites[0].args[0],ast.Starred)
            or any(keyword.arg is None for keyword in sites[0].keywords)):
        return None
    site=sites[0]
    hooks=[keyword.value for keyword in site.keywords if keyword.arg=='object_pairs_hook']
    if not hooks:
        return dict(line=site.lineno,mode='NO_EXPLICIT_PAIRS_HOOK')
    if len(hooks)==1 and isinstance(hooks[0],ast.Name):
        return dict(line=site.lineno,mode='NAMED_PAIRS_HOOK',symbol=hooks[0].id)
    return None


def written_json_decoder_comparison(left, left_name, right, right_name):
    modes=[written_json_decoder_policy(left,left_name),written_json_decoder_policy(right,right_name)]
    state=('UNKNOWN' if None in modes else
           'DIFFERENT_WRITTEN_HOOK_MODES' if modes[0]['mode']!=modes[1]['mode'] else 'SAME_WRITTEN_HOOK_MODE')
    return dict(state=state,consumer=modes[0],owner=modes[1],
                effectiveDecoderPolicyEstablished=False,wholeClauseClosed=False)


def python_shape(text):
    try:
        tree = ast.parse(text,type_comments=True)
    except (SyntaxError, ValueError, RecursionError):
        return None,0,[],0
    symbols = []
    count=omitted=0
    for node in ast.walk(tree):
        count+=1
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            if len(symbols)<MAX_SYMBOLS:
                symbols.append(dict(name=node.name,line=node.lineno,kind=type(node).__name__))
            else:
                omitted+=1
    return tree,count,symbols,omitted


def textual_facets(text, suffix):
    routes = []
    for match in API_ROUTE.finditer(text):
        value = match[2]
        if not SECRET_PATTERN.search(value):
            routes.append(value)
    routes = sorted(set(routes))
    headings = []
    if suffix=='.md':
        # Headings are lexical lookup hints, including examples. The document
        # link analyzer separately checks its narrower destination population.
        headings = [match[1].strip() for line in text.splitlines() if (match:=HEADING.fullmatch(line))
                    and not SECRET_PATTERN.search(match[1])]
    return routes[:MAX_LITERALS],headings[:MAX_LITERALS],max(0,len(routes)-MAX_LITERALS)+max(0,len(headings)-MAX_LITERALS)


def summary_flow(measured):
    return dict(state=measured['state'],language=measured['language'],eligible=measured['sites'],
                directlyUnreachable=measured['provenUnreachableSites'],limitation=measured['limitation'])


class SourceInventory:
    def __init__(self, parser, retained_ids=()):
        self.parser = parser
        self.retained_ids = frozenset(retained_ids)
        self.cells = {}
        self.measurements = {}
        self.worker = None
        self.instrument = dict(python=list(sys.version_info[:3]),acornSha256=None,node=None)

    def __enter__(self):
        if self.parser is not None:
            require(sha(self.parser.read_bytes())==PARSER_SHA,'Advisory parser hash mismatch')
            env = {key:value for key,value in os.environ.items() if key.upper() not in ('NODE_OPTIONS','NODE_PATH')}
            self.instrument.update(acornSha256=PARSER_SHA,node=subprocess.check_output(
                ['node','--version'],env=env,timeout=10).decode('ascii').strip())
            self.worker = subprocess.Popen(['node',str(SENSOR),str(self.parser.resolve()),PARSER_SHA],
                                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env)
        return self

    def __exit__(self, exc_type, *_):
        if self.worker is not None:
            try:
                if exc_type is not None:
                    self.worker.kill()
                else:
                    self.worker.stdin.close()
                code = self.worker.wait(timeout=15)
                if exc_type is None:
                    require(code==0,'Advisory JavaScript parser failed')
            finally:
                if self.worker.poll() is None:
                    self.worker.kill()
                    self.worker.wait()
                self.worker.stdin.close()
                self.worker.stdout.close()

    def javascript(self,text,suffix):
        if self.worker is None:
            return dict(state='PARSE_NOT_REQUESTED',units=[])
        self.worker.stdin.write(canonical(dict(source=text,extension=suffix,inventory=True)))
        self.worker.stdin.flush()
        raw = self.worker.stdout.readline()
        require(bool(raw),'Missing advisory JavaScript parser response')
        return json.loads(raw)

    def observe(self,cid,entry,_profile,text,roles):
        suffix=PurePosixPath(entry.path).suffix.lower()
        routes,headings,omitted=textual_facets(text,suffix)
        facts=dict(symbols=[],protocolTags=[],apiLiterals=routes,headings=headings,literalsOmitted=omitted,
                   deprecationLines=[] if suffix in EXTENSIONS else
                       [index for index,line in enumerate(text.splitlines(),1) if DEPRECATION.match(line)][:32],
                   roles=[dict(family=family,operation=operation,key=sha(key.encode('utf-8')))
                          for family,operation,key in sorted(roles)],
                   statements=None,definitions=[])
        if suffix in EXTENSIONS:
            response=self.javascript(text,suffix)
            facts.update(symbols=response.get('symbols',[]),
                         deprecationLines=response.get('deprecationLines',[]),
                         symbolsOmitted=response.get('symbolsOmitted',0),
                         definitionState=response['state'])
            facts['definitions']=response['units']
            facts['storageWrites']=response.get('storageWrites',[])
            facts['storageWritesOmitted']=response.get('storageWritesOmitted',0)
            facts['globalBooleanSignals']=response.get('globalBooleanSignals',[])
            facts['globalBooleanSignalsOmitted']=response.get('globalBooleanSignalsOmitted',0)
            facts['protocolTags']=[tag for tag in response.get('protocolTags',[]) if not SECRET_PATTERN.search(tag['name'])]
            facts['literalsOmitted']+=int(response.get('protocolTagsOmitted',False))
            flow=response.get('flow')
            if flow is not None:
                self.record_flow(cid,'javascript',flow,facts)
        elif suffix=='.py':
            tree,count,facts['symbols'],facts['symbolsOmitted']=python_shape(text)
            self.record_flow(cid,'python',python_tree_sites(tree,count,include_units=True),facts)
            facts['definitionState']='PARSE_OR_BUDGET_UNAVAILABLE'
            if facts['statements']['state'] in ('MEASURED','NO_ELIGIBLE_SITES'):
                try:
                    facts['definitions']=tree_definitions(tree,count)
                except (SyntaxError,ValueError,RecursionError,OverflowError):
                    pass
                else:
                    facts['definitionState']='MEASURED' if facts['definitions'] else 'NO_ELIGIBLE_DEFINITIONS'
        facts['symbols']=[row for row in facts['symbols'] if SYMBOL.fullmatch(row['name'])
                          and not SECRET_PATTERN.search(row['name'])]
        for symbol in facts['symbols']:
            route=symbol.get('ownerRoute')
            if route and (not SYMBOL.fullmatch(route['target']) or SECRET_PATTERN.search(route['target'])):
                del symbol['ownerRoute']
        for definition in facts['definitions']:
            if definition.get('symbol') and (not SYMBOL.fullmatch(definition['symbol'])
                                             or SECRET_PATTERN.search(definition['symbol'])):
                del definition['symbol']
        self.cells[cid]=facts

    def record_flow(self,cid,language,report,facts):
        measured=StatementUnits._report(language,report)
        facts['statements']=summary_flow(measured)
        if cid in self.retained_ids:
            self.measurements[cid]=dict(measurement=measured)
