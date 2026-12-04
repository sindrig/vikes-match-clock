"""Guard the S3 action inputs without invoking either release job."""

import unittest
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/build.yml'
ACTION = 'reggionick/s3-deploy@04c48f45adfd7a34c66348cf9cd1b6cd117cc467'


class RootUploadPolicyTest(unittest.TestCase):
    def test_publishers_preserve_keys_outside_current_build(self):
        jobs = yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)['jobs']
        for name in ('deploy-prod', 'deploy-staging'):
            with self.subTest(job=name):
                [upload] = [
                    step for step in jobs[name]['steps']
                    if step.get('uses', '').startswith('reggionick/s3-deploy@')
                ]
                self.assertEqual(upload['uses'], ACTION)
                self.assertEqual(upload['with']['delete-removed'], 'false')
