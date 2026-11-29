import argparse
import hashlib
import json
import os
import re
import subprocess
import sys


API_PREFIX = 'clock-api/v3/'
SCHEMA = 'clock-api-v3-runtime-source-v1'
REQUIRED = {'app/main.py', 'requirements.txt', 'run.sh'}
EXCLUDED = {
    '.python-version',
    'AGENTS.md',
    'export-openapi.py',
    'openapi.json',
    'pyproject.toml',
    'requirements-dev.txt',
    'runtime-source-manifest.py',
}
REQUIREMENT_PIN = re.compile(
    r'[A-Za-z0-9][A-Za-z0-9_.-]*==[0-9]+(?:\.[0-9]+)*'
)


def git(*args: str) -> bytes:
    return subprocess.check_output(
        ['git', '--no-replace-objects', *args],
        env={**os.environ, 'GIT_ALLOW_PROTOCOL': '', 'GIT_NO_LAZY_FETCH': '1'},
    )


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode(
        'ascii'
    )


def validate_requirements(content: bytes) -> None:
    for number, raw_line in enumerate(content.decode('utf-8').splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        if not REQUIREMENT_PIN.fullmatch(line):
            raise ValueError(f'unsupported requirements.txt line {number}')


def source_manifest(ref: str) -> dict[str, object]:
    tree = git('rev-parse', '--verify', '--end-of-options', f'{ref}^{{tree}}')
    entries = git(
        'ls-tree',
        '-r',
        '-z',
        '--full-tree',
        tree.decode('ascii').strip(),
        '--',
        API_PREFIX.rstrip('/'),
    )
    files = []
    for entry in entries.split(b'\0')[:-1]:
        metadata, raw_path = entry.split(b'\t', 1)
        path = raw_path.decode('utf-8').removeprefix(API_PREFIX)
        mode, kind, oid = metadata.decode('ascii').split()
        if kind != 'blob' or mode not in {'100644', '100755'}:
            raise ValueError(f'unsupported Git entry {path!r} ({mode})')
        if path in EXCLUDED or path.startswith('tests/'):
            continue
        if path not in REQUIRED and not path.startswith('app/'):
            raise ValueError(f'unclassified API path {path!r}')

        content = git('cat-file', 'blob', oid)
        if path == 'requirements.txt':
            validate_requirements(content)
        files.append(
            {
                'path': path,
                'mode': mode,
                'sha256': hashlib.sha256(content).hexdigest(),
            }
        )

    missing = REQUIRED - {entry['path'] for entry in files}
    if missing:
        paths = ', '.join(sorted(missing))
        raise ValueError(f'missing runtime paths: {paths}')
    files.sort(key=lambda entry: entry['path'])
    payload = {'schema': SCHEMA, 'files': files}
    return {
        **payload,
        'fingerprint': hashlib.sha256(canonical_json(payload)).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description='Manifest API runtime source inputs from a local Git tree.'
    )
    parser.add_argument(
        'tree', nargs='?', default='HEAD', help='Git tree-ish (default: HEAD)'
    )
    args = parser.parse_args()
    try:
        manifest = source_manifest(args.tree)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')
    print(json.dumps(manifest, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
