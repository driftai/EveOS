"""Evidence bounds for separately defined unit populations."""
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from cell_review import require

OUTCOMES = ('beneficial','adverse','unknown','dormant','complementary','excluded')
MEASURES = {
    'tracked-markdown-destinations':dict(clause='documentation-vitality',unit='literal tracked link destination',
        contract='Destination resolves to a tracked regular file.',healthThresholds=True),
    'tracked-markdown-fragments':dict(clause='documentation-vitality',unit='tracked fragment reference',
        contract='Renderer-aligned supported destination anchor evidence.',healthThresholds=False),
    'first-party-line-policy':dict(clause='structural-hygiene',unit='cell subject to native line policy',
        contract='Source passes the owning first-party physical line policy.',healthThresholds=True),
    'direct-suite-reachability':dict(clause='dead-code',unit='enumerated direct-suite statement site',
        contract='Exact entry observed or static direct-suite unreachable witness.',healthThresholds=False),
    'direct-fixture-results':dict(clause='test-vitality',unit='cell and registered passing fixture pair',
        contract='Exact direct input participates in the pinned fixture result.',healthThresholds=False),
    'registered-functional-use':dict(clause='dead-file',unit='scanned first-party source cell',
        contract='Registered command, pinned direct fixture input, validated native contract or exact statement entry supplies bounded use evidence.',
        healthThresholds=False),
    'native-qualification-contract':dict(clause='test-vitality',unit='exact cell and named native qualification contract',
        contract='The registered pass marker and declared fixture inputs are bound to a fresh release.',healthThresholds=False),
}


def band(value,total):
    if value==total:
        return 'fully-fresh'
    percentage=value*100
    if percentage>=total*55:
        return 'maintainable'
    if percentage>=total*50:
        return 'critical-maintenance-boundary'
    return 'near-dead-review' if percentage<=total*20 else 'at-risk'


def percent(value,total,rounding):
    return float((Decimal(value)*100/total).quantize(Decimal('0.01'),rounding=rounding))


def bounds(outcomes, *, thresholds):
    require(outcomes.keys()<=set(OUTCOMES) and all(type(value) is int and value>=0 for value in outcomes.values()),
            'Invalid advisory unit outcomes')
    counts={key:outcomes.get(key,0) for key in OUTCOMES}
    denominator=sum(counts.values())-counts['excluded']
    result=dict(eligible=denominator,**counts)
    if denominator==0:
        return dict(result,boundsPercent=None,evidenceCoveragePercent=None,thresholdBand=None)
    favorable=counts['beneficial']
    best=denominator-counts['adverse']
    low,high=band(favorable,denominator),band(best,denominator)
    return dict(result,boundsPercent=[percent(favorable,denominator,ROUND_FLOOR),
                                      percent(best,denominator,ROUND_CEILING)],
                evidenceCoveragePercent=percent(favorable+counts['adverse'],denominator,ROUND_FLOOR),
                thresholdBand=(low if low==high else 'crosses-thresholds') if thresholds else None)


def cell_outcomes(row, statements, execution, scanned, contracts):
    clauses=row['clauses']
    result={}
    doc=clauses['documentation-vitality'].get('reproducibleObservation')
    size=clauses['structural-hygiene'].get('reproducibleObservation')
    if doc:
        result['tracked-markdown-destinations']={'beneficial':doc['eligible']-doc['failed'],'adverse':doc['failed']}
        if fragments:=doc.get('fragments'):
            result['tracked-markdown-fragments']={dict(PASS='beneficial',FAIL='adverse',UNASSESSED='unknown')[status]:count
                                                   for status,count in fragments.items()}
    if size:
        result['first-party-line-policy']={dict(PASS='beneficial',FAIL='adverse',UNRESOLVED='unknown')[size['result']]:1}
    fixtures=clauses['test-vitality'].get('producerFixtureObservations',[])
    if fixtures:
        result['direct-fixture-results']={'beneficial':len(fixtures)}
    if contracts:
        result['native-qualification-contract']={'beneficial':len(contracts)}
    if scanned and row['category']=='source-candidate':
        witnessed=bool(clauses['dead-file'].get('registeredCommandRoles') or fixtures or execution or contracts)
        result['registered-functional-use']={'beneficial' if witnessed else 'unknown':1}
    if statements and statements['state']=='MEASURED':
        total,adverse=statements['eligible'],statements['directlyUnreachable']
        positive=len(execution)
        require(positive+adverse<=total,'Statement outcomes exceed the enumerated denominator')
        result['direct-suite-reachability']={'beneficial':positive,'adverse':adverse,'unknown':total-adverse-positive}
    return result


def summarize(populations):
    return {key:bounds(outcomes,thresholds=MEASURES[key]['healthThresholds'])
            for key,outcomes in sorted(populations.items())}


def scope_bounds(rows):
    populations=defaultdict(Counter)
    for row in rows:
        for key,outcomes in row['advisory']['populations'].items():
            populations[key].update(outcomes)
    return summarize(populations)


def aggregate(rows, scope_cells):
    repository=defaultdict(Counter)
    subsystems=defaultdict(lambda:defaultdict(Counter))
    by_id={row['id']:row for row in rows}
    cell_counts=Counter()
    for row in rows:
        for key,outcomes in row['advisory']['populations'].items():
            repository[key].update(outcomes)
            cell_counts[key]+=1
            subsystems[row['subsystem']][key].update(outcomes)

    return dict(methods=MEASURES,cellCoverage=cell_counts,repository=summarize(repository),
                subsystems={key:summarize(value) for key,value in sorted(subsystems.items())},
                contexts={key:scope_bounds(by_id[cell] for cell in members) for key,members in sorted(scope_cells.items())},
                wholeHealthScore=None,semanticRedundancyBurden=None,obsolescenceBurden=None)
