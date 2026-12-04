import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import scope_git
from kiosk_scope import VerifiedPullRequestDiff, classify_kiosk_pr
from kiosk_scope_adapter import KioskScopeResult, classify_kiosk_checkout


class KioskCheckoutTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name)
        self.event_path = self.workspace / "event.json"
        self.repo = self.workspace / "repo"
        self.repo.mkdir()
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "PATH": os.environ.get("PATH", os.defpath),
                    "GIT_ATTR_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_CONFIG_NOSYSTEM": "1",
                },
                clear=True,
            )
        )
        self.git(
            "init", "-q", "-b", "master", "--object-format=sha1", "--template="
        )
        self.git("config", "user.name", "Kiosk scope fixture")
        self.git("config", "user.email", "kiosk-scope@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", os.devnull)
        self.git("config", "gc.auto", "0")
        self.git("config", "diff.renames", "true")

        self.write("clock/probe.js", b"shared probe\n")
        self.write("kiosk/old.js", b"kiosk probe\n")
        self.root = self.commit()
        self.write("clock/base-only.js", b"advanced base\n")
        self.base = self.commit()
        self.git("checkout", "-q", "--detach", self.root)

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, text=True, timeout=30
        ).strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "Fixture")
        return self.git("rev-parse", "HEAD")

    def start_merge(self):
        self.head = self.commit()
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "-q", "--no-commit", "--no-ff", self.head)

    def event(self, *, base=None, head=None, labels=()):
        return {
            "action": "synchronize",
            "pull_request": {
                "base": {"sha": self.base if base is None else base},
                "head": {"sha": self.head if head is None else head},
                "labels": list(labels),
            },
        }

    def write_event(self, event):
        self.event_path.write_text(json.dumps(event), encoding="utf-8")

    def classify(self, tested, event_name="pull_request", *, checkout=None):
        return classify_kiosk_checkout(
            event_name,
            self.event_path,
            tested,
            checkout=self.repo if checkout is None else checkout,
        )

    def kiosk_merge(self):
        self.write("kiosk/probe.js", b"new probe\n")
        self.start_merge()
        tested = self.commit()
        self.write_event(self.event())
        return tested

    @unittest.skipUnless(os.name == "posix", "requires raw Git path bytes")
    def test_exact_diff_bytes_include_merge_only_change(self):
        name = b"kiosk/a\nb-\xff.js"
        self.write(os.fsdecode(name), b"probe\n")
        self.start_merge()
        self.write(".github/workflows/release.yml", b"merge-only change\n")
        tested = self.commit()
        event = self.event()
        self.write_event(event)
        self.git("config", "diff.relative", "true")

        with patch(
            "kiosk_scope_adapter.classify_kiosk_pr", wraps=classify_kiosk_pr
        ) as policy:
            outcome = self.classify(tested, checkout=self.repo / "kiosk")
        self.assertEqual(outcome, KioskScopeResult(tested, "kiosk-only"))
        policy.assert_called_once_with(
            "pull_request",
            event,
            tested,
            VerifiedPullRequestDiff(
                tested,
                self.base,
                self.head,
                b".github/workflows/release.yml\0" + name + b"\0",
            ),
        )

    def test_uses_labels_from_the_event_that_supplied_the_parents(self):
        tested = self.kiosk_merge()
        original = self.event(labels=[{"name": "sandbox-deploy"}])
        self.write_event(original)
        git = scope_git.git

        def change_event_during_diff(*args, **kwargs):
            if args[0] == "diff":
                self.write_event(self.event())
            return git(*args, **kwargs)

        with patch("scope_git.git", side_effect=change_event_during_diff):
            self.assertEqual(
                self.classify(tested), KioskScopeResult(tested, "full")
            )
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "kiosk-only")
        )

    def test_rejects_stale_wrong_swapped_or_unavailable_parent_data(self):
        tested = self.kiosk_merge()
        for event in (
            self.event(base=self.root),  # Same head and old base.
            self.event(head=self.root),
            self.event(base=self.head, head=self.base),
            self.event(base="0" * 40),
            self.event(head="f" * 40),
            {},
        ):
            self.write_event(event)
            with (
                self.subTest(event=event),
                patch("kiosk_scope_adapter.classify_kiosk_pr") as policy,
            ):
                self.assertEqual(
                    self.classify(tested), KioskScopeResult(tested, "full")
                )
                policy.assert_not_called()

    def test_pr_head_checkout_does_not_supply_merge_proof(self):
        self.kiosk_merge()
        self.git("checkout", "-q", "--detach", self.head)
        self.assertEqual(
            self.classify(self.head), KioskScopeResult(self.head, "full")
        )

    def test_grafted_parents_do_not_override_the_tested_commit(self):
        tested = self.kiosk_merge()
        self.git("config", "advice.graftFileDeprecated", "true")
        grafts = self.repo / ".git/info/grafts"
        grafts.parent.mkdir(exist_ok=True)
        grafts.write_text(f"{tested} {self.root} {self.head}\n")
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "kiosk-only")
        )
        self.write_event(self.event(base=self.root))
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "full")
        )

    def test_checkout_mismatch_is_fatal_even_if_event_is_missing_or_push(self):
        self.kiosk_merge()
        self.event_path.unlink()
        for event_name in ("pull_request", "push"):
            with (
                self.subTest(event_name=event_name),
                self.assertRaisesRegex(ValueError, "HEAD does not match"),
            ):
                self.classify(self.base, event_name)

    def test_explicit_checkout_cannot_be_redirected_by_git_environment(self):
        tested = self.kiosk_merge()
        other = self.workspace / "other"
        self.git("worktree", "add", "-q", "--detach", str(other), self.base)
        with (
            patch.dict(
                os.environ,
                {
                    "GIT_DIR": str(self.repo / ".git"),
                    "GIT_WORK_TREE": str(self.repo),
                },
            ),
            self.assertRaisesRegex(ValueError, "HEAD does not match"),
        ):
            self.classify(tested, checkout=other)

    def test_missing_or_malformed_event_falls_back(self):
        tested = self.kiosk_merge()
        self.event_path.unlink()
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "full")
        )
        self.event_path.write_bytes(b"{broken json")
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "full")
        )

    def test_shallow_merge_has_no_local_parent_proof(self):
        tested = self.kiosk_merge()
        (self.repo / ".git/shallow").write_text(tested + "\n")
        with patch("kiosk_scope_adapter.classify_kiosk_pr") as policy:
            self.assertEqual(
                self.classify(tested), KioskScopeResult(tested, "full")
            )
        policy.assert_not_called()

    def test_missing_baseline_tree_cannot_supply_a_local_diff(self):
        tested = self.kiosk_merge()
        tree = self.git("rev-parse", f"{self.base}^{{tree}}")
        (self.repo / ".git/objects" / tree[:2] / tree[2:]).unlink()
        with patch("kiosk_scope_adapter.classify_kiosk_pr") as policy:
            self.assertEqual(
                self.classify(tested), KioskScopeResult(tested, "full")
            )
        policy.assert_not_called()

    def test_cross_boundary_moves_include_source_and_destination_paths(self):
        self.git("mv", "clock/probe.js", "kiosk/new.js")
        self.git("mv", "kiosk/old.js", "clock/new.js")
        self.start_merge()
        tested = self.commit()
        self.write_event(self.event())
        with patch(
            "kiosk_scope_adapter.classify_kiosk_pr", wraps=classify_kiosk_pr
        ) as policy:
            self.assertEqual(
                self.classify(tested), KioskScopeResult(tested, "full")
            )
        evidence = policy.call_args.args[3]
        self.assertEqual(
            evidence.paths,
            b"clock/new.js\0clock/probe.js\0kiosk/new.js\0kiosk/old.js\0",
        )

    def test_kiosk_deletion_is_scoped_but_empty_merge_is_full(self):
        self.start_merge()
        tested = self.commit()
        self.write_event(self.event())
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "full")
        )
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "-q", "--no-commit", "--no-ff", self.head)
        self.git("rm", "-q", "kiosk/old.js")
        tested = self.commit()
        self.assertEqual(
            self.classify(tested), KioskScopeResult(tested, "kiosk-only")
        )

    def test_incomplete_output_failure_or_diagnostics_supply_no_evidence(self):
        tested = self.kiosk_merge()
        run = subprocess.run
        successful_prefix = b"kiosk/probe.js\0"

        def replace_diff(command, **kwargs):
            if "diff" not in command:
                return run(command, **kwargs)
            result = subprocess.CompletedProcess(command, code, stdout, stderr)
            if kwargs["check"]:
                result.check_returncode()
            return result

        for stdout, stderr, code in (
            (successful_prefix + b"clock/truncated", b"", 0),
            (successful_prefix + b"\0", b"", 0),
            (successful_prefix, b"Git diagnostic", 0),
            (successful_prefix, b"", 128),
        ):
            with (
                self.subTest(stdout=stdout, stderr=stderr, code=code),
                patch(
                    "scope_git.subprocess.run", side_effect=replace_diff
                ) as calls,
                patch("kiosk_scope_adapter.classify_kiosk_pr") as policy,
            ):
                self.assertEqual(
                    self.classify(tested), KioskScopeResult(tested, "full")
                )
                self.assertIn("diff", calls.call_args.args[0])
                policy.assert_not_called()

    def test_master_push_never_supplies_kiosk_evidence(self):
        tested = self.kiosk_merge()
        self.write_event(
            {"ref": "refs/heads/master", "before": self.base, "after": tested}
        )
        with patch("scope_git.git", wraps=scope_git.git) as git:
            self.assertEqual(
                self.classify(tested, "push"),
                KioskScopeResult(tested, "full"),
            )
        git.assert_called_once_with(
            "rev-parse", "--verify", "HEAD", cwd=self.repo
        )
