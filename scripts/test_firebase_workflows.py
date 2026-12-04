"""Check release prerequisites offline; never execute a deployment command."""

import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
SETUP = 'w9jds/setup-firebase@869785322147e6a53d463a55db0a5af1b4ce4ba6'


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

    def test_database_rules_precede_refresh_and_success_comment(self):
        for job, project, marker in (
            ('deploy-prod', 'vikes-match-clock-firebase', 'database:set'),
            ('deploy-staging', 'vikes-match-clock-staging', 'createComment'),
        ):
            with self.subTest(job=job):
                items = steps('build.yml', job)
                setup = self.setup_step(items, '11.9.0')
                [rules] = [
                    s for s in items
                    if 'deploy --only database' in s.get('run', '')
                ]
                self.assertIn(f' -P {project} ', rules['run'])
                [signal] = [
                    s for s in items
                    if marker in s.get('run', '')
                    or marker in s.get('with', {}).get('script', '')
                ]
                self.assert_order(items, setup, rules, signal)

    def test_functions_tests_precede_pinned_cli_and_deployment(self):
        items = steps('deploy-functions.yml', 'deploy')
        [tests] = [s for s in items if s.get('run') == 'npm test']
        [deploy] = [
            s for s in items if 'deploy --only functions' in s.get('run', '')
        ]
        self.assert_order(
            items, tests, self.setup_step(items, '15.28.1'), deploy
        )
