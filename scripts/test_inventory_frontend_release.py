import hashlib
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import inventory_frontend_release as release

ENTRY_JS = "assets/index-Ab12_cdE.js"
ENTRY_CSS = "assets/index-Fg34-hiJ.css"
LAZY_CHUNK = "assets/lazy-A1b2c3D4.js"
FONT = "assets/fonts/Þór Th-Ef56-ghI.woff2"
FIXTURE = {
    "index.html": (
        f'<script type="module" src="/{ENTRY_JS}"></script>'
        f'<link rel="stylesheet" href="/{ENTRY_CSS}">'
    ).encode(),
    ENTRY_JS: b'import("./lazy-A1b2c3D4.js");',
    ENTRY_CSS: b"body {}",
    LAZY_CHUNK: b"export default 1;",
    FONT: b"synthetic font",
    "assets/empty.dat": b"",
    "favicon.ico": b"synthetic icon",
}


class FrontendInventoryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name).resolve()
        self.build = self.make_build("build", FIXTURE)

    def make_build(self, name, contents):
        root = self.parent / name
        root.mkdir()
        for path, data in contents.items():
            file = root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        return root

    def test_inventory_binds_all_files_in_stable_order(self):
        alternate = self.make_build(
            "alternate", dict(reversed(FIXTURE.items()))
        )
        os.utime(alternate / ENTRY_JS, (10, 10))
        expected = {
            "format": "clock-root-build-inventory-v1",
            "files": [
                {
                    "path": path,
                    "bytes": len(FIXTURE[path]),
                    "sha256": hashlib.sha256(FIXTURE[path]).hexdigest(),
                }
                for path in sorted(FIXTURE)
            ],
        }
        canonical = json.dumps(expected, sort_keys=True, separators=(",", ":"))
        expected["inventorySha256"] = hashlib.sha256(
            canonical.encode("ascii")
        ).hexdigest()
        self.assertEqual(release.inventory_build(self.build), expected)
        self.assertEqual(release.inventory_build(alternate), expected)

    def test_non_entry_bytes_change_digest_at_the_same_size(self):
        before = release.inventory_build(self.build)["inventorySha256"]
        for path in (LAZY_CHUNK, FONT, "favicon.ico"):
            with self.subTest(path=path):
                file = self.build / path
                file.write_bytes(b"X" * len(FIXTURE[path]))
                after = release.inventory_build(self.build)["inventorySha256"]
                self.assertNotEqual(after, before)
                file.write_bytes(FIXTURE[path])

    def test_inventory_changes_when_a_file_is_renamed_or_removed(self):
        before = release.inventory_build(self.build)["inventorySha256"]
        renamed = (self.build / FONT).rename(self.build / "assets/font.woff2")
        after_rename = release.inventory_build(self.build)["inventorySha256"]
        renamed.unlink()
        after_removal = release.inventory_build(self.build)["inventorySha256"]
        self.assertEqual(len({before, after_rename, after_removal}), 3)

    def test_rejects_unsafe_and_ambiguous_names(self):
        for name in (
            "..\\outside.js",
            "%2e%2e",
            "map.js?query",
            "image.svg#fragment",
            "newline\nfile",
            ".hidden",
            "font.woff2 ",
            "Vi\u0301kingur.png",
            "INDEX-AB12_CDE.JS",
        ):
            with self.subTest(name=name):
                file = self.build / "assets" / name
                file.touch(exist_ok=False)
                with self.assertRaisesRegex(ValueError, "Unsafe or ambiguous"):
                    release.inventory_build(self.build)
                file.unlink()

    def test_rejects_foreign_root_namespaces(self):
        for name in ("pr-images", "sandbox", "unrelated.json"):
            with self.subTest(name=name):
                path = self.build / name
                if name.endswith(".json"):
                    path.touch()
                else:
                    path.mkdir()
                with self.assertRaisesRegex(ValueError, "Unexpected root"):
                    release.inventory_build(self.build)
                if path.is_dir():
                    path.rmdir()
                else:
                    path.unlink()

    def test_rejects_symlinks_and_nonregular_files(self):
        alias = self.parent / "alias"
        for target, root in (
            (self.build, alias),
            (self.parent, alias / "build"),
        ):
            with self.subTest(root=root):
                alias.symlink_to(target, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "symlinks"):
                    release.inventory_build(root)
                alias.unlink()

        path = self.build / "assets" / "unexpected"
        for target in (
            self.build / ENTRY_JS,
            self.build / "assets" / "fonts",
            self.parent / "missing",
        ):
            with self.subTest(target=target):
                path.symlink_to(target)
                with self.assertRaisesRegex(ValueError, "nonregular"):
                    release.inventory_build(self.build)
                path.unlink()
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, "nonregular"):
            release.inventory_build(self.build)
        path.unlink()
        os.link(self.build / ENTRY_JS, path)
        with self.assertRaisesRegex(ValueError, "Hard-linked"):
            release.inventory_build(self.build)

    def test_rejects_incomplete_or_non_root_build(self):
        for path in ("index.html", ENTRY_JS, ENTRY_CSS):
            with self.subTest(path=path):
                file = self.build / path
                file.unlink()
                with self.assertRaisesRegex(ValueError, "missing|Missing"):
                    release.inventory_build(self.build)
                file.write_bytes(FIXTURE[path])
        (self.build / ENTRY_JS).write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "empty entry asset"):
            release.inventory_build(self.build)

        entry = self.build / "index.html"
        entry.write_bytes(
            FIXTURE["index.html"].replace(b"/assets/", b"/pr/assets/")
        )
        with self.assertRaisesRegex(ValueError, "Unsupported local"):
            release.inventory_build(self.build)
        entry.write_bytes(b"<html></html>")
        with self.assertRaisesRegex(ValueError, "local hashed module script"):
            release.inventory_build(self.build)

    def test_bad_input_emits_no_manifest(self):
        for path in (self.parent / "missing", self.build / "index.html"):
            with self.subTest(path=path):
                stdout, stderr = StringIO(), StringIO()
                with redirect_stdout(stdout), redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as raised:
                        release.main(["--build", str(path)])
                self.assertEqual(raised.exception.code, 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertTrue(stderr.getvalue())
