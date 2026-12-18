"""Check release prerequisites offline; never execute a deployment command."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
SETUP = 'w9jds/setup-firebase@869785322147e6a53d463a55db0a5af1b4ce4ba6'
GATE = (
    'env -i PATH="$PATH" timeout --signal=KILL 90s '
    'python -IB scripts/verify_frontend_release.py verify '
    '--environment {target} --build ./build '
    '--source "$GITHUB_RUN_ID/$GITHUB_RUN_ATTEMPT/$ARTIFACT_ID/$GITHUB_SHA"'
)
FAKE_CURL = r'''
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

assert 'FIREBASE_TOKEN' not in os.environ
url = urlsplit(sys.argv[-1])
assert url.netloc == 'klukka.irdn.is'
case = Path('case').read_text()
asset = url.path.endswith('.js')
mime = 'application/javascript' if asset else 'text/html'
filename = '/index.html' if url.path == '/' else url.path
data = Path('build' + filename).read_bytes()
if case == url.path:
    data = b'x' * len(data)
if case == 'mime' and asset:
    mime = 'text/html'
headers = f'HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\n\r\n'
sys.stdout.buffer.write(headers.encode() + data)
if case == 'timeout' and asset:
    sys.exit(28)
'''


def steps(workflow, job):
    doc = yaml.load((WORKFLOWS / workflow).read_text(), Loader=yaml.BaseLoader)
    return doc['jobs'][job]['steps']


class FirebaseWorkflowTest(unittest.TestCase):
    def test_staging_jobs_and_notice_share_one_routing_condition(self):
        doc = yaml.load(
            (WORKFLOWS / 'build.yml').read_text(), Loader=yaml.BaseLoader
        )
        jobs = doc['jobs']
        frontend = ' '.join(jobs['deploy-staging']['if'].split())
        functions = ' '.join(jobs['deploy-functions-staging']['if'].split())
        self.assertEqual(frontend, functions)
        self.assertIn('github.event.pull_request.labels.*.name', frontend)
        self.assertIn('github.event.label.name', frontend)
        [notice] = [
            step for step in jobs['notify']['steps']
            if step.get('id') == 'outcome'
        ]
        selector = ' '.join(notice['env']['RELEASE_TARGET'].split())
        self.assertIn(
            f"({frontend}) && 'Staging' || 'validation-only'", selector
        )

    def setup_step(self, items, version):
        [setup] = [
            s for s in items
            if s.get('uses', '').startswith('w9jds/setup-firebase@')
        ]
        self.assertEqual(setup['uses'], SETUP)
        self.assertEqual(setup['with']['tools-version'], version)
        self.assertEqual(
            setup['with']['firebase_token'], '${{ secrets.FIREBASE_TOKEN }}'
        )
        return setup

    def assert_order(self, items, *ordered):
        positions = [items.index(s) for s in ordered]
        self.assertEqual(positions, sorted(positions))
        for step in ordered:
            self.assertNotIn('continue-on-error', step)
            self.assertNotIn('if', step)  # Default: only after success.

    def test_published_bytes_gate_refresh_and_success_comment(self):
        for job, target, suffix, marker in (
            ('deploy-prod', 'production', 'firebase', 'database:set'),
            ('deploy-staging', 'staging', 'staging', 'createComment'),
        ):
            with self.subTest(job=job):
                items = steps('build.yml', job)
                [upload] = [
                    s for s in items
                    if s.get('uses', '').startswith('reggionick/s3-deploy@')
                ]
                self.assertEqual(upload['with']['folder'], './build')
                setup = self.setup_step(items, '11.9.0')
                [rules] = [
                    s for s in items
                    if 'deploy --only database' in s.get('run', '')
                ]
                self.assertIn(f' -P vikes-match-clock-{suffix} ', rules['run'])
                [gate] = [
                    s for s in items
                    if 'verify_frontend_release.py' in s.get('run', '')
                ]
                self.assertEqual(gate['run'], GATE.format(target=target))
                self.assertEqual(
                    gate['env'],
                    {
                        'ARTIFACT_ID': '${{ needs.build-clock.outputs.artifact_id }}'
                    },
                )
                [signal] = [
                    s for s in items
                    if marker in s.get('run', '')
                    or marker in s.get('with', {}).get('script', '')
                ]
                self.assert_order(items, upload, setup, rules, gate, signal)
                if target == 'staging':
                    self.assertNotIn('database:set', str(items))

    def test_only_matching_public_bytes_allow_the_signal(self):
        # Exercise the pinned command above, never arbitrary workflow shell.
        # An isolated PATH contains no real curl or deployment tools.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'scripts').mkdir()
            verifier = Path(__file__).with_name('verify_frontend_release.py')
            shutil.copy(verifier, root / 'scripts')
            for name in ('env', 'timeout'):
                (root / name).symlink_to(shutil.which(name))
            (root / 'python').symlink_to(sys.executable)
            curl = root / 'curl'
            curl.write_text(f'#!{sys.executable} -I\n' + FAKE_CURL)
            curl.chmod(0o700)
            build = root / 'build'
            (build / 'assets').mkdir(parents=True)
            js = '/assets/index-Ab12_cdE.js'
            (build / 'index.html').write_text(
                f'<script type="module" src="{js}"></script>'
            )
            command = GATE.format(target='production') + '\n: >signal'
            cases = ('/', '/index.html', js, 'mime', 'timeout', 'ok', 'missing')
            for case in cases:
                with self.subTest(case=case):
                    (root / 'case').write_text(case)
                    (build / js[1:]).write_bytes(b'current')
                    if case == 'missing':
                        (build / js[1:]).unlink()
                    signal = root / 'signal'
                    signal.unlink(missing_ok=True)
                    result = subprocess.run(
                        ['/bin/bash', '-ec', command],
                        env={
                            'PATH': directory,
                            'GITHUB_RUN_ID': '123',
                            'GITHUB_RUN_ATTEMPT': '1',
                            'ARTIFACT_ID': '456',
                            'GITHUB_SHA': 'a' * 40,
                            'FIREBASE_TOKEN': 'synthetic',
                        },
                        cwd=root,
                        capture_output=True,
                        timeout=10,
                    )
                    self.assertEqual(
                        signal.exists(), case == 'ok', result.stderr
                    )
                    if case == 'missing':
                        self.assertEqual(result.returncode, 2)
                        continue
                    self.assertEqual(result.returncode, int(case != 'ok'))
                    report = json.loads(result.stdout)
                    self.assertEqual(
                        report['current']['source'], '123/1/456/' + 'a' * 40
                    )
                    failed = [
                        r['path'] for r in report['results'] if not r['matched']
                    ]
                    expected = js if case in ('mime', 'timeout') else case
                    self.assertEqual(failed, [] if case == 'ok' else [expected])

    def test_functions_tests_precede_pinned_cli_and_deployment(self):
        items = steps('deploy-functions.yml', 'deploy')
        [tests] = [s for s in items if s.get('run') == 'npm test']
        [deploy] = [
            s for s in items if 'deploy --only functions' in s.get('run', '')
        ]
        self.assert_order(
            items, tests, self.setup_step(items, '15.28.1'), deploy
        )
