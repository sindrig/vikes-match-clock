import unittest
from copy import deepcopy

from frontend_terraform_plan import LOG_CONFIG, disposition


def sample(target='staging'):
    name = f'vikes-{target}-match-clock-logs'
    before = {'bucket': name, 'id': name, 'rule': [{
        'blocked_encryption_types': ['SSE-C'],
        'apply_server_side_encryption_by_default': [{'sse_algorithm': 'AES256'}],
    }]}
    after = deepcopy(before)
    after['rule'][0]['blocked_encryption_types'] = []
    return {'format_version': '1.2', 'output_changes': {}, 'resource_changes': [{
        'address': LOG_CONFIG,
        'change': {'actions': ['update'], 'before': before, 'after': after,
                   'after_unknown': {'rule': [False]}},
    }]}


class FrontendPlanTest(unittest.TestCase):
    def test_preserves_only_the_isolated_known_delta_for_the_target(self):
        for target in ('staging', 'prod'):
            self.assertEqual(disposition(sample(target), target), 'preserve-live-log-policy')
        with self.assertRaises(ValueError):
            disposition(sample(), 'prod')

    def test_other_plans_use_the_saved_plan(self):
        plan = sample()
        plan['resource_changes'] = []
        self.assertEqual(disposition(plan, 'staging'), 'apply')

    def test_does_not_discard_other_infrastructure_or_output_changes(self):
        plan = sample()
        plan['resource_changes'].append({'address': 'other', 'change': {'actions': ['create']}})
        with self.assertRaises(ValueError):
            disposition(plan, 'staging')
        plan = sample()
        plan['output_changes']['frontend_bucket'] = {'actions': ['update']}
        with self.assertRaises(ValueError):
            disposition(plan, 'staging')

    def test_unknown_and_other_encryption_changes_stop_the_release(self):
        for key, value in [('after_unknown', {'rule': [True]}), ('actions', ['delete'])]:
            plan = sample()
            plan['resource_changes'][0]['change'][key] = value
            with self.assertRaises(ValueError):
                disposition(plan, 'staging')
        plan = sample()
        plan['resource_changes'][0]['change']['after']['bucket'] = 'other'
        with self.assertRaises(ValueError):
            disposition(plan, 'staging')
