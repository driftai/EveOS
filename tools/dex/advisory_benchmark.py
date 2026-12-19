"""Evaluate top-k precision and recall against a bounded, auditable judgment set."""
import json

from cell_review import read_bounded, require, sha, unique_fields


def read_judgments(queries):
    raw=read_bounded(queries.absolute())
    corpus=json.loads(raw,object_pairs_hook=unique_fields)
    cases=corpus['cases']
    require(corpus['schema']=='eveos.dex.advisory-relevance.v1' and 1<=len(cases)<=64,'Invalid advisory benchmark')
    return raw,cases


def evaluate(search, paths, queries, limit):
    return evaluate_judgments(search,paths,limit,*read_judgments(queries))


def evaluate_judgments(search, paths, limit, raw, cases):
    results=[]
    prior=set()
    for case in cases:
        name=case['id']
        relevant=set(case['relevant'])
        require(name not in prior and 0<len(relevant)==len(case['relevant']) and relevant<=paths.keys(),
                'Invalid or stale advisory benchmark judgments')
        prior.add(name)
        ranked=search(case['query'],prefix=case.get('prefix'),limit=limit)
        hits=[row['path'] for row in ranked['results']]
        found=sum(path in relevant for path in hits)
        results.append(dict(id=name,query=case['query'],judgedRelevant=sorted(relevant),retrieved=hits,matches=ranked['matches'],
                            directCandidates=ranked.get('directCandidates'),hits=found,
                            precisionAtK=round(found/limit,6),recallAtK=round(found/len(relevant),6)))
    return dict(schema='eveos.dex.advisory-relevance-result.v1',judgmentsSha256=sha(raw),k=limit,
                precisionAtK=round(sum(row['precisionAtK'] for row in results)/len(results),6),
                recallAtK=round(sum(row['recallAtK'] for row in results)/len(results),6),results=results,
                scope='Manual relevance judgments with no exhaustive corpus recall claim.')
