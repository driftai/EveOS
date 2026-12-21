"""Source-bound Markdown npm command and profile claims; never executes recipes."""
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


ARCHIVE = 'docs/EVEOS-QUALIFICATION-ENGINE-V2.md'
GUIDE = 'docs/EVEOS-QUALIFICATION-ENGINE-V3.md'
PROFILE_OWNER = 'tools/qualification/eveos_timed_qualification.py'
PROFILE_POLICY = 'tools/dex/markdown_npm_evidence.py'
MANIFEST_OWNER = 'tools/qualification/eveos_qualification_manifest.py'
STRICT_PROFILE_MANIFEST_OWNER = '771423c35a7ee1ef6c4f329f63afb447f0e0f3dd'
MARKDOWN = ('tools/dex/markdown_reference_evidence.py', 'tools/dex/markdown_fragments.py')
PINS = {
    ARCHIVE: '3aaf4e3770f5395b5ea8fffdf3be3f4379a01b88',
    GUIDE: '9a4340d013950d2cf829755752b83522ac70442d',
    PROFILE_OWNER: '76ec7375fd523ec8cab2cb5060a501b59a389416',
    'package.json': '4cc799efa0417f397c0f2de78fdb6560e09a9ce5',
    'tools/qualification/eveos_qualification_manifest.v3.json': 'bb58a297a87bdcbaf0cf457e764a61adcddbaec8',
    MANIFEST_OWNER: '7cfad8d09fac469b646b359cfc13f0c9ce8e9960',
}
SCOPE = (
    '| `npm run qualify:fast:timed` | Fast development feedback | No |',
    '| `npm run qualify:integration:timed` | Deep integration | No |',
    '| `npm run qualify:nexus:timed` | Nexus-focused guardrails and tests | No |',
)
ARCHIVE_HANDOFF = (
    '> Historical v2 baseline and AudioFlix optimization record. For current commands,',
    '> result semantics, and release execution, use [Qualification Engine v3](EVEOS-QUALIFICATION-ENGINE-V3.md).',
)
ARCHIVE_STATUS = (
    'in the ignored gate log. A partial profile can report `PASS` for its selected gates;',
    'that result cannot qualify a release. A failed or interrupted run cannot qualify a release.',
)
ARCHIVE_COMMAND = '| `npm run qualify:nexus:timed` | Partial plus final verify | Nexus unit checks use bounded concurrency; browser, ports and services remain serialized before canonical verify. |'


def profile_subjects(path, kind, source, observation):
    """Assess the authored source contract; no test, receipt, or denominator credit."""
    from cohort_populations import PopulationEvaluatorUnavailable
    from documentation_observations import CAP
    from snapshot import git
    from markdown_reference_evidence import unique_visible_claim

    if not hasattr(source, 'exact') or not (
        kind == 'contract-divergence' and path in (ARCHIVE, GUIDE)
        or kind == 'outdated-code' and path == ARCHIVE
    ):
        return {}, ()
    bindings = {name: oid for name, oid in PINS.items() if path == ARCHIVE or name != ARCHIVE}
    # The strict validator adds manifest rejection paths, not profile eligibility.
    if source.exact.get(MANIFEST_OWNER) == dict(mode='100644', oid=STRICT_PROFILE_MANIFEST_OWNER):
        bindings[MANIFEST_OWNER] = STRICT_PROFILE_MANIFEST_OWNER
    if any(source.exact.get(name) != dict(mode='100644', oid=oid) for name, oid in bindings.items()):
        return {}, ()
    policies = (PROFILE_POLICY, *MARKDOWN)
    try:
        for name in policies:
            source.verify_policy(name)
    except PopulationEvaluatorUnavailable:
        return {}, ()

    def claims(name, units):
        raw = git(source.arguments[0], 'cat-file', 'blob', bindings[name])
        if len(raw) > CAP: return False
        lines = raw.decode('utf-8').splitlines()
        return all(
            unique_visible_claim(lines, unit) for unit in units)

    if not claims(GUIDE, [(line,) for line in SCOPE]):
        return {}, ()
    if path == ARCHIVE and not claims(ARCHIVE, [ARCHIVE_HANDOFF, ARCHIVE_STATUS, (ARCHIVE_COMMAND,)]):
        return {}, ()
    subjects = {}
    if kind == 'contract-divergence':
        if path == GUIDE:
            for profile in ('fast', 'integration', 'nexus'):
                subjects[f'{profile}-partial-release-boundary'] = (PROFILE_OWNER,
                    f'Compare the documented npm {profile} profile with the report owner release eligibility rule.',
                    observation('PASS', f'The pinned npm alias selects {profile}; the exact report source '
                                'reserves release eligibility for complete verify or release profiles.'))
        else:
            subjects['archived-pass-vs-release-boundary'] = (PROFILE_OWNER,
                'Compare the archived result wording with current partial-profile eligibility.',
                observation('PASS', 'The exact archive states partial PASS cannot qualify release; '
                            'the current report source separates overall status from eligibility.'))
        subjects['remaining-report-obligations'] = (path,
            'Establish remaining supported fields, profile behavior and consumers.',
            observation('UNKNOWN', 'These written release boundaries do not test gate execution, '
                        'failure propagation, compatibility or complete consumer agreement.'))
    else:
        subjects['explicit-release-authority-handoff'] = (GUIDE,
            'Separate historical command instructions from the current authority.',
            observation('PASS', 'The exact archive names v3 as the authority. The former Nexus plus verify '
                        'command description is historical; the pinned current Nexus is a partial profile.'))
        subjects['declared-historical-purpose'] = (ARCHIVE,
            'Check the written purpose without implying operational authority.',
            observation('PASS', 'The archive retains its named baseline and AudioFlix optimization record.'))
        subjects['complete-supersession-unmeasured'] = (ARCHIVE,
            'Review remaining historical duties and retention separately.',
            observation('UNKNOWN', 'Neither current release ownership nor retention necessity covers all '
                        'historical profiles or other consumer responsibilities.'))
    return subjects, (*sorted(bindings), *policies)
