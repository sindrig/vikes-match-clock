import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gateway_scope import classify, touches_gateway

SCRIPT = Path(__file__).with_name("gateway_scope.py").resolve()


class GatewayScopeTests(unittest.TestCase):
    def test_paths(self):
        affected = [
            b"perimeter-control/weather.js",
            b"perimeter-control/pnpm-lock.yaml",
            b"perimeter-control/.npmrc",
            b"perimeter-control/BRIGHTNESS_SMOKE_TEST.md",
            b"perimeter-control/tests/fixtures/a\nb-\xff.txt",
            b"firebase-rules.json",
            b"docs/fixtures/auto-brightness-contract.json",
            b"clock/src/lib/autoBrightness.ts",
            b"clock/src/lib/autoBrightness.spec.ts",
            b".npmrc",
            b".github/workflows/build.yml",
            b".github/scripts/clock-validation-gate.mjs",
            b".github/scripts/clock-validation-gate.test.mjs",
            b".github/scripts/gateway_scope.py",
            b".github/scripts/scope_git.py",
            b".github/scripts/test_gateway_scope.py",
            b".github/scripts/test_workflow.py",
        ]
        unrelated = [
            b"perimeter-control-old/README.md",
            b"Perimeter-control/weather.js",
            b"docs/fixtures/other.json",
            b"docs/auto-brightness-design.md",
            b"clock/src/lib/autoBrightness.ts.bak",
            b"clock/src/types.ts",
            b"clock/pnpm-lock.yaml",
            b"functions/src/index.ts",
            b"storage.rules",
            b".github/workflows/release.yml",
            b"docs/path\nperimeter-control/weather.js",
        ]
        for path in affected:
            with self.subTest(path=path):
                self.assertTrue(touches_gateway(b"README.md\0" + path + b"\0"))
        self.assertFalse(touches_gateway(b"\0".join(unrelated) + b"\0"))
        self.assertFalse(touches_gateway(b""))

    def test_malformed_or_incomplete_diff_runs(self):
        tested, before = "a" * 40, "b" * 40
        event = {
            "ref": "refs/heads/master",
            "before": before,
            "after": tested,
        }
        with tempfile.TemporaryDirectory() as temp:
            event_path = Path(temp) / "event.json"
            event_path.write_text(json.dumps(event), encoding="utf-8")
            for diff in (
                b"README.md",
                b"README.md\0docs/truncated",
                b"perimeter-control/weather.js\0docs/truncated",
                b"README.md\0\0",
                b"/absolute/path\0",
                b"docs/../foo\0",
                subprocess.CalledProcessError(128, "git diff"),
            ):
                with (
                    self.subTest(diff=diff),
                    patch(
                        "scope_git.git",
                        side_effect=[
                            tested.encode() + b"\n",
                            before.encode() + b"\n",
                            diff,
                        ],
                    ),
                ):
                    self.assertEqual(
                        classify("push", event_path, tested),
                        (
                            "run",
                            "Event revisions or a complete local Git diff "
                            "are unavailable",
                        ),
                    )


class GatewayEventTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name)
        self.repo = self.workspace / "repo"
        self.repo.mkdir()
        self.git_env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "GIT_ATTR_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git(
            "init", "-q", "-b", "master", "--object-format=sha1", "--template="
        )
        self.git("config", "user.name", "Gateway scope fixture")
        self.git("config", "user.email", "gateway-scope@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", os.devnull)
        self.git("config", "advice.graftFileDeprecated", "true")
        self.git("config", "diff.renames", "true")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args],
            cwd=self.repo,
            env=self.git_env,
            text=True,
            timeout=30,
        ).strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "Fixture")
        return self.git("rev-parse", "HEAD")

    def run_scope(self, event_name, payload, tested):
        event = self.workspace / "event.json"
        event.write_text(json.dumps(payload), encoding="utf-8")
        outputs = self.workspace / "outputs"
        outputs.write_text("", encoding="utf-8")
        env = {
            **self.git_env,
            "GITHUB_SHA": tested,
            "GITHUB_EVENT_NAME": event_name,
            "GITHUB_EVENT_PATH": str(event),
            "GITHUB_OUTPUT": str(outputs),
        }
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=self.repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        data = dict(
            line.split("=", 1) for line in outputs.read_text().splitlines()
        )
        return result.returncode, data

    def assert_scope(self, event_name, payload, tested, decision, reason):
        status, outputs = self.run_scope(event_name, payload, tested)
        self.assertEqual(status, 0)
        self.assertEqual(outputs["revision"], tested)
        self.assertEqual(outputs["decision"], decision)
        self.assertIn(reason, outputs["reason"])

    def assert_push(self, before, after, decision, reason, **overrides):
        payload = {
            "ref": "refs/heads/master",
            "before": before,
            "after": after,
        }
        self.assert_scope(
            "push", {**payload, **overrides}, after, decision, reason
        )

    def test_push_renames_deletion_and_empty_diff(self):
        self.write("perimeter-control/device.js", "something portable\n")
        fixture = "docs/fixtures/auto-brightness-contract.json"
        self.write(fixture, "{}\n")
        first = self.commit()
        self.git("mv", "perimeter-control/device.js", "elsewhere.js")
        moved_out = self.commit()
        self.assert_push(first, moved_out, "run", "changed path")

        (self.repo / "perimeter-control").mkdir(exist_ok=True)
        self.git("mv", "elsewhere.js", "perimeter-control/device.js")
        moved_in = self.commit()
        self.assert_push(moved_out, moved_in, "run", "changed path")

        self.git("rm", "-q", fixture)
        deleted = self.commit()
        self.assert_push(moved_in, deleted, "run", "changed path")

        empty = self.commit()
        self.assert_push(deleted, empty, "skip", "complete local Git diff")

    def test_force_push_uses_before_and_after(self):
        root = self.commit()
        self.write("perimeter-control/weather.js", "old\n")
        before = self.commit()
        self.git("checkout", "-q", "--detach", root)
        self.write("README.md", "unrelated\n")
        self.commit()
        after = self.commit()
        self.assert_push(before, after, "run", "changed path")
        self.assert_push("0" * 40, after, "run", "unavailable")
        self.assert_push("f" * 40, after, "run", "unavailable")
        self.assert_push(
            before, after, "run", "unavailable", ref="refs/heads/topic"
        )
        self.assert_scope(
            "push",
            {"ref": "refs/heads/master", "before": root, "after": before},
            after,
            "run",
            "unavailable",
        )
        status, outputs = self.run_scope("push", {"before": before}, before)
        self.assertNotEqual(status, 0)
        self.assertEqual(outputs, {})

    def test_fork_pull_request_diffs_the_tested_merge_result(self):
        root = self.commit()
        self.write("docs/base-only.md", "base\n")
        base = self.commit()
        self.git("checkout", "-q", "--detach", root)
        self.write("docs/head-only.md", "head\n")
        head = self.commit()
        self.git("checkout", "-q", "--detach", base)
        self.git("merge", "-q", "--no-commit", "--no-ff", head)
        self.write("perimeter-control/merge-only.js", "merge result\n")
        tested = self.commit()
        event = {
            "action": "labeled",
            "pull_request": {
                "base": {"sha": base, "repo": {"fork": False}},
                "head": {"sha": head, "repo": {"fork": True}},
            },
        }
        self.assert_scope("pull_request", event, tested, "run", "changed path")
        event["pull_request"]["base"]["sha"] = root
        self.assert_scope("pull_request", event, tested, "run", "unavailable")
        event["pull_request"]["base"]["sha"] = base
        event["pull_request"]["head"]["sha"] = root
        self.assert_scope("pull_request", event, tested, "run", "unavailable")

        event["pull_request"]["head"]["sha"] = head
        self.git("reset", "-q", "--hard", base)
        self.git("merge", "-q", "--no-edit", "--no-ff", head)
        unaffected = self.git("rev-parse", "HEAD")
        self.assert_scope(
            "pull_request",
            event,
            unaffected,
            "skip",
            "complete local Git diff",
        )
