"""Identity proposals are not issued identities. Never infer lineage from a name alone."""
import re
import uuid

NAMESPACE = uuid.UUID('04c109f8-b3b0-4e0f-9a31-d01875f1ec50')
MARKER = re.compile(r'^\s*(?://|#|/\*|<!--|--|;|REM\s)\s*@dex-id:\s*([0-9a-fA-F-]+)\s*(?:\*/|-->)?\s*$', re.I)


def identity(entry, commit, prefix, placement):
    if placement == 'inline-candidate' and prefix is not None:
        markers = [line for line in prefix if re.search(r'^\s*(?://|#|/\*|<!--|--|;|REM\s)\s*@dex-id:', line, re.I)]
        if markers:
            if len(markers) != 1:
                raise ValueError('Multiple identity markers: ' + entry.path)
            match = MARKER.fullmatch(markers[0])
            if not match:
                raise ValueError('Malformed identity marker: ' + entry.path)
            value = uuid.UUID(match.group(1))
            if value.version not in (4, 5) or str(value) != match.group(1).lower():
                raise ValueError('Invalid canonical identity: ' + entry.path)
            return str(value), 'observed-unqualified'
    return str(uuid.uuid5(NAMESPACE, commit + '\0' + entry.path)), 'genesis-proposed'
