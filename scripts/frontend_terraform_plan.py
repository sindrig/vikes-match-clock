"""Keep an unrelated log bucket encryption change out of frontend publication."""

import json
import sys
from copy import deepcopy


LOG_CONFIG = (
    'module.web.module.webpage.module.logs.module.aws_s3_bucket.'
    'aws_s3_bucket_server_side_encryption_configuration.default[0]'
)


def has_unknown(value):
    if isinstance(value, dict):
        return any(map(has_unknown, value.values()))
    if isinstance(value, list):
        return any(map(has_unknown, value))
    return value is not False and value is not None


def disposition(plan, target):
    if target not in ('staging', 'prod') or not plan['format_version'].startswith(
        '1.'
    ):
        raise ValueError('Unknown environment or plan format')
    if plan.get('errored') or plan.get('complete') is False or plan.get('deferred_changes'):
        raise ValueError('Incomplete Terraform plan')
    resources = plan['resource_changes']
    changes = [r for r in resources if r['change']['actions'] != ['no-op']]
    log_changes = [r for r in changes if r['address'] == LOG_CONFIG]
    if not log_changes:
        return 'apply'

    # Permit publication without applying this one known, unrelated delta.
    # Never discard a mixed plan, an output update, or an unknown new value.
    if (
        len(changes) != 1
        or any('previous_address' in r or r['change'].get('importing') for r in resources)
        or any(c['actions'] != ['no-op'] for c in plan['output_changes'].values())
    ):
        raise ValueError('Log encryption change is part of a larger plan')
    change = log_changes[0]['change']
    if change['actions'] != ['update'] or has_unknown(change['after_unknown']):
        raise ValueError('Log encryption change is not a known in-place update')
    before = deepcopy(change['before'])
    after = change['after']
    bucket = f'vikes-{target}-match-clock-logs'
    if before['bucket'] != bucket or before['id'] != bucket:
        raise ValueError('Unexpected log bucket identity')
    [rule] = before['rule']
    [default] = rule['apply_server_side_encryption_by_default']
    if (
        rule['blocked_encryption_types'] != ['SSE-C']
        or default['sse_algorithm'] != 'AES256'
    ):
        raise ValueError('Unexpected log bucket encryption settings')
    rule['blocked_encryption_types'] = []
    if before != after:
        raise ValueError('Additional log encryption properties would change')
    return 'preserve-live-log-policy'


if __name__ == '__main__':
    try:
        print(disposition(json.load(sys.stdin), sys.argv[1]))
    except (KeyError, TypeError, IndexError, ValueError):
        sys.exit('Unexpected Terraform plan or log encryption change; review required')
