import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from playwright_summary import main, summarize


def case(outcome, *statuses):
    return {
        'status': outcome,
        'results': [
            {'retry': i, 'status': status, 'duration': 10 + i}
            for i, status in enumerate(statuses)
        ],
    }


def report(*tests):
    stats = dict(expected=0, skipped=0, unexpected=0, flaky=0)
    for test in tests:
        stats[test['status']] += 1
    spec = dict(file='queue.spec.ts', line=12, tests=tests, id='abc-123')
    nested = {'specs': [spec]}
    suites = [dict(specs=[], suites=[nested])]
    return dict(suites=suites, errors=[], stats=stats)


class PlaywrightSummaryTest(unittest.TestCase):
    def test_recovered_case_stays_visible_on_green_run(self):
        data = report(
            case('expected', 'passed'),
            case('flaky', 'timedOut', 'failed', 'passed'),
            case('skipped'),
        )
        text = '\n'.join(summarize(data))
        self.assertIn('1 expected, 1 flaky, 0 unexpected, 1 skipped', text)
        self.assertIn('2 retries', text)
        self.assertIn('first attempts 20 ms; retries 23 ms', text)
        self.assertIn('`queue.spec.ts:12` `abc-123`', text)
        self.assertIn('timedOut (10 ms), failed (11 ms), passed (12 ms)', text)

    def test_exhausted_retries_and_global_errors_are_not_flakes(self):
        data = report(case('unexpected', 'failed', 'failed', 'failed'))
        data['errors'].append({'message': 'sensitive'})
        text = '\n'.join(summarize(data))
        self.assertIn('0 flaky, 1 unexpected', text)
        self.assertIn('1 global errors, 2 retries', text)
        self.assertNotIn('sensitive', text)

    def test_bounded_output_without_test_payloads(self):
        data = report(*[case('unexpected', 'failed') for _ in range(30)])
        spec = data['suites'][0]['suites'][0]['specs'][0]
        spec.update(file='`\n::error::oops', title='sensitive', id='<tag>')
        text = '\n'.join(summarize(data))
        self.assertNotRegex(text, r'::error|sensitive|<tag>')
        self.assertIn('30 unexpected', text)
        self.assertIn('5 more in results.json', text)

    def test_incomplete_attempts_or_totals_are_not_clean_passes(self):
        retry = case('flaky', 'failed', 'passed')
        retry['results'][1]['retry'] = 2
        inconsistent = report(case('expected', 'passed'))
        inconsistent['stats']['flaky'] = 1
        for data in (report(retry), report(case('expected')), inconsistent):
            with self.assertRaises(ValueError):
                summarize(data)

    def test_partial_run_preserves_available_phase(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ready = root / 'emulator-readiness'
            ready.mkdir()
            data = report(case('unexpected', 'interrupted'))
            (ready / 'results.json').write_text(json.dumps(data))
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(root), 1)
            self.assertIn('interrupted (10 ms)', output.getvalue())
            self.assertIn('full-e2e\n\nReport unavailable', output.getvalue())
