"""Genesis: the owner-authorized baseline that turns living identities into issued ones.

Living identities (living_identity.py) are derived from Git, so nothing needs a registry. Genesis
records one sealed snapshot of them in tools/dex/genesis.json: the commit, the cell count and a
digest of every (id, path, birth) row, plus the advisory cell report summary at that commit.

Once genesis.json is committed, every cell active at the genesis commit is issued (generation 0).
A cell born later is issued by the commit that adds it, because that commit passed admission
(admission.py) on its way in. `--verify` keeps issuance honest: the sealed digest must still
reproduce at the genesis commit, and no issued identity may change or reappear under a new birth.
The ledger file format and its DRAFT status are unchanged, so existing readers keep working.
"""
import hashlib
import json
from pathlib import Path
import subprocess

from living_identity import derive
from snapshot import git

COMMAND = 'genesis'
GENESIS = 'tools/dex/genesis.json'
SCHEMA = 'eveos.dex.genesis.v1'


def digest(ledger):
    rows = sorted(f"{r['id']}\t{r['path']}\t{r['born']}" for r in ledger['records'] if r['state'] == 'active')
    return hashlib.sha256('\n'.join(rows).encode('utf-8')).hexdigest(), len(rows)


def load(repo, ref='HEAD'):
    if not git(repo, 'ls-tree', ref, '--', GENESIS).strip():
        return None
    data = json.loads(git(repo, 'show', f'{ref}:{GENESIS}'))
    if data.get('schema') != SCHEMA:
        raise ValueError('Unsupported genesis schema')
    return data


def seal(repo, ref, authorization, summary=None):
    ledger, suggestions = derive(repo, ref)
    if suggestions:
        raise ValueError(f'{len(suggestions)} open rename suggestions; decide them before Genesis')
    value, cells = digest(ledger)
    return dict(schema=SCHEMA, commit=ledger['commit'], tree=ledger['tree'], cells=cells, digest=value,
                authorization=authorization, cellReport=summary or {})


def issued(repo, ref='HEAD', ledger=None, base=None):
    """Issued view of the living ledger: generation 0 at genesis, later births by admission."""
    sealed = load(repo, ref)
    if sealed is None:
        return None
    if ledger is None and base is None:
        (ledger, _), cp = derive(repo, ref, checkpoint=sealed['commit'])
        base = cp[0] if cp is not None else derive(repo, sealed['commit'])[0]
    else:
        ledger = ledger or derive(repo, ref)[0]
        base = base or derive(repo, sealed['commit'])[0]
    generation0 = {r['id'] for r in base['records'] if r['state'] == 'active'}
    active = [r for r in ledger['records'] if r['state'] == 'active']
    return dict(genesis=sealed['commit'], generation0=sum(r['id'] in generation0 for r in active),
                bornSince=sum(r['id'] not in generation0 for r in active),
                retiredSince=len(generation0 - {r['id'] for r in active}), active=len(active), base=base)


def verify(repo, ref='HEAD'):
    """Problems with issuance at ref; an empty list means issuance holds."""
    sealed = load(repo, ref)
    if sealed is None:
        return ['No genesis.json at ' + ref]
    problems = []
    if subprocess.run(['git', '-C', str(repo), 'merge-base', '--is-ancestor', sealed['commit'], ref]).returncode:
        problems.append('Genesis commit is not an ancestor of ' + ref)
        return problems
    (head, _), cp = derive(repo, ref, checkpoint=sealed['commit'])
    base = cp[0] if cp is not None else derive(repo, sealed['commit'])[0]
    view = issued(repo, ref, head, base=base)
    value, cells = digest(view['base'])
    if (value, cells) != (sealed['digest'], sealed['cells']):
        problems.append(f'Genesis digest no longer reproduces ({cells} cells); lineage history was rewritten')
    born = {r['id']: r['born'] for r in view['base']['records']}
    for record in head['records']:
        if record['id'] in born and record['born'] != born[record['id']]:
            problems.append(f"Issued identity {record['id']} changed birth at {record['path']}")
    return problems


def cell_summary(repo):
    from cell_report import OUT
    meta = Path(repo) / OUT / 'cells.json'
    return json.loads(meta.read_text())['summary'] if meta.exists() else {}


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Seal, inspect or verify the Genesis baseline of issued identities')
    cmd.add_argument('--repo', type=Path, default=Path.cwd())
    cmd.add_argument('--ref', default='HEAD')
    cmd.add_argument('--seal', action='store_true', help='Write tools/dex/genesis.json for ref (owner authorized)')
    cmd.add_argument('--authorization', help='Who authorized Genesis and when (required with --seal)')
    cmd.add_argument('--verify', action='store_true', help='Exit 1 when issuance no longer holds')
    cmd.add_argument('--json', action='store_true')


def cli(args):
    if args.seal:
        if not args.authorization:
            raise SystemExit('--authorization is required to seal Genesis')
        data = seal(args.repo, args.ref, args.authorization, cell_summary(args.repo))
        if data['cellReport'].get('commit') != data['commit']:
            raise SystemExit('Run `dex cells` at the sealed commit first so Genesis records its cell report')
        (args.repo / GENESIS).write_text(json.dumps(data, indent=1, sort_keys=True) + '\n', encoding='utf-8')
        print('DEX_GENESIS sealed', data['commit'][:12], 'cells', data['cells'], 'digest', data['digest'][:12])
        return
    if args.verify:
        problems = verify(args.repo, args.ref)
        for problem in problems:
            print('DEX_GENESIS_PROBLEM', problem)
        print('DEX_GENESIS_OK' if not problems else 'DEX_GENESIS_FAILED', len(problems))
        raise SystemExit(1 if problems else 0)
    view = issued(args.repo, args.ref)
    if view is None:
        print('DEX_GENESIS none: identities are draft until Genesis is sealed')
        return
    view.pop('base')
    print(json.dumps(view, sort_keys=True) if args.json else
          'DEX_GENESIS ' + ' '.join(f'{k}={v if k != "genesis" else v[:12]}' for k, v in sorted(view.items())))
