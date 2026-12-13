"""Bounded npm alias witnesses for exact Markdown command examples; never executes recipes."""
import json
import re

from cell_review import unique_fields
from markdown_fragments import COMMAND_FENCES, FENCE, document_lines

OWNER = 'tools/dex/markdown_npm_evidence.py'
LIMIT = 12
SEGMENT = '[A-Za-z0-9_][A-Za-z0-9_.-]*'
EXAMPLE = re.compile(
    rf'npm(?:\.cmd)?(?: --prefix ({SEGMENT}(?:/{SEGMENT})*))? '
    r'(?:run (?:--silent )?([A-Za-z0-9_][A-Za-z0-9_.:-]*)|(test))'
)
ROOT_CONTEXT = re.compile(
    r'(?:run from (?:the )?(?:eveos|repository|repo|project) root(?: in (?:windows )?powershell)?|'
    r'from (?:the )?(?:eveos|repository|repo|project) root(?:,? run(?: the following)?)?)[:.]?', re.I
)
PACKAGE_CONTEXT = re.compile(rf'From the \x60({SEGMENT}(?:/{SEGMENT})*)\x60 package directory:', re.I)
CHILD = re.compile(r'(?:node|python(?:3)?|py|npm(?:\.cmd)?)(?: [A-Za-z0-9_.:/=@-]+)+')


def invalid_constant(value):
    raise ValueError(f'Invalid JSON constant: {value}')


def scripts(raw):
    if '\ufffd' in raw:
        return {}
    try:
        value = json.loads(raw, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
    except (ValueError, RecursionError):
        return {}
    registered = value.get('scripts') if isinstance(value, dict) else None
    return registered if isinstance(registered, dict) else {}


def declared_context(line):
    if ROOT_CONTEXT.fullmatch(line):
        return ''
    if match := PACKAGE_CONTEXT.fullmatch(line):
        return match[1]
    return None


def preceding_context(lines, visible, opening):
    paragraph = opening - 1
    while paragraph >= 0 and not lines[paragraph].strip():
        paragraph -= 1
    return declared_context(lines[paragraph].strip()) if paragraph + 1 in visible else None


def npm_examples(lines, exact, read, document):
    """Resolve closed shell-fence examples only with a written, unambiguous base."""
    lines = tuple(lines)
    visible = {n for n, _ in document_lines(lines)}
    results, seen, manifests, previous = [], set(), {}, -1
    for number, raw in document_lines(lines, command_examples=True, only_fences=COMMAND_FENCES):
        if number != previous + 1:
            opening = number - 2
            fence = FENCE.match(lines[opening])
            comments = lines[opening][fence.end():].strip().casefold() not in ('cmd', 'bat')
            context = preceding_context(lines, visible, opening)
        previous = number
        line = re.sub(r'[ \t]+', ' ', raw.strip(' \t'))
        if number==opening+2 and comments and line.startswith('# '):
            comment_context=declared_context(line[2:])
            if comment_context is not None:
                context=comment_context if context in (None,comment_context) else None
        if not (match := EXAMPLE.fullmatch(line)):
            # Literal child invocations do not change the parent process's directory.
            # Do not interpret assignments, shell functions, location changes or chains.
            if line and not (comments and line.startswith('#')) and not CHILD.fullmatch(line):
                context = None
            continue
        prefix, alias, test = match.groups()
        name = alias or test
        if context is not None:
            path = '/'.join(part for part in (context,prefix,'package.json') if part)
        else:
            path = '/'.join(part for part in (prefix,'package.json') if part)
        key = path, name, context is not None
        if key in seen:
            continue
        if len(results) == LIMIT:
            results.append(dict(path=document, line=0, helper=OWNER,
                subject='npm-script-declaration-population', observed=[], absent=[],
                contract='Expose additional unassessed distinct fenced npm declarations.',
                unconfirmed=[f'More than {LIMIT} distinct literal examples; coverage is partial.']))
            break
        seen.add(key)
        tracked = context is not None and exact.get(path, {}).get('mode') in ('100644', '100755')
        if tracked and path not in manifests:
            manifests[path] = scripts(read(path))
        recipe = manifests.get(path, {}).get(name) if tracked else None
        present = isinstance(recipe, str) and bool(recipe.strip())
        evidence = f'{name} in {path}' if context is not None else f'{name}: repository-root context unconfirmed'
        contract = (f'Check the written npm alias at line {number} against {path} from {context or "repository root"}; no execution.'
                    if context is not None else f'Establish the directory context for the written npm alias at line {number}; no execution.')
        results.append(dict(path=path if tracked else document, line=number, helper=OWNER,
            subject=f'npm-script-declaration-{len(results)+1}', contract=contract,
            observed=[evidence] if present else [], absent=[], unconfirmed=[] if present else [evidence]))
    return results
