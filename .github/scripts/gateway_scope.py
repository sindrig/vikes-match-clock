"""Classify the gateway suite against the revisions of this workflow event."""

import os
from pathlib import Path

from scope_git import read_local_diff, split_diff_paths

EXACT_PATHS = {
    b".github/scripts/clock-validation-gate.mjs",
    b".github/scripts/clock-validation-gate.test.mjs",
    b".github/scripts/gateway_scope.py",
    b".github/scripts/scope_git.py",
    b".github/scripts/test_gateway_scope.py",
    b".github/scripts/test_workflow.py",
    b".github/workflows/build.yml",
    b".npmrc",
    b"clock/src/lib/autoBrightness.spec.ts",
    b"clock/src/lib/autoBrightness.ts",
    b"docs/fixtures/auto-brightness-contract.json",
    b"firebase-rules.json",
}


def touches_gateway(diff):
    return any(
        path.startswith(b"perimeter-control/") or path in EXACT_PATHS
        for path in split_diff_paths(diff)
    )


def classify(event_name, event_path, tested):
    evidence = read_local_diff(event_name, event_path, tested, allow_push=True)
    if evidence is None:
        return (
            "run",
            "Event revisions or a complete local Git diff are unavailable",
        )
    if touches_gateway(evidence.paths):
        return "run", "A changed path affects gateway validation"
    return "skip", "The complete local Git diff has no gateway inputs"


def main():
    revision = os.environ["GITHUB_SHA"]
    decision, reason = classify(
        os.environ["GITHUB_EVENT_NAME"],
        Path(os.environ["GITHUB_EVENT_PATH"]),
        revision,
    )
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as outputs:
        outputs.write(
            f"decision={decision}\nrevision={revision}\nreason={reason}\n"
        )


if __name__ == "__main__":
    main()
