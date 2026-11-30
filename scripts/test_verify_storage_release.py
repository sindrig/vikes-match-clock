import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import verify_storage_release as storage

STAGING = "projects/vikes-match-clock-staging"
PROD = "projects/vikes-match-clock-firebase"
STAGING_RELEASE = (
    f"{STAGING}/releases/firebase.storage/"
    "vikes-match-clock-staging.appspot.com"
)
PROD_RELEASE = (
    f"{PROD}/releases/firebase.storage/vikes-match-clock-firebase.appspot.com"
)
SOURCE = "// Reglur fyrir Víking\nservice firebase.storage {}\n"


class StorageReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.checkout = root / "checkout"
        self.checkout.mkdir()
        self.git("init", "--quiet")
        self.tracked = self.checkout / "storage.rules"
        self.tracked.write_bytes(SOURCE.encode())
        self.git("add", "storage.rules")
        self.git("commit", "--quiet", "-m", "Synthetic validated policy")
        self.revision = self.git("rev-parse", "HEAD").strip()
        self.release_path = root / "release.json"
        self.ruleset_path = root / "ruleset.json"
        self.release = {
            "name": STAGING_RELEASE,
            "rulesetName": f"{STAGING}/rulesets/sample-1",
            "updateTime": "2026-11-27T19:10:00Z",
        }
        self.file = {"name": "storage.rules", "content": SOURCE}
        self.ruleset = {
            "name": self.release["rulesetName"],
            "source": {"files": [self.file]},
        }

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-C",
                self.checkout,
                "-c",
                "user.name=Storage Test",
                "-c",
                "user.email=storage@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            text=True,
        )

    def save(self):
        self.release_path.write_bytes(json.dumps(self.release).encode())
        self.ruleset_path.write_bytes(json.dumps(self.ruleset).encode())

    def verify(self, target="staging", revision=None, checkout=None):
        return storage.verify(
            target,
            self.checkout if checkout is None else checkout,
            self.revision if revision is None else revision,
            self.release_path,
            self.ruleset_path,
        )

    def test_matches_saved_staging_binding_to_commit_bytes(self):
        self.save()
        self.tracked.write_bytes(b"// uncommitted working tree edit\n")
        self.assertEqual(
            self.verify(),
            {
                "status": "saved-records-match",
                "target": "staging",
                "revision": self.revision,
                "release": STAGING_RELEASE,
                "ruleset": self.release["rulesetName"],
                "releaseSnapshotSha256": hashlib.sha256(
                    self.release_path.read_bytes()
                ).hexdigest(),
                "rulesetSnapshotSha256": hashlib.sha256(
                    self.ruleset_path.read_bytes()
                ).hexdigest(),
                "storageRulesSha256": hashlib.sha256(
                    SOURCE.encode()
                ).hexdigest(),
            },
        )

    def test_matches_saved_production_binding(self):
        self.release.update(
            name=PROD_RELEASE, rulesetName=f"{PROD}/rulesets/id"
        )
        self.ruleset["name"] = self.release["rulesetName"]
        self.save()
        self.assertEqual(self.verify("prod")["release"], PROD_RELEASE)

    def test_rejects_inexact_release_names(self):
        for name in (
            STAGING_RELEASE + ".other",
            STAGING_RELEASE + "/extra",
            f"{STAGING}/releases/firebase.storage",
            f"{STAGING}/releases/firebase.storage/other.appspot.com",
            PROD_RELEASE,
            None,
        ):
            with self.subTest(name=name):
                self.release["name"] = name
                self.save()
                with self.assertRaisesRegex(ValueError, "Release name"):
                    self.verify()

    def test_rejects_invalid_or_foreign_pointer_even_when_ruleset_agrees(self):
        for pointer in (
            f"{PROD}/rulesets/sample-1",
            f"{STAGING}/rulesets/sample-1/extra",
            f"{STAGING}/rulesets/",
            f"{STAGING}/rulesets/%2e",
            None,
        ):
            with self.subTest(pointer=pointer):
                self.release["rulesetName"] = pointer
                self.ruleset["name"] = pointer
                self.save()
                with self.assertRaisesRegex(ValueError, "release pointer"):
                    self.verify()

    def test_rejects_different_ruleset_even_with_identical_source(self):
        for name in (f"{STAGING}/rulesets/sample-10", None):
            with self.subTest(name=name):
                self.ruleset["name"] = name
                self.save()
                with self.assertRaisesRegex(ValueError, "Ruleset name"):
                    self.verify()

    def test_checks_exact_source_bytes(self):
        for changed in (
            SOURCE.replace("\n", "\r\n"),
            SOURCE.rstrip("\n"),
            SOURCE.replace("Víking", "Viking"),
        ):
            with self.subTest(changed=changed):
                self.file["content"] = changed
                self.save()
                with self.assertRaisesRegex(ValueError, "source bytes differ"):
                    self.verify()

    def test_rejects_wrong_source_name_or_additional_files(self):
        for files in (
            [{**self.file, "name": "./storage.rules"}],
            [self.file, self.file.copy()],
            [self.file, {**self.file, "name": "extra.rules"}],
            [],
        ):
            with self.subTest(files=files):
                self.ruleset["source"]["files"] = files
                self.save()
                with self.assertRaisesRegex(ValueError, "Ruleset source"):
                    self.verify()

    def test_rejects_missing_malformed_or_oversized_snapshots(self):
        self.save()
        self.release_path.unlink()
        with self.assertRaisesRegex(ValueError, "Cannot read Release"):
            self.verify()
        for raw in (
            b"{",
            b"[]",
            b'{"name":1,"name":2}',
            b'{"source":{"files":[{"name":1,"name":2}]}}',
            b'{"value":NaN}',
            b'"\xff"',
            b" " * (storage.MAX_BYTES + 1),
        ):
            with self.subTest(size=len(raw)):
                self.save()
                self.ruleset_path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, "Ruleset snapshot"):
                    self.verify()

    def test_rejects_wrong_revision_or_nonroot_selection(self):
        self.save()
        child = self.checkout / "child"
        child.mkdir()
        with self.assertRaisesRegex(ValueError, "checkout root"):
            self.verify(checkout=child)
        self.git("commit", "--quiet", "--allow-empty", "-m", "Other revision")
        with self.assertRaisesRegex(ValueError, "validated commit"):
            self.verify()

    def test_cli_compares_synthetic_snapshots_with_repository_commit(self):
        script = Path(storage.__file__).resolve()
        root = script.parents[1]
        revision = subprocess.check_output(
            ["git", "-C", root, "rev-parse", "HEAD"], text=True
        ).strip()
        policy = subprocess.check_output(
            ["git", "-C", root, "show", f"{revision}:storage.rules"]
        )
        self.file["content"] = policy.decode("utf-8")
        self.save()
        command = [
            sys.executable,
            "-IB",
            script,
            "--target",
            "staging",
            "--checkout",
            root,
            "--revision",
            revision,
            "--release",
            self.release_path,
            "--ruleset",
            self.ruleset_path,
        ]
        result = subprocess.run(
            command, cwd=self.checkout, capture_output=True, check=True
        )
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "saved-records-match")
        self.assertEqual(report["revision"], revision)
        self.assertEqual(report["release"], STAGING_RELEASE)
        self.assertEqual(report["ruleset"], self.release["rulesetName"])
        for field, data in (
            ("storageRulesSha256", policy),
            ("releaseSnapshotSha256", self.release_path.read_bytes()),
            ("rulesetSnapshotSha256", self.ruleset_path.read_bytes()),
        ):
            self.assertEqual(report[field], hashlib.sha256(data).hexdigest())

        rejected = subprocess.run(
            [*command, "--unexpected"], cwd=self.checkout, capture_output=True
        )
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, b"")
        self.assertIn(b"unrecognized arguments: --unexpected", rejected.stderr)

    def test_failure_output_omits_source(self):
        self.file["content"] = "synthetic confidential marker"
        self.save()
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as error:
                storage.main(
                    [
                        "--target",
                        "staging",
                        "--checkout",
                        str(self.checkout),
                        "--revision",
                        self.revision,
                        "--release",
                        str(self.release_path),
                        "--ruleset",
                        str(self.ruleset_path),
                    ]
                )
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("source bytes differ", stderr.getvalue())
        self.assertNotIn(self.file["content"], stderr.getvalue())
