"""Exercise manual root deployments with local command stubs."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ENTRY_ASSET = "assets/app-Ab12_cdE.js"
FONT = "assets/fonts/Þór letur.woff2"
BUCKET = "fixture-frontend"
DISTRIBUTION = "FIXTURE-DISTRIBUTION"
STAGING_BUCKET = "fixture-staging"
STAGING_DISTRIBUTION = "FIXTURE-STAGING-DISTRIBUTION"
TOKEN = "00000000-0000-4000-8000-000000000238"
VENUES = (
    "vikinni",
    "vikuti",
    "safamyriuti",
    "hasteinsvollur",
    "kopavogsvollur",
    "krvollur",
    "meistaravellir",
)

STUB = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
call = [tool, *args]
root = Path(__file__).resolve().parents[1]
if tool == "timeout" and args[:2] == ["--signal=KILL", "90s"]:
    assert "DEPLOY_TOKEN" not in os.environ
    os.execvp(args[2], args[2:])
if tool == "curl":
    assert "DEPLOY_TOKEN" not in os.environ
    origin = "https://klukka.irdn.is"
    assert args[-1].startswith(origin + "/")
    path = args[-1][len(origin):]
    with (root / "calls.jsonl").open("a") as journal:
        print(json.dumps([tool, path]), file=journal)
    case = (root / "response").read_text()
    filename = "index.html" if path == "/" else path[1:]
    body = (root / "fixture repo/clock/build" / filename).read_bytes()
    mime = "text/javascript" if path.endswith(".js") else "text/html"
    if case == path:
        body = b"x" * len(body)
    if case == "mime":
        mime = "text/html"
    headers = f"HTTP/1.1 200 OK\\r\\nContent-Type: {mime}\\r\\n\\r\\n"
    sys.stdout.buffer.write(headers.encode() + body)
    sys.exit(28 if case == "timeout" else 0)

with open(os.environ["DEPLOY_CALLS"], "a", encoding="utf-8") as journal:
    print(json.dumps(call), file=journal)

if call == json.loads(os.environ["DEPLOY_FAIL_CALL"]):
    sys.exit(42)

if tool == "git" and args[2:] == ["rev-parse", "--abbrev-ref", "HEAD"]:
    print(os.environ["DEPLOY_BRANCH"])
elif tool == "git" and args[2:] == ["rev-parse", "--verify", "HEAD"]:
    print("a" * 40)
elif tool == "terraform" and args[:2] == ["output", "-raw"]:
    outputs = {
        "frontend_bucket": os.environ["DEPLOY_BUCKET"],
        "cloudfront_distribution_id": os.environ["DEPLOY_DISTRIBUTION"],
    }
    print(outputs[args[2]])
elif tool == "aws":
    if args[:2] == ["s3", "cp"]:
        sys.stdin.read()
        if not Path(args[2]).is_file():
            sys.exit(44)
    elif args[:2] == ["cloudfront", "create-invalidation"]:
        print("FIXTURE-INVALIDATION")
    elif args[:2] == ["cloudfront", "wait"]:
        if (root / "response").read_text() == "mutate":
            entry = root / "fixture repo/clock/build/index.html"
            entry.write_bytes(entry.read_bytes() + b" ")
    else:
        sys.exit(43)
elif tool == "timeout":
    os.execvp(args[2], args[2:])
elif tool == "uuidgen":
    print(os.environ["DEPLOY_TOKEN"])
"""


class ManualRootDeployTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.repo = root / "fixture repo"
        (self.repo / "infra/prod").mkdir(parents=True)
        scripts = self.repo / "scripts"
        scripts.mkdir()
        for name in (
            "deploy-prod.sh",
            "deploy-staging-root.sh",
            "frontend-root-publication.sh",
            "inventory_frontend_release.py",
            "verify_frontend_release.py",
        ):
            shutil.copyfile(SCRIPTS / name, scripts / name)

        self.build = self.repo / "clock/build"
        (self.build / FONT).parent.mkdir(parents=True)
        entry = f'<script type="module" src="/{ENTRY_ASSET}"></script>'
        (self.build / "index.html").write_text(entry, encoding="utf-8")
        (self.build / ENTRY_ASSET).write_bytes(b"export default 1;")
        (self.build / FONT).write_bytes(b"fixture font")
        (self.build / "favicon.ico").write_bytes(b"fixture icon")

        self.bin = root / "bin"
        self.bin.mkdir()
        stub = self.bin / "command-stub"
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o700)
        for name in (
            "aws",
            "curl",
            "firebase",
            "git",
            "pnpm",
            "terraform",
            "timeout",
            "uuidgen",
        ):
            (self.bin / name).symlink_to(stub.name)
        for name in ("bash", "dirname", "env"):
            (self.bin / name).symlink_to(shutil.which(name))
        (self.bin / "python3").symlink_to(sys.executable)
        self.home = root / "home"
        self.home.mkdir()
        self.journal = root / "calls.jsonl"

    def run_deploy(
        self,
        *args,
        script="deploy-prod.sh",
        branch="master",
        fail_call=None,
        response="ok",
        staging_bucket=STAGING_BUCKET,
        staging_distribution=STAGING_DISTRIBUTION,
    ):
        self.journal.write_text("", encoding="utf-8")
        (self.bin.parent / "response").write_text(response, encoding="utf-8")
        result = subprocess.run(
            [str(self.bin / "bash"), f"scripts/{script}", *args],
            cwd=self.repo,
            env={
                "PATH": str(self.bin),
                "HOME": str(self.home),
                "DEPLOY_CALLS": str(self.journal),
                "DEPLOY_BRANCH": branch,
                "DEPLOY_BUCKET": BUCKET,
                "DEPLOY_DISTRIBUTION": DISTRIBUTION,
                "DEPLOY_FAIL_CALL": json.dumps(fail_call),
                "DEPLOY_TOKEN": TOKEN,
                "STAGING_BUCKET": staging_bucket,
                "CLOUDFRONT_DISTRIBUTION_ID": staging_distribution,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        calls = [
            json.loads(line)
            for line in self.journal.read_text(encoding="utf-8").splitlines()
        ]
        return result, calls

    def run_staging(self, *args, **kwargs):
        return self.run_deploy(
            *args, script="deploy-staging-root.sh", **kwargs
        )

    def publication_steps(self, bucket=BUCKET, distribution=DISTRIBUTION):
        uploads = [
            [
                "aws",
                "s3",
                "cp",
                str(self.build / path),
                f"s3://{bucket}/{path}",
                "--no-follow-symlinks",
                "--region",
                "eu-west-1",
            ]
            for path in (ENTRY_ASSET, FONT, "favicon.ico", "index.html")
        ]
        invalidation = [
            "aws",
            "cloudfront",
            "create-invalidation",
            "--distribution-id",
            distribution,
            "--paths",
            "/index.html",
            "--query",
            "Invalidation.Id",
            "--output",
            "text",
        ]
        return [*uploads, invalidation]

    def production_publication_steps(self):
        wait = [
            "aws",
            "cloudfront",
            "wait",
            "invalidation-completed",
            "--distribution-id",
            DISTRIBUTION,
            "--id",
            "FIXTURE-INVALIDATION",
        ]
        return [
            *self.publication_steps(),
            ["timeout", "--kill-after=5s", "12m", *wait],
            wait,
        ]

    def test_exact_copies_then_completed_invalidation_and_screen_refresh(self):
        result, calls = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        pull = ["pull", "--ff-only", "origin", "master"]
        self.assertIn(["git", "-C", str(self.repo), *pull], calls)
        self.assertIn(f'manual/{"a" * 40}/skip-checks=false', result.stdout)
        refresh_writes = [
            [
                "firebase",
                "-P",
                "vikes-match-clock-firebase",
                "database:set",
                f"/states/{venue}/controller/refreshToken",
                "-f",
                "-d",
                json.dumps(TOKEN),
            ]
            for venue in VENUES
        ]
        self.assertEqual(
            [
                call
                for call in calls
                if call[0] in {"aws", "curl", "firebase", "timeout", "uuidgen"}
            ],
            [
                *self.production_publication_steps(),
                ["curl", "/"],
                ["curl", "/index.html"],
                ["curl", f"/{ENTRY_ASSET}"],
                ["uuidgen"],
                *refresh_writes,
            ],
        )

    def test_public_byte_failures_block_manual_refresh(self):
        for case in ("/", "/index.html", f"/{ENTRY_ASSET}", "mime", "timeout"):
            with self.subTest(case=case):
                result, calls = self.run_deploy("--skip-checks", response=case)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("no screen refresh requested", result.stderr)
                self.assertIn('"matched": false', result.stdout)
                self.assertIn("skip-checks=true", result.stdout)
                self.assertFalse(
                    any(c[0] in {"firebase", "uuidgen"} for c in calls)
                )

    def test_changed_build_after_upload_blocks_manual_refresh(self):
        result, calls = self.run_deploy(response="mutate")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("differs from the pre-upload manifest", result.stderr)
        self.assertFalse(
            any(c[0] in {"curl", "firebase", "uuidgen"} for c in calls)
        )

    def test_publication_failure_stops_before_any_refresh(self):
        steps = self.production_publication_steps()
        for failed in (1, 3, 4, 6):
            with self.subTest(call=steps[failed]):
                result, calls = self.run_deploy(fail_call=steps[failed])
                self.assertEqual(result.returncode, 42, result.stderr)
                self.assertEqual(
                    [
                        call
                        for call in calls
                        if call[0] in {"aws", "firebase", "timeout", "uuidgen"}
                    ],
                    steps[: failed + 1],
                )
                self.assertNotIn("Production deploy complete!", result.stdout)

    def test_unexpected_namespaces_fail_even_with_skip_checks(self):
        for namespace in ("pr-images", "staging-preview"):
            with self.subTest(namespace=namespace):
                unexpected = self.build / namespace / "index.html"
                unexpected.parent.mkdir()
                unexpected.write_bytes(b"fixture")
                try:
                    result, calls = self.run_deploy(
                        "--skip-checks", branch="feature"
                    )
                finally:
                    unexpected.unlink()
                    unexpected.parent.rmdir()
                self.assertEqual(result.returncode, 1)
                self.assertIn(
                    f"Unexpected root build directory: {namespace!r}",
                    result.stderr,
                )
                self.assertEqual(
                    calls, [["pnpm", "install"], ["pnpm", "build"]]
                )

    def test_branch_guard_stops_before_install_or_publication(self):
        result, calls = self.run_deploy(branch="feature")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Must be on master branch", result.stderr)
        branch_probe = ["rev-parse", "--abbrev-ref", "HEAD"]
        self.assertEqual(calls, [["git", "-C", str(self.repo), *branch_probe]])

    def test_staging_copies_only_inventory_then_invalidates_and_waits(self):
        result, calls = self.run_staging()
        self.assertEqual(result.returncode, 0, result.stderr)
        steps = self.publication_steps(STAGING_BUCKET, STAGING_DISTRIBUTION)
        wait = [
            "aws",
            "cloudfront",
            "wait",
            "invalidation-completed",
            "--distribution-id",
            STAGING_DISTRIBUTION,
            "--id",
            "FIXTURE-INVALIDATION",
        ]
        self.assertEqual(calls, [*steps, wait])
        self.assertIn("Invalidation complete", result.stdout)

    def test_staging_copy_failure_withholds_entry_or_invalidation(self):
        steps = self.publication_steps(STAGING_BUCKET, STAGING_DISTRIBUTION)
        for failed in (1, 3):
            with self.subTest(call=steps[failed]):
                result, calls = self.run_staging(fail_call=steps[failed])
                self.assertEqual(result.returncode, 42, result.stderr)
                self.assertEqual(calls, steps[: failed + 1])

    def test_staging_requires_root_destination_metadata(self):
        invalid_invocations = (
            ((), {"staging_bucket": ""}, "staging bucket metadata"),
            ((), {"staging_distribution": ""}, "distribution metadata"),
            (
                (),
                {"staging_bucket": f"{STAGING_BUCKET}/preview"},
                "bare S3 bucket",
            ),
            (("preview",), {}, "Usage:"),
        )
        for args, kwargs, diagnostic in invalid_invocations:
            with self.subTest(args=args, kwargs=kwargs):
                result, calls = self.run_staging(*args, **kwargs)
                self.assertEqual(result.returncode, 1)
                self.assertIn(diagnostic, result.stderr)
                self.assertEqual(calls, [])

    def test_staging_rejects_a_foreign_root_directory(self):
        foreign = self.build / "pr-images"
        foreign.mkdir()
        (foreign / "shot.png").write_bytes(b"fixture image")
        result, calls = self.run_staging()
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            "Unexpected root build directory: 'pr-images'", result.stderr
        )
        self.assertEqual(calls, [])

    def test_staging_rejects_an_entry_built_for_a_subpath(self):
        entry = f'<script type="module" src="/preview/{ENTRY_ASSET}"></script>'
        (self.build / "index.html").write_text(entry, encoding="utf-8")
        result, calls = self.run_staging()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unsupported local js reference", result.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
