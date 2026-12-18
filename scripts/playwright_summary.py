"""Summarize both Clock Playwright reports without copying test output."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

OUTCOMES = ('expected', 'flaky', 'unexpected', 'skipped')
STATUSES = ('passed', 'failed', 'timedOut', 'skipped', 'interrupted')
DETAIL_LIMIT = 25


def cases(suites):
    for suite in suites:
        for spec in suite['specs']:
            for test in spec['tests']:
                yield spec, test
        yield from cases(suite.get('suites', []))


def describe(spec, outcome, results):
    # Only allow simple source locations, never titles, errors or stdout.
    filename = spec['file']
    line = spec['line']
    if not re.fullmatch(r'[a-zA-Z0-9_./-]{1,160}', filename):
        filename = 'unknown'
    if type(line) is not int or not 0 < line < 10**7:
        raise ValueError('Invalid source line')
    # Parameterized cases can share a line. Match the ID in results.json.
    spec_id = spec.get('id', '')
    identity = (
        f' `{spec_id}`' if re.fullmatch(r'[0-9a-f-]{1,80}', spec_id) else ''
    )
    attempts = ', '.join(
        f"{r['status']} ({r['duration']} ms)" for r in results[:5]
    )
    if len(results) > 5:
        attempts += ', …'
    return f'- `{filename}:{line}`{identity} — {outcome}: {attempts}'


def summarize(report):
    counts = Counter()
    retries = first_ms = retry_ms = flagged = 0
    details = []
    for spec, test in cases(report['suites']):
        outcome = test['status']
        results = test['results']
        if outcome not in OUTCOMES or not isinstance(results, list):
            raise ValueError('Invalid test')
        if len(results) < {'skipped': 0, 'flaky': 2}.get(outcome, 1):
            raise ValueError('Missing attempt')
        counts[outcome] += 1
        for index, result in enumerate(results):
            duration = result['duration']
            if (
                result['status'] not in STATUSES
                or type(result['retry']) is not int
                or result['retry'] != index
                or type(duration) is not int
                or not 0 <= duration < 10**10
            ):
                raise ValueError('Invalid attempt')
            if index:
                retries += 1
                retry_ms += duration
            else:
                first_ms += duration
        if len(results) > 1 or outcome in ('flaky', 'unexpected'):
            flagged += 1
            if len(details) < DETAIL_LIMIT:
                details.append(describe(spec, outcome, results))

    if not isinstance(report['errors'], list) or any(
        report['stats'][key] != counts[key] for key in OUTCOMES
    ):
        raise ValueError('Incomplete outcome counts')
    totals = ', '.join(f'{counts[key]} {key}' for key in OUTCOMES)
    if flagged > len(details):
        details.append(f'- {flagged - len(details)} more in results.json')
    return [
        f"{totals}, {len(report['errors'])} global errors, {retries} retries.",
        f'Test time: first attempts {first_ms} ms; retries {retry_ms} ms.',
        '',
        *details,
    ]


def main(root):
    print('## Playwright attempts')
    incomplete = False
    for phase in ('emulator-readiness', 'full-e2e'):
        print(f'\n### {phase}\n')
        try:
            data = (root / phase / 'results.json').read_bytes()
            print('\n'.join(summarize(json.loads(data))))
        except (OSError, KeyError, TypeError, ValueError, RecursionError):
            print('Report unavailable or invalid. Check the phase logs.')
            incomplete = True
    return int(incomplete)


if __name__ == '__main__':
    sys.exit(main(Path(sys.argv[1])))
