import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().with_name('lambda_runtime_source_manifest.py')
LAUNCHER = b'#!/bin/bash\nexec python -m uvicorn app.main:app\n'


class RuntimeSourceManifestTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.api = self.repo / 'clock-api/v3'
        self.git('init', '--quiet', '--template=')
        self.git('config', 'core.autocrlf', 'false')
        self.git('config', 'core.filemode', 'false')
        self.write('run.sh', LAUNCHER)
        self.write('requirements.txt', b'uvicorn==0.24.0\n')
        self.write('app/main.py', b'from app import dependencies\n')
        self.write('app/dependencies.py', b'VALUE = 1\n')
        self.write('AGENTS.md', b'API guide\n')
        self.write('tests/test_api.py', b'API tests\n')
        self.git('add', '--', 'clock-api/v3')
        self.git('update-index', '--chmod=+x', '--', 'clock-api/v3/run.sh')
        self.tree = self.git('write-tree').decode('ascii')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo).strip()

    def write(self, path, content):
        destination = self.api / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)

    def save_tree(self):
        self.git('add', '-A', '--', 'clock-api/v3')
        return self.git('write-tree').decode('ascii')

    def run_manifest(self, tree):
        return subprocess.run(
            [sys.executable, str(SCRIPT), tree],
            cwd=self.repo,
            capture_output=True,
            text=True,
            check=False,
        )

    def manifest(self, tree):
        result = self.run_manifest(tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_rejected(self, tree, message):
        result = self.run_manifest(tree)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn(message, result.stderr)

    def test_lists_runtime_paths_with_blob_hashes_and_mode(self):
        result = self.manifest(self.tree)
        self.assertEqual(result['schema'], 'clock-api-v3-runtime-source-v1')
        self.assertEqual(
            [entry['path'] for entry in result['files']],
            [
                'app/dependencies.py',
                'app/main.py',
                'requirements.txt',
                'run.sh',
            ],
        )
        self.assertEqual(
            result['files'][-1],
            {
                'path': 'run.sh',
                'mode': '100755',
                'sha256': hashlib.sha256(LAUNCHER).hexdigest(),
            },
        )
        payload = json.dumps(
            {'schema': result['schema'], 'files': result['files']},
            sort_keys=True,
            separators=(',', ':'),
        ).encode('ascii')
        expected = hashlib.sha256(payload).hexdigest()
        self.assertEqual(result['fingerprint'], expected)

    def test_source_bytes_and_launcher_mode_change_fingerprint(self):
        baseline = self.manifest(self.tree)
        fingerprint = baseline['fingerprint']
        self.git('update-index', '--chmod=-x', '--', 'clock-api/v3/run.sh')
        mode_changed = self.manifest(self.git('write-tree').decode('ascii'))
        self.assertNotEqual(mode_changed['fingerprint'], fingerprint)
        launcher = {**baseline['files'][-1], 'mode': '100644'}
        self.assertEqual(mode_changed['files'][-1], launcher)
        self.git('update-index', '--chmod=+x', '--', 'clock-api/v3/run.sh')

        for path, content in (
            ('app/main.py', b'from app import dependencies as deps\n'),
            ('requirements.txt', b'uvicorn==0.24.1\n'),
            ('run.sh', LAUNCHER + b'\n'),
        ):
            with self.subTest(path=path):
                original = (self.api / path).read_bytes()
                self.write(path, content)
                result = self.manifest(self.save_tree())
                self.assertNotEqual(result['fingerprint'], fingerprint)
                pairs = zip(baseline['files'], result['files'], strict=True)
                changes = [
                    after['path'] for before, after in pairs if before != after
                ]
                self.assertEqual(changes, [path])
                self.write(path, original)

    def test_covers_added_renamed_and_removed_app_assets(self):
        baseline = self.manifest(self.tree)['fingerprint']
        asset = 'app/data/stations list.json'
        self.write(asset, b'{"stations": [1472]}\n')
        added = self.manifest(self.save_tree())
        self.assertNotEqual(added['fingerprint'], baseline)
        self.assertIn(asset, [entry['path'] for entry in added['files']])

        original = self.api / asset
        renamed = original.with_name('fallback.json')
        original.rename(renamed)
        result = self.manifest(self.save_tree())
        self.assertNotEqual(result['fingerprint'], added['fingerprint'])
        paths = [entry['path'] for entry in result['files']]
        self.assertIn('app/data/fallback.json', paths)
        self.assertNotIn(asset, paths)

        renamed.unlink()
        result = self.manifest(self.save_tree())
        self.assertEqual(result['fingerprint'], baseline)

    def test_excludes_known_non_runtime_changes_and_ignores_checkout(self):
        baseline = self.run_manifest(self.tree)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        self.write('AGENTS.md', b'Updated API guide\n')
        self.write('openapi.json', b'{"openapi": "3.1.0"}')
        self.write('requirements-dev.txt', b'-r requirements.txt\n')
        self.write('tests/fixtures/data.json', b'{}\n')
        (self.api / 'tests/test_api.py').unlink()
        development_tree = self.save_tree()
        self.assertNotEqual(development_tree, self.tree)

        self.write('app/main.py', b'unstaged edit\n')
        self.write('app/__pycache__/main.cpython-312.pyc', b'generated\n')
        self.write('sitecustomize.py', b'untracked startup hook\n')
        result = self.run_manifest(development_tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, baseline.stdout)

    def test_rejects_unknown_tracked_path(self):
        self.write('sitecustomize.py', b'tracked startup hook\n')
        self.assert_rejected(self.save_tree(), 'sitecustomize.py')

    def test_rejects_non_regular_tracked_entry(self):
        blob = self.git('rev-parse', f'{self.tree}:clock-api/v3/run.sh')
        oid = blob.decode('ascii')
        self.git(
            'update-index',
            '--add',
            '--cacheinfo',
            f'120000,{oid},clock-api/v3/app/link.py',
        )
        tree = self.git('write-tree').decode('ascii')
        self.assert_rejected(tree, 'app/link.py')

    def test_rejects_missing_required_path(self):
        (self.api / 'run.sh').unlink()
        self.assert_rejected(self.save_tree(), 'missing runtime paths: run.sh')

    def test_rejects_requirements_that_can_expand_the_input_boundary(self):
        for line in (
            b'-r tests/requirements.txt\n',
            b'package @ file:./wheel.whl\n',
        ):
            with self.subTest(line=line):
                self.write('requirements.txt', line)
                tree = self.save_tree()
                self.assert_rejected(tree, 'unsupported requirements.txt line')
