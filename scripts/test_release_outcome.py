import unittest

from release_outcome import summarize


class ReleaseOutcomeTest(unittest.TestCase):
    def test_validation_only_uses_required_gate(self):
        for status in ('success', 'failure', 'cancelled', 'skipped'):
            with self.subTest(status=status):
                self.assertEqual(
                    summarize(
                        'validation-only',
                        {
                            'build-clock': {'result': status},
                            'deploy-prod': {'result': 'skipped'},
                        },
                    ),
                    (status == 'success', f'Validation only: {status}.'),
                )

    def test_selected_jobs_determine_outcome(self):
        for target, functions, frontend in (
            ('Staging', 'deploy-functions-staging', 'deploy-staging'),
            ('Production', 'deploy-functions', 'deploy-prod'),
        ):
            for gate, fn, web, expected in (
                (
                    'failure', 'skipped', 'skipped',
                    'blocked by required validation',
                ),
                ('success', 'failure', 'skipped', 'failed'),
                ('success', 'success', 'failure', 'failed'),
                ('success', 'success', 'cancelled', 'cancelled'),
                ('success', 'success', 'skipped', 'incomplete'),
                ('success', 'success', None, 'incomplete'),
                ('success', 'success', 'success', 'workflow steps completed'),
            ):
                with self.subTest(target=target, gate=gate, fn=fn, web=web):
                    needs = {
                        'build-clock': {'result': gate},
                        functions: {'result': fn},
                        'verify-published-frontend': {'result': 'success'},
                    }
                    if web is not None:
                        needs[frontend] = {'result': web}
                    ok, message = summarize(target, needs)
                    self.assertTrue(
                        message.startswith(f'{target} release: {expected}.')
                    )
                    self.assertEqual(ok, expected == 'workflow steps completed')
                    if ok:
                        self.assertIn('Published frontend check: success', message)

    def test_publish_check_is_required_for_a_successful_release(self):
        needs = {job: {'result': 'success'} for job in (
            'build-clock', 'deploy-functions', 'deploy-prod'
        )}
        for status in (None, 'failure', 'cancelled', 'skipped'):
            if status is not None:
                needs['verify-published-frontend'] = {'result': status}
            ok, message = summarize('Production', needs)
            self.assertFalse(ok)
            self.assertIn(f'Published frontend check: {status or "missing"}', message)
