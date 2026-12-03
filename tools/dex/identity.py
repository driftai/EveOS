"""Identity proposals are not issued identities. Never infer lineage from a name alone."""
import io
from pathlib import PurePosixPath
import re
import tokenize
import uuid

NAMESPACE = uuid.UUID('04c109f8-b3b0-4e0f-9a31-d01875f1ec50')
MARKER_PREFIX_LINES = 32
MARKER = re.compile(r'^\s*(//|#|/\*|<!--|REM\s+)\s*@dex-id:\s*(.*?)\s*$', re.I)
MARKER_VALUE = re.compile(r'[0-9a-fA-F-]+')
CLOSERS = {'/*':'*/', '<!--':'-->'}
SLASH_LANGUAGES = {'.js','.mjs','.cjs','.ts','.tsx','.jsx','.cs','.cpp','.c','.h','.rs','.go','.java'}
CONVENTIONS = {'.py':{'#'}, '.sh':{'#'}, '.ps1':{'#'}, '.bat':{'rem'}, '.css':{'/*'}, '.html':{'<!--'}}


def python_comments(lines):
    # Tokens emitted before an incomplete string or expression still identify actual comments.
    stream = io.StringIO('\n'.join(lines)+'\n')
    try:
        for token in tokenize.generate_tokens(stream.readline):
            if token.type == tokenize.COMMENT and not token.line[:token.start[1]].strip():
                yield token.string
    except (tokenize.TokenError, IndentationError):
        return


def markers(path, prefix):
    suffix = PurePosixPath(path).suffix.lower()
    openings = {'//','/*'} if suffix in SLASH_LANGUAGES else CONVENTIONS.get(suffix, set())
    lines = prefix[:MARKER_PREFIX_LINES]
    for line in python_comments(lines) if suffix == '.py' else lines:
        match = MARKER.fullmatch(line)
        if match and match[1].strip().lower() in openings:
            yield match


def identity(entry, commit, prefix, placement):
    if placement == 'inline-candidate' and prefix is not None:
        candidates = list(markers(entry.path, prefix))
        if candidates:
            if len(candidates) != 1:
                raise ValueError('Multiple identity markers: ' + entry.path)
            opening, payload = candidates[0].groups()
            closer = CLOSERS.get(opening)
            candidate = payload.removesuffix(closer).rstrip() if closer else payload
            if (closer and not payload.endswith(closer)) or not MARKER_VALUE.fullmatch(candidate):
                raise ValueError('Malformed identity marker: ' + entry.path)
            try:
                value = uuid.UUID(candidate)
            except ValueError as error:
                raise ValueError('Invalid canonical identity: ' + entry.path) from error
            if value.version not in (4, 5) or str(value) != candidate.lower():
                raise ValueError('Invalid canonical identity: ' + entry.path)
            return str(value), 'observed-unqualified'
    return str(uuid.uuid5(NAMESPACE, commit + '\0' + entry.path)), 'genesis-proposed'
