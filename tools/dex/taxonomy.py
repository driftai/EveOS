"""Extend the coarse Genesis taxonomy without asserting semantic health."""
from pathlib import PurePosixPath


def refine(path, category, placement, basis):
    if category != 'unclassified':
        return category, placement, basis
    p = PurePosixPath(path)
    suffix = p.suffix.lower()
    if p.name == 'LICENSE':
        kind, reason = 'legal-document', 'license filename'
    elif p.name == '.gitkeep':
        kind, reason = 'directory-marker', 'directory retention marker'
    elif path.startswith('tools/hooks/') and len(p.parts)==3:
        kind, reason = 'git-hook', 'hook directory; execution contract unverified'
    elif p.name.endswith('.js.part'):
        kind, reason = 'source-fragment', 'JavaScript fragment suffix; assembly contract unverified'
    elif suffix in ('.cmd','.vbs'):
        kind, reason = 'script-candidate', 'Windows script extension'
    elif suffix in ('.crt','.key','.pem','.pfx','.p12'):
        kind, reason = 'security-material-review', 'sensitive-looking extension; metadata only; content not inspected'
    elif suffix in ('.png','.jpg','.jpeg','.svg','.ico','.webp','.gif'):
        kind, reason = 'asset-candidate', 'image extension; role and provenance unverified'
    else:
        return category, placement, basis
    return kind, 'external-proposal', reason
