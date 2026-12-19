"""Local pass reuse for allowlisted, in-process affected checks."""

import hashlib
import json
import os
import platform
import shutil
import stat
import tempfile
import time

from eveos_affected_selection import WATCHFUSION_SYNC, WATCHFUSION_SYNC_LAB, WORLD_BOOK_CLIENT, WORLD_BOOK_CLIENT_INPUTS


PURE_COMMANDS = {'world-book-client': WORLD_BOOK_CLIENT, 'watchfusion-sync': WATCHFUSION_SYNC}
WATCHFUSION = 'tools/WatchFusion/'
RULE_INPUTS = (
    'package.json', 'tools/hooks/pre-commit', 'tools/qualification/eveos_affected_passes.py',
    'tools/qualification/eveos_affected_selection.py', 'tools/qualification/eveos_qualification_manifest.py',
    'tools/qualification/eveos_timed_qualification.py', 'tools/qualification/eveos_timed_qualification_execution.py',
    'tools/qualification/eveos_qualification_manifest.v3.json',
)


def _sha_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


class AffectedPasses:
    def __init__(self, root, directory, *, reuse=True):
        self.root = root
        self.directory = directory
        self.reuse = reuse

    def run(self, runner, spec, evidence, **options):
        started = time.monotonic()
        witness = self.witness(spec)
        key = witness and witness['key']
        if spec['label'] == 'dex-contracts':
            prior, reason = None, 'named discovery requires fresh execution'
        else:
            prior, reason = self.lookup_evidence(spec, key)
        if prior and self.fingerprint(spec) == key:
            return {**prior, 'cacheDecision': reason, 'inputScope': witness['paths'],
                    'evidenceCheckSeconds': round(time.monotonic()-started, 4)}
        if prior:
            witness, key, reason = None, None, 'inputs changed during evidence verification'
        verified_at = time.monotonic()
        result = runner(spec, evidence, **options)
        executed_at = time.monotonic()
        result['evidenceDisposition'] = 'EXECUTED_PASS' if result['status'] == 'PASS' else result['status']
        result['cacheDecision'] = reason
        if key and result['status']!='INTERRUPTED':
            result.update(inputFingerprint=key, inputScope=witness['paths'])
            if self.fingerprint(spec) != key:
                result.pop('inputFingerprint', None)
                result.update(status='HELD', evidenceDisposition='HELD', inputChangedDuringGate=True,
                              reason='inputs changed during execution')
        elif prior and result['status'] == 'PASS':
            result.update(status='HELD', evidenceDisposition='HELD', reason=reason)
        result['evidenceCheckSeconds'] = round(verified_at-started+time.monotonic()-executed_at, 4)
        return result

    def retain(self, spec, result, evidence):
        # Only the orchestration owner can establish that a result was retained.
        key = result.get('inputFingerprint')
        if (key and result.get('execution') == 'executed' and result.get('status') != 'INTERRUPTED'
                and self.fingerprint(spec) == key):
            self.record(spec, key, result, evidence)

    def fingerprint(self, spec):
        witness = self.witness(spec)
        return witness and witness['key']

    def witness(self, spec):
        # Live, browser and security checks never get a key, even if another profile labels one pure.
        command = PURE_COMMANDS.get(spec['label'])
        argv = ['node', command]
        if (not command or os.environ.get('NODE_OPTIONS')
                or (spec['argv'], spec['category'], spec['resources']) != (argv, 'pure', [])):
            return None
        node = shutil.which('node')
        if not node:
            return None
        try:
            names = [*RULE_INPUTS, command]
            if command == WORLD_BOOK_CLIENT:
                names.extend(WORLD_BOOK_CLIENT_INPUTS)
            else:
                names.extend([WATCHFUSION+'package.json', WATCHFUSION+'package-lock.json'])
                for folder in (WATCHFUSION+'public', WATCHFUSION+'src/server', WATCHFUSION_SYNC_LAB):
                    names.extend(path.relative_to(self.root).as_posix() for path in (self.root/folder).rglob('*')
                                 if path.suffix in ('.js', '.mjs', '.cjs', '.json') and path.is_file())
            inputs = {}
            for name in sorted(set(names)):
                source = self.root / name
                info = source.lstat()
                if (not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                        or source.resolve() != source.absolute()):
                    return None
                inputs[name] = [stat.S_IMODE(info.st_mode), _sha_file(source)]
            # Only the digest is persisted. The executable, argv and inherited environment affect execution.
            material = [str(self.root), platform.platform(), node, _sha_file(node), argv,
                        spec.get('dependsOn', []), inputs, dict(os.environ)]
            return {'key': hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest(),
                    'paths': list(inputs)}
        except OSError:
            return None

    def _path(self, spec):
        return self.directory / (spec['label'] + '.json')

    def lookup(self, spec, fingerprint):
        return self.lookup_evidence(spec, fingerprint)[0]

    def _evidence_path(self, name):
        if not isinstance(name, str):
            raise ValueError('Invalid evidence path')
        path = self.root / name
        resolved = path.resolve(strict=True)
        if path.absolute() != resolved or not resolved.is_relative_to(self.root.resolve()) or not resolved.is_file():
            raise ValueError('Invalid evidence path')
        return resolved

    def lookup_evidence(self, spec, fingerprint):
        if not self.reuse:
            return None, 'fresh execution requested'
        if not fingerprint:
            return None, 'complete hermetic inputs unavailable or fresh lane required'
        try:
            pointer = json.loads(self._path(spec).read_bytes())
            receipt_path = self._evidence_path(pointer['receipt'])
            envelope = receipt_path.read_bytes()
            digest = hashlib.sha256(envelope).hexdigest()
            if digest != pointer['sha256']:
                return None, 'receipt integrity mismatch'
            receipt = json.loads(envelope)
            if receipt['fingerprint'] != fingerprint:
                return None, 'previous input key invalidated'
            if (receipt['schema'] != 1 or receipt['gate'] != spec['label'] or receipt['status'] != 'PASS'
                    or receipt['exitCode'] != 0):
                return None, 'previous outcome was ineligible'
            if _sha_file(self._evidence_path(receipt['log'])) != receipt['logSha256']:
                return None, 'log integrity mismatch'
            return {'gate': spec['label'], 'status': 'PASS', 'exitCode': 0, 'seconds': 0,
                    'category': spec['category'], 'resources': spec['resources'], 'dependencies': spec['dependsOn'],
                    'execution': 'reused', 'evidenceDisposition': 'REUSED_PASS', 'inputFingerprint': fingerprint,
                    'log': receipt['log'], 'previousSeconds': receipt['seconds'],
                    'sourceReceipt': pointer['receipt'], 'sourceReceiptSha256': digest,
                    'logSha256': receipt['logSha256']}, 'verified local receipt and log'
        except (OSError, ValueError, KeyError, TypeError):
            return None, 'missing or unreadable receipt or log'

    def record(self, spec, fingerprint, result, evidence):
        try:
            log_hash = _sha_file(self._evidence_path(result.get('log')))
        except (OSError, ValueError, RuntimeError):
            log_hash = None
        if log_hash is None or log_hash != result.get('logSha256'):
            if result['status'] == 'PASS':
                result.update(status='HELD', evidenceDisposition='HELD',
                              reason='execution log missing or changed before retention')
            return

        temp = None
        try:
            pointer_path = self._path(spec)
            receipt_path = evidence / (spec['label']+'-evidence.json')
            receipt = {'schema': 1, 'gate': spec['label'], 'fingerprint': fingerprint, 'status': result['status'],
                       'exitCode': result.get('exitCode'), 'seconds': result['seconds'],
                       'log': result['log'], 'logSha256': log_hash}
            envelope = json.dumps(receipt, sort_keys=True).encode('utf-8')
            with receipt_path.open('xb') as stream:
                stream.write(envelope)
            pointer = {'receipt': receipt_path.relative_to(self.root).as_posix(),
                       'sha256': hashlib.sha256(envelope).hexdigest()}
            result.update(sourceReceipt=pointer['receipt'], sourceReceiptSha256=pointer['sha256'])
            pointer_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=pointer_path.parent, delete=False) as stream:
                temp = stream.name
                json.dump(pointer, stream)
            os.replace(temp, pointer_path)
        except (OSError, ValueError):
            # A missing witness does not block current execution, but cannot seed a reused PASS.
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
