"""Replay exact graph evidence and produce a context view and bounded summary."""
import argparse
import hashlib
import json
from pathlib import Path
from interconnectivity import build,summarize,context_review
from invalidation import plan
from ledger_genesis import canonical


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--graph',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--previous',type=Path)
    a=p.parse_args()
    raw=a.graph.read_bytes();graph=json.loads(raw)
    view=build(graph);data=canonical(view)
    summary=summarize(view)
    summary.update(status='DEX03B_INTERCONNECTIVITY_PASS',commit=graph['commit'],tree=graph['tree'],
                   inventoryCount=len(graph['nodes']),graphSha256=hashlib.sha256(raw).hexdigest(),
                   contextSha256=hashlib.sha256(data).hexdigest())
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'contexts.json').write_bytes(data)
    if a.previous:
        old=json.loads(a.previous.read_bytes());prior=build(old)
        impact=plan(old,graph)
        changed={x['id'] for x in impact['candidates']}
        (a.out/'context-review.json').write_bytes(canonical(context_review(prior,view,changed)))
    (a.out/'summary.json').write_bytes(canonical(summary))
    print(summary['status'],json.dumps(summary,sort_keys=True))


if __name__=='__main__':main()
