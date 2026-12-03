import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from gzip import compress
from http.client import HTTPException
from io import BytesIO, StringIO
from pathlib import Path
from runpy import run_path
from unittest.mock import DEFAULT, MagicMock, patch

import verify_frontend_release as release

JS = "/assets/index-Ab12_cdE.js"
CSS = "/assets/index-Fg34-hiJ.css"
CHUNK = "/assets/vendor-Jk56_lmN.js"
OLD_JS = "/assets/index-Old_6789.js"
ORIGIN = release.ORIGINS["production"]
ENTRY = (
    '<!doctype html><script type="module" src="'
    + JS
    + '"></script><link rel="stylesheet" href=".'
    + CSS
    + '"><link rel="modulepreload" href="'
    + CHUNK
    + '"><script src="https://vendor.example/api.js"></script>'
    + '<link rel="stylesheet" href="//vendor.example/fonts.css">'
    + '<link rel="icon" href="/favicon.ico">'
).encode()


def expected(path, data):
    return release.Expected(path, len(data), release.digest(data))


def response(
    body,
    content_type="application/javascript",
    status="200 OK",
    *,
    encodings=(),
):
    headers = f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\n"
    headers += "".join(f"Content-Encoding: {value}\r\n" for value in encodings)
    return BytesIO(headers.encode() + b"\r\n" + body)


class FrontendReleaseTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.build = Path(temporary.name)
        (self.build / "assets").mkdir()
        (self.build / "index.html").write_bytes(ENTRY)
        for path in (JS, CSS, CHUNK):
            (self.build / path[1:]).write_bytes(path.encode())

    def manifest(self):
        return release.expected_build(
            self.build, ORIGIN, "run 123 artifact 456"
        )

    def test_expected_files_come_from_local_entry_and_bytes(self):
        manifest = self.manifest()
        self.assertEqual(manifest["baseUrl"], ORIGIN)
        self.assertEqual(manifest["source"], "run 123 artifact 456")
        self.assertEqual(
            release.Expected(**manifest["entry"]),
            expected("/index.html", ENTRY),
        )
        self.assertEqual(
            {release.Expected(**row) for row in manifest["assets"]},
            {expected(path, path.encode()) for path in (JS, CSS, CHUNK)},
        )
        (self.build / JS[1:]).unlink()
        with self.assertRaises(FileNotFoundError):
            self.manifest()

    def test_missing_module_and_unsafe_local_references_fail(self):
        entry = self.build / "index.html"
        entry.write_bytes(b"<!--" + ENTRY + b"-->")
        with self.assertRaisesRegex(ValueError, "hashed module script"):
            self.manifest()
        for path in (
            "/assets/../" + JS[1:],
            ".//assets/index-Ab12_cdE.js",
            JS + "?debug=1",
            "https://klukka.irdn.is" + JS,
            "/pr-images/index-Ab12_cdE.js",
        ):
            with self.subTest(path=path):
                entry.write_bytes(ENTRY.replace(JS.encode(), path.encode()))
                with self.assertRaisesRegex(ValueError, "Unsupported"):
                    self.manifest()

    def test_previous_manifest_accepts_older_distinct_path_and_deduplicates(
        self,
    ):
        current = self.manifest()
        old = expected(OLD_JS, b"old module")
        manifest = self.build / "previous.json"
        document = {
            "head": "a" * 40,
            "run": 123,
            "artifact": 456,
            "baseUrl": ORIGIN,
            "assets": [vars(old), vars(expected(CSS, CSS.encode()))],
        }
        manifest.write_text(json.dumps(document), encoding="utf-8")
        source, previous = release.previous_assets(manifest, ORIGIN)
        self.assertIn("run 123, artifact 456", source)
        plan = list(release.verification_plan(current, previous))
        self.assertEqual(
            [item.path for item in plan],
            ["/", "/index.html", *sorted((JS, CSS, CHUNK)), OLD_JS],
        )
        self.assertEqual(plan[-1], old)
        with self.assertRaisesRegex(ValueError, "selected origin"):
            release.previous_assets(manifest, release.ORIGINS["staging"])
        with self.assertRaisesRegex(ValueError, "Conflicting expectations"):
            release.verification_plan(current, {CSS: expected(CSS, b"other")})

        for unsafe in (
            "//third.example" + OLD_JS,
            "/index.html",
            OLD_JS + "?1",
        ):
            with self.subTest(path=unsafe):
                document["assets"][0] = vars(expected(unsafe, b"old module"))
                manifest.write_text(json.dumps(document), encoding="utf-8")
                with self.assertRaisesRegex(
                    ValueError, "Invalid or duplicate"
                ):
                    release.previous_assets(manifest, ORIGIN)

    def test_current_or_old_asset_must_return_exact_module_bytes_and_type(
        self,
    ):
        for path in (JS, OLD_JS):
            with self.subTest(path=path):
                body = b"actual JS"
                item = expected(path, body)
                actual, media_type = release.response_body(
                    response(body), item
                )
                self.assertEqual(media_type, "application/javascript")
                release.check_bytes(actual, item)
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    release.check_bytes(b"other JS!", item)
                with self.assertRaisesRegex(
                    ValueError, "200.*Content-Type.*text/html"
                ):
                    release.response_body(response(ENTRY, "text/html"), item)
                with self.assertRaisesRegex(ValueError, "HTTP 302"):
                    release.response_body(
                        response(body, status="302 Found"), item
                    )
                with self.assertRaisesRegex(ValueError, "body exceeds"):
                    release.response_body(response(body + b"!"), item)

    def test_curl_uses_a_fixed_origin_without_redirects_or_credentials(self):
        item = expected(JS, b"ok")
        with patch.object(release.subprocess, "Popen") as popen:
            curl = popen.return_value.__enter__.return_value
            curl.stdout = response(compress(b"ok"), encodings=("gzip",))
            curl.wait.return_value = 0
            curl.poll.return_value = 0
            media_type = release.verify_response(
                ORIGIN, item, time.monotonic() + 10
            )
            self.assertEqual(media_type, "application/javascript")
            args = popen.call_args.args[0]
            self.assertEqual(
                args[:7],
                [
                    "curl",
                    "--disable",
                    "--noproxy",
                    "*",
                    "--proto",
                    "=https",
                    "--http1.1",
                ],
            )
            self.assertEqual(
                args[-3:],
                ["--header", "Accept-Encoding: gzip, identity", ORIGIN + JS],
            )
            self.assertIn("GET", args)
            self.assertEqual(args[args.index("--max-redirs") + 1], "0")
            self.assertIn("--max-time", args)
            self.assertEqual(
                args[args.index("--max-filesize") + 1],
                str(release.MAX_ASSET_BYTES),
            )
            for flag in (
                "--location",
                "--netrc",
                "--user",
                "--cookie",
                "--compressed",
                "--retry",
            ):
                self.assertNotIn(flag, args)

    def test_identity_and_gzip_match_same_bytes_for_entry_and_assets(self):
        for path, mime, body in (
            ("/", "text/html", ENTRY),
            ("/index.html", "text/html", ENTRY),
            (CSS, "text/css", b"body { color: red; }"),
            (JS, "application/javascript", b"export const value = 1;"),
        ):
            item = expected(path, body)
            for encodings, encoded in (
                ((), body),
                (("identity",), body),
                (("GZip",), compress(body)),
            ):
                with self.subTest(path=path, encodings=encodings):
                    actual, media_type = release.response_body(
                        response(
                            encoded,
                            mime + "; charset=UTF-8",
                            encodings=encodings,
                        ),
                        item,
                    )
                    self.assertEqual(media_type, mime)
                    release.check_bytes(actual, item)

    def test_gzip_must_decode_to_expected_size_and_hash(self):
        item = expected(JS, b"body")
        for body, failure in ((b"bod", "has 3 bytes"), (b"Body", "SHA-256")):
            with self.subTest(body=body):
                actual, _ = release.response_body(
                    response(compress(body), encodings=("gzip",)), item
                )
                with self.assertRaisesRegex(ValueError, failure):
                    release.check_bytes(actual, item)

    def test_gzip_enforces_encoded_and_decoded_limits(self):
        item = expected(JS, b"body")
        encoded = compress(b"body")
        with patch.object(release, "BODY_CHUNK_BYTES", 7):
            with patch.object(release, "MAX_ASSET_BYTES", len(encoded)):
                body, _ = release.response_body(
                    response(encoded, encodings=("gzip",)), item
                )
                release.check_bytes(body, item)
            with patch.object(release, "MAX_ASSET_BYTES", len(encoded) - 1):
                with self.assertRaisesRegex(ValueError, "encoded bytes"):
                    release.response_body(
                        response(encoded, encodings=("gzip",)), item
                    )
        with self.assertRaisesRegex(ValueError, "decoded body exceeds"):
            release.response_body(
                response(compress(b"body!"), encodings=("gzip",)), item
            )

    def test_rejects_invalid_gzip_and_trailing_data(self):
        item = expected(JS, b"body")
        encoded = compress(b"body")
        bad_crc = encoded[:-8] + bytes([encoded[-8] ^ 1]) + encoded[-7:]
        for body, failure in (
            (b"body", "invalid gzip"),
            (bad_crc, "invalid gzip"),
            (encoded[:-1], "truncated gzip"),
            (encoded + b"\x00", "trailing data"),
            (encoded + compress(b""), "trailing data"),
        ):
            with self.subTest(failure=failure, body=body):
                with self.assertRaisesRegex(ValueError, failure):
                    release.response_body(
                        response(body, encodings=("gzip",)), item
                    )
        with patch.object(release, "BODY_CHUNK_BYTES", len(encoded)):
            with self.assertRaisesRegex(ValueError, "trailing data"):
                release.response_body(
                    response(encoded + b"x", encodings=("gzip",)), item
                )

    def test_rejects_oversized_headers_and_unsupported_encodings(self):
        item = expected(JS, b"body")
        with self.assertRaisesRegex(ValueError, "oversized HTTP headers"):
            release.response_body(
                response(b"body", "x" * release.MAX_HEADERS), item
            )
        for encodings in (("br",), ("gzip, identity",), ("gzip", "gzip")):
            with self.subTest(encodings=encodings):
                with self.assertRaisesRegex(
                    ValueError, "unsupported Content-Encoding"
                ):
                    release.response_body(
                        response(b"body", encodings=encodings), item
                    )

    def test_cli_reports_response_failures_and_checks_later_paths(self):
        path_types = {
            "/": "text/html",
            "/index.html": "text/html",
            CSS: "text/css",
            JS: "application/javascript",
            CHUNK: "application/javascript",
        }
        failures = {
            "/": "Could not parse HTTP response headers",
            "/index.html": "HTTP 200 has a truncated gzip body",
        }
        transfers = {}
        for path, media_type in path_types.items():
            transfer = MagicMock()
            curl = transfer.__enter__.return_value
            body = ENTRY if media_type == "text/html" else path.encode()
            if path == "/index.html":
                curl.stdout = response(
                    compress(body)[:-1], media_type, encodings=("gzip",)
                )
            else:
                curl.stdout = response(body, media_type)
            curl.poll.return_value = None if path in failures else 0
            curl.wait.return_value = 0
            transfers[ORIGIN + path] = transfer

        def fake_popen(command, **kwargs):
            return transfers[command[-1]]

        argv = [
            release.__file__,
            "verify",
            "--build",
            str(self.build),
            "--environment",
            "production",
            "--source",
            "run 123 artifact 456",
        ]
        stdout = StringIO()
        with (
            patch.object(sys, "argv", argv),
            patch.object(
                release.subprocess, "Popen", side_effect=fake_popen
            ) as popen,
            patch(
                "http.client.parse_headers",
                wraps=release.parse_headers,
                side_effect=[
                    HTTPException("mock parser failure"),
                    *([DEFAULT] * (len(transfers) - 1)),
                ],
            ),
            redirect_stdout(stdout),
            self.assertRaises(SystemExit) as exit_status,
        ):
            run_path(release.__file__, run_name="__main__")

        self.assertEqual(exit_status.exception.code, 1)
        self.assertCountEqual(
            [call.args[0][-1] for call in popen.call_args_list], transfers
        )
        for path in failures:
            transfer = transfers[ORIGIN + path]
            transfer.__enter__.return_value.kill.assert_called_once_with()
            transfer.__exit__.assert_called_once()
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["current"], self.manifest())
        self.assertTrue(report["startedAt"])
        self.assertCountEqual(
            report["results"],
            [
                *[
                    {"path": path, "matched": False, "error": error}
                    for path, error in failures.items()
                ],
                *[
                    {"path": path, "matched": True, "contentType": media_type}
                    for path, media_type in path_types.items()
                    if path not in failures
                ],
            ],
        )

    def test_disallowed_path_origin_and_exhausted_deadline_skip_transport(
        self,
    ):
        item = expected(JS, b"ok")
        with patch.object(release.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(ValueError, "allowlist"):
                release.verify_response(
                    "https://third.example", item, time.monotonic() + 1
                )
            with self.assertRaisesRegex(ValueError, "allowlist"):
                release.verify_response(
                    ORIGIN,
                    expected("/pr-images/x.js", b"ok"),
                    time.monotonic() + 1,
                )
            with self.assertRaisesRegex(ValueError, "time budget exhausted"):
                release.verify_response(ORIGIN, item, time.monotonic() - 1)
            popen.assert_not_called()
