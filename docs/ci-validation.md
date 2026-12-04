# Reading the Clock CI result

`build-clock` is the required check. In the [workflow](../.github/workflows/build.yml),
API contract tests, unit coverage, browser and rules tests, and gateway validation
can start together. Once they pass, `static-build` checks lint and formatting,
builds the frontend, uploads it and verifies the downloaded files. `build-clock`
checks all five job results, the producer's revision and artifact ID, and the
presence of the ZIP and file-tree digests.

For `gateway-tests`, open **Record gateway outcome**. A change to a gateway
input selects the frozen gateway install and loopback-only test suite. A diff
with no affected input produces `skip / not-applicable` for the tested SHA:
the suite step is skipped, while the gateway job itself must succeed. If the
classifier cannot establish a complete diff it selects the tests. A mismatched
checkout fails validation. The [classifier](../.github/scripts/gateway_scope.py)
lists the inputs and the [gate](../.github/scripts/clock-validation-gate.mjs)
checks the receipt.

For PRs, **verify-clock-handoff** downloads the ZIP by its numeric artifact ID
on a fresh runner and compares its SHA-256 with the producer's output. Check
that job separately from `build-clock`. During a release, the Functions and
frontend jobs each verify the same run's artifact and file tree before their
deployment steps.

For browser failures, inspect `emulator-readiness/` and `full-e2e/` in the
Playwright report artifact for that attempt. For coverage discrepancies, open
`report-coverage`: it downloads the unit job's artifact by ID, checks the
individual hashes of `coverage-final.json` and `cobertura-coverage.xml`, and
submits both files. Check Codecov's project and patch results separately.
