# Reading the Clock CI result

`build-clock` is the required check. In the [workflow](../.github/workflows/build.yml),
API contract tests, unit coverage, browser and rules tests, and gateway validation
can start together. Once they pass, `static-build` lints, formats, builds and
uploads the Clock artifact. The `build-clock` job checks all five job results and
the producer's artifact ID and revision.

For `gateway-tests`, open **Record gateway outcome**. A change to a gateway
input selects the frozen gateway install and loopback-only test suite. A diff
with no affected input produces `skip / not-applicable` for the tested SHA:
the suite step is skipped, while the gateway job itself must succeed. If the
classifier cannot establish a complete diff it selects the tests. A mismatched
checkout fails validation. The [classifier](../.github/scripts/gateway_scope.py)
lists the inputs and the [gate](../.github/scripts/clock-validation-gate.mjs)
checks the receipt.

For PRs, **verify-clock-handoff** downloads the ZIP by its numeric artifact ID
on a fresh runner and compares its SHA-256 with the producer's output. For
browser failures, inspect the readiness and full E2E directories in the
Playwright report artifact for that run attempt. Coverage reporting receives
its own XML artifact from the unit job.
