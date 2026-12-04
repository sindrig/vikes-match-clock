"""Validate release consumers without configuring AWS or contacting Firebase."""

import unittest
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / 'workflows'
PREFLIGHT = './.github/actions/download-clock-build'
FIELDS = ('artifact_id', 'revision', 'inventory_sha256')


def expression(prefix, field):
    return '${{ ' + prefix + '.' + field + ' }}'


def workflow_jobs(filename):
    return yaml.safe_load((WORKFLOWS / filename).read_text())['jobs']


class ReleasePreflightTest(unittest.TestCase):
    def assert_preflight_first(self, job, prefix):
        checkout, preflight = job['steps'][:2]
        self.assertTrue(checkout['uses'].startswith('actions/checkout@'))
        self.assertEqual(checkout['with']['ref'], expression(prefix, 'revision'))
        self.assertIs(checkout['with']['persist-credentials'], False)
        self.assertEqual(preflight['uses'], PREFLIGHT)
        self.assertEqual(
            preflight['with'], {f: expression(prefix, f) for f in FIELDS}
        )
        for step in (checkout, preflight):
            self.assertNotIn('if', step)
            self.assertNotIn('continue-on-error', step)

    def test_both_environments_consume_the_gated_build_before_mutation(self):
        jobs = workflow_jobs('build.yml')
        prefix = 'needs.build-clock.outputs'
        for frontend, functions in (
            ('deploy-prod', 'deploy-functions'),
            ('deploy-staging', 'deploy-functions-staging'),
        ):
            with self.subTest(frontend=frontend):
                self.assertEqual(
                    set(jobs[frontend]['needs']), {'build-clock', functions}
                )
                self.assert_preflight_first(jobs[frontend], prefix)
                call = jobs[functions]
                self.assertEqual(call['needs'], 'build-clock')
                self.assertEqual(
                    call['uses'], './.github/workflows/deploy-functions.yml'
                )
                for field in FIELDS:
                    self.assertEqual(
                        call['with'][field], expression(prefix, field)
                    )

    def test_reusable_functions_job_preflights_the_callers_exact_inputs(self):
        deploy = workflow_jobs('deploy-functions.yml')['deploy']
        self.assert_preflight_first(deploy, 'inputs')
