"""Summarize GitHub job conclusions for the selected release target."""

import json
import os


def summarize(target, needs):
    def result(job):
        return needs.get(job, {}).get('result', 'missing')

    validation = result('build-clock')
    if target == 'validation-only':
        return validation == 'success', f'Validation only: {validation}.'

    jobs = {
        'Production': ('deploy-functions', 'deploy-prod'),
        'Staging': ('deploy-functions-staging', 'deploy-staging'),
    }
    functions, frontend = (result(job) for job in jobs[target])
    published = result('verify-published-frontend')
    phases = (functions, frontend, published)
    if validation != 'success':
        outcome = 'blocked by required validation'
    elif 'failure' in phases:
        outcome = 'failed'
    elif 'cancelled' in phases:
        outcome = 'cancelled'
    elif all(phase == 'success' for phase in phases):
        outcome = 'workflow steps completed'
    else:
        outcome = 'incomplete'
    message = (
        f'{target} release: {outcome}. Required validation: {validation}. '
        f'Functions: {functions}. Frontend: {frontend}. '
        f'Published frontend check: {published}.'
    )
    success = outcome == 'workflow steps completed'
    if success and target == 'Production':
        message += ' Client refresh is unverified.'
    return success, message


if __name__ == '__main__':
    ok, text = summarize(
        os.environ['RELEASE_TARGET'], json.loads(os.environ['RELEASE_RESULTS'])
    )
    print(text)
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        print(f"color={'#36A64F' if ok else '#FF0000'}", file=output)
        print(f'message={text}', file=output)
