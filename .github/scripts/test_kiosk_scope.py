import unittest
from dataclasses import replace

from kiosk_scope import VerifiedPullRequestDiff, classify_kiosk_pr

# Local PR #225 merge 62cc596d, base 022c3044, head eabe4b2d.
PR225 = VerifiedPullRequestDiff(
    revision="62cc596d756dd72f8d1b32671b52d5854bee8035",
    base="022c30442582b593c04868b65fded1fcf990b2e2",
    head="eabe4b2db6730929c1e6f56929bc573ee0a3bf4f",
    paths=(
        b".github/workflows/release.yml\0"
        b"kiosk/.gitignore\0"
        b"kiosk/README.md\0"
        b"kiosk/scripts/probe.test.cjs\0"
        b"kiosk/src-tauri/src/connectivity.rs\0"
        b"kiosk/src-tauri/src/lib.rs\0"
        b"kiosk/ui/index.html\0"
        b"kiosk/ui/probe.js\0"
    ),
)


def pr_event(action="synchronize", **overrides):
    return {
        "action": action,
        "pull_request": {
            "base": {"sha": PR225.base},
            "head": {"sha": PR225.head},
            "labels": [],
            **overrides,
        },
    }


class KioskScopeTests(unittest.TestCase):
    def assert_diff(self, diff, expected):
        evidence = replace(PR225, paths=diff)
        self.assertEqual(
            classify_kiosk_pr(
                "pull_request", pr_event(), PR225.revision, evidence
            ),
            expected,
        )

    def test_pr225_path_set_on_ordinary_pr_actions(self):
        for action in ("opened", "synchronize", "reopened"):
            with self.subTest(action=action):
                self.assertEqual(
                    classify_kiosk_pr(
                        "pull_request", pr_event(action), PR225.revision, PR225
                    ),
                    "kiosk-only",
                )

    def test_mixed_paths_and_shared_inputs(self):
        for path in (
            b"clock/src/lib/autoBrightness.ts",
            b"clock-api/v3/openapi.json",
            b"clock-api/v3/app/main.py",
            b"functions/src/index.ts",
            b"perimeter-control/weather.js",
            b"infra/modules/web/api.tf",
            b"docs/fixtures/auto-brightness-contract.json",
            b"docs/README.md",
            b"firebase-rules.json",
            b"Makefile",
            b".npmrc",
            b".github/workflows/build.yml",
            b".github/workflows/release.yml.bak",
            b".github/actions/prepare-clock/action.yml",
            b".github/scripts/gateway_scope.py",
            b".github/scripts/kiosk_scope.py",
            b".github/scripts/test_kiosk_scope.py",
            b"kiosk-old/ui/probe.js",
            b"Kiosk/ui/probe.js",
            b"kiosk/fixture/pnpm-lock.yaml",
            b"kiosk/PNPM-LOCK.YAML",
        ):
            with self.subTest(path=path):
                self.assert_diff(PR225.paths + path + b"\0", "full")

    def test_rename_and_deletion_paths(self):
        # With --no-renames, a move contributes its old and new paths.
        kiosk = b"kiosk/ui/probe.js\0"
        clock = b"clock/src/probe.js\0"
        self.assert_diff(kiosk + b"kiosk/ui/retry.js\0", "kiosk-only")
        self.assert_diff(kiosk + clock, "full")
        self.assert_diff(clock + kiosk, "full")
        self.assert_diff(kiosk, "kiosk-only")  # Deletion inside kiosk.
        self.assert_diff(clock, "full")  # Deletion of a web input.

    def test_binary_path_framing(self):
        self.assert_diff(b"kiosk/ui/a\nb-\xff.js\0", "kiosk-only")
        self.assert_diff(b"unknown\nkiosk/ui/probe.js\0", "full")

    def test_incomplete_evidence_uses_full_validation(self):
        self.assertEqual(
            classify_kiosk_pr(
                "pull_request", pr_event(), PR225.revision, None
            ),
            "full",
        )
        for diff in (
            b"",
            b"\0",
            PR225.paths[:-1],
            PR225.paths + b"clock/truncated",
            PR225.paths + b"\0",
            b"/kiosk/ui/probe.js\0",
            b"kiosk/../clock/example.js\0",
            b"kiosk/./ui/probe.js\0",
            b"kiosk//ui/probe.js\0",
            b"kiosk/\0",
        ):
            with self.subTest(diff=diff):
                self.assert_diff(diff, "full")

    def test_stale_or_incorrect_merge_provenance(self):
        cases = (
            (pr_event(), PR225.head),  # The tested merge is required.
            (pr_event(base={"sha": "b" * 40}), PR225.revision),  # Same head.
            (pr_event(head={"sha": "c" * 40}), PR225.revision),
            (
                pr_event(base={"sha": PR225.head}, head={"sha": PR225.base}),
                PR225.revision,
            ),
            (pr_event(base={}), PR225.revision),
        )
        for event, tested in cases:
            with self.subTest(event=event, tested=tested):
                self.assertEqual(
                    classify_kiosk_pr("pull_request", event, tested, PR225),
                    "full",
                )

    def test_event_and_staging_exclusions(self):
        missing_labels = pr_event()
        del missing_labels["pull_request"]["labels"]
        cases = (
            ("push", pr_event()),
            ("pull_request_target", pr_event()),
            ("workflow_dispatch", pr_event()),
            ("pull_request", pr_event("labeled", labels=[{"name": "review"}])),
            ("pull_request", pr_event("unlabeled")),
            ("pull_request", pr_event("edited")),
            ("pull_request", pr_event(labels=[{"name": "sandbox-deploy"}])),
            ("pull_request", pr_event(labels=[{"name": "Sandbox-Deploy"}])),
            ("pull_request", pr_event(labels=[{}])),
            ("pull_request", pr_event(labels=[{"name": None}])),
            ("pull_request", pr_event(labels=None)),
            ("pull_request", missing_labels),
        )
        for event_name, event in cases:
            with self.subTest(event_name=event_name, event=event):
                self.assertEqual(
                    classify_kiosk_pr(
                        event_name, event, PR225.revision, PR225
                    ),
                    "full",
                )

    def test_ordinary_pr_can_have_an_unrelated_label(self):
        self.assertEqual(
            classify_kiosk_pr(
                "pull_request",
                pr_event(labels=[{"name": "review"}]),
                PR225.revision,
                PR225,
            ),
            "kiosk-only",
        )
