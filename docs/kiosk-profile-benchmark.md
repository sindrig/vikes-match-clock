# Comparing Windows kiosk test profiles

Run **Benchmark kiosk Rust test profiles** from the Actions tab on the revision
you want to measure. Same-repository pull requests that edit either benchmark
workflow also exercise the harness. Each run tests and packages one exact Git
revision on Windows: cold dev-profile tests, cold release-profile tests, then
the corresponding warm runs. Both profiles use release packaging.

The warm jobs restore their own profile's cold Cargo snapshot by run and
attempt. A missing snapshot or a mismatch in build inputs is an error, not a
cold fallback. These short-lived artifacts stay within the benchmark run:
a PR result does not populate the cache of a later release-tag workflow.

Compare elapsed job times including setup, snapshot transfers, tests and Tauri
packaging. Inspect `build-inputs.json`, `cache-status.txt`, the individual Rust
test outcomes, static-runtime check, and installer hashes in each evidence
artifact. Compare only complete runs with compatible runner images and build
inputs. Repeat at the same revision before choosing a release profile based on
timing. The benchmark records installer hashes; it does not publish a kiosk
release.
