"""Record and compare the public bytes of a validated root Clock build."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import zlib
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.client import HTTPException, parse_headers
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

ORIGINS = {
    "staging": "https://staging-klukka.irdn.is",
    "production": "https://klukka.irdn.is",
}
FIRST_PARTY_HOSTS = {urlsplit(origin).hostname for origin in ORIGINS.values()}
ENTRY_PATHS = ("/", "/index.html")
ASSET_PATH = re.compile(
    r"/assets/[A-Za-z0-9_-]{1,200}-[A-Za-z0-9_-]{8}\.(js|css)"
)
MIME_TYPES = {
    "html": {"text/html"},
    "js": {"application/javascript", "text/javascript"},
    "css": {"text/css"},
}
MAX_ASSETS = 32
MAX_HTML = 128 * 1024
MAX_ASSET_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_HEADERS = 32 * 1024
BODY_CHUNK_BYTES = 64 * 1024
RUN_SECONDS = 60
REQUEST_SECONDS = 10


@dataclass(frozen=True)
class Expected:
    path: str
    bytes: int
    sha256: str

    @property
    def kind(self):
        return (
            "html" if self.path in ENTRY_PATHS else self.path.rsplit(".", 1)[1]
        )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path, limit):
    if not path.is_file():
        raise ValueError(f"Expected a regular file at {path}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError(f"Expected 1 to {limit} bytes at {path}")
    return data


class EntryReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = set()
        self.has_module = False

    def handle_starttag(self, tag, attrs):
        attrs = {key: value or "" for key, value in attrs}
        if tag == "base" and "href" in attrs:
            raise ValueError("A root Clock build cannot set <base href>")
        if tag == "script" and "src" in attrs:
            if self.add_reference(attrs["src"], "js"):
                self.has_module |= attrs.get("type", "").lower() == "module"
        if tag == "link":
            rel = attrs.get("rel", "").lower().split()
            if "stylesheet" in rel:
                self.add_reference(attrs.get("href", ""), "css")
            if "modulepreload" in rel:
                self.add_reference(attrs.get("href", ""), "js")

    def add_reference(self, reference, kind):
        if "\\" in reference or any(ord(char) <= 32 for char in reference):
            raise ValueError(f"Unsupported asset reference {reference!r}")
        parsed = urlsplit(reference)
        if parsed.netloc or parsed.scheme:
            if (
                parsed.hostname
                and parsed.hostname.rstrip(".") not in FIRST_PARTY_HOSTS
                and parsed.scheme in {"", "https", "http"}
                and parsed.username is None
                and "%" not in parsed.netloc
            ):
                return False
            raise ValueError(f"Unsupported asset reference {reference!r}")
        # Match the raw spelling before URL normalization can hide traversal,
        # encoding, credentials, or query and fragment suffixes.
        path = reference
        if not path.startswith("/"):
            path = "/" + path.removeprefix("./")
        match = ASSET_PATH.fullmatch(path)
        if not match or match[1] != kind:
            raise ValueError(
                f"Unsupported local {kind} reference {reference!r}"
            )
        self.assets.add(path)
        if len(self.assets) > MAX_ASSETS:
            raise ValueError(f"Entry has more than {MAX_ASSETS} assets")
        return True


def expected_build(build, origin, source):
    build = build.resolve(strict=True)
    entry = build / "index.html"
    if entry.resolve(strict=True) != entry:
        raise ValueError("Build index.html must not be a symlink")
    html = read_file(entry, MAX_HTML)
    references = EntryReferences()
    references.feed(html.decode("utf-8"))
    references.close()
    if not references.has_module:
        raise ValueError("Entry HTML needs a local hashed module script")

    assets = []
    total = 2 * len(html)
    for path in sorted(references.assets):
        file = build / path[1:]
        if file.resolve(strict=True) != file:
            raise ValueError(f"Build asset path must not use symlinks: {path}")
        data = read_file(file, MAX_ASSET_BYTES)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Current release exceeds the total byte budget")
        assets.append(Expected(path, len(data), digest(data)))
    return {
        "source": source,
        "baseUrl": origin,
        "entry": asdict(Expected("/index.html", len(html), digest(html))),
        "assets": [asdict(asset) for asset in assets],
    }


def valid_source(source):
    return (
        isinstance(source, str) and bool(source.strip()) and len(source) <= 200
    )


def previous_assets(path, origin):
    document = json.loads(read_file(path, MAX_HTML))
    if not isinstance(document, dict) or document.get("baseUrl") != origin:
        raise ValueError("Previous manifest must match the selected origin")
    source = document.get("source")
    if source is None:
        # The archived observations used GitHub run and artifact metadata.
        run, artifact, head = (
            document.get(key) for key in ("run", "artifact", "head")
        )
        if (
            type(run) is int
            and 0 < run < 10**20
            and type(artifact) is int
            and 0 < artifact < 10**20
            and isinstance(head, str)
            and re.fullmatch(r"[0-9a-f]{40}", head)
        ):
            source = f"GitHub run {run}, artifact {artifact}, head {head}"
    if not valid_source(source):
        raise ValueError("Previous manifest needs a source identity")
    rows = document.get("assets")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ASSETS:
        raise ValueError(
            "Previous manifest needs a bounded list of hashed assets"
        )
    assets = {}
    for row in rows:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("path"), str)
            or not ASSET_PATH.fullmatch(row["path"])
            or type(row.get("bytes")) is not int
            or not 1 <= row["bytes"] <= MAX_ASSET_BYTES
            or not isinstance(row.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
            or row["path"] in assets
        ):
            raise ValueError("Invalid or duplicate previous manifest asset")
        assets[row["path"]] = Expected(
            row["path"], row["bytes"], row["sha256"]
        )
    return source, assets


def verification_plan(current, previous):
    entry = Expected(**current["entry"])
    plan = {
        path: Expected(path, entry.bytes, entry.sha256) for path in ENTRY_PATHS
    }
    plan.update((row["path"], Expected(**row)) for row in current["assets"])
    for path, expected in previous.items():
        if path in plan and plan[path] != expected:
            raise ValueError(
                f"Conflicting expectations for immutable path {path}"
            )
        plan[path] = expected
    if sum(expected.bytes for expected in plan.values()) > MAX_TOTAL_BYTES:
        raise ValueError("Verification plan exceeds the total byte budget")
    return plan.values()


def gzip_body(stream, expected):
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    decoded = bytearray()
    encoded_bytes = 0
    while chunk := stream.read(
        min(BODY_CHUNK_BYTES, MAX_ASSET_BYTES - encoded_bytes + 1)
    ):
        encoded_bytes += len(chunk)
        if encoded_bytes > MAX_ASSET_BYTES:
            raise ValueError(
                f"HTTP 200 gzip body exceeds {MAX_ASSET_BYTES} encoded bytes"
            )
        # The extra byte detects overflow and keeps zlib's limit nonzero.
        try:
            decoded.extend(
                decoder.decompress(chunk, expected.bytes - len(decoded) + 1)
            )
        except zlib.error as error:
            raise ValueError("HTTP 200 has an invalid gzip body") from error
        if len(decoded) > expected.bytes:
            raise ValueError(
                "HTTP 200 decoded body exceeds expected "
                f"{expected.bytes} bytes"
            )
        if decoder.eof:
            if decoder.unused_data or stream.read(1):
                raise ValueError("HTTP 200 gzip body has trailing data")
            return bytes(decoded)
    raise ValueError("HTTP 200 has a truncated gzip body")


def response_body(stream, expected):
    status_line = stream.readline(MAX_HEADERS + 1)
    status = re.match(rb"HTTP/1\.[01] ([0-9]{3})(?: |\r\n)", status_line)
    if not status:
        raise ValueError("No usable HTTP status line")
    if status[1] != b"200":
        raise ValueError(f"HTTP {status[1].decode()} (expected 200)")

    header_lines = bytearray()
    while True:
        remaining = MAX_HEADERS - len(status_line) - len(header_lines)
        line = stream.readline(max(remaining, 0) + 1)
        if len(line) > remaining or not line.endswith(b"\r\n"):
            raise ValueError("Incomplete or oversized HTTP headers")
        if line == b"\r\n":
            break
        header_lines.extend(line)
    try:
        headers = parse_headers(BytesIO(header_lines))
    except HTTPException as error:
        raise ValueError("Could not parse HTTP response headers") from error
    types = headers.get_all("Content-Type", [])
    media_type = types[0].split(";", 1)[0].strip().lower() if types else ""
    if len(types) != 1 or media_type not in MIME_TYPES[expected.kind]:
        raise ValueError(f"HTTP 200 with unexpected Content-Type {types!r}")
    encodings = headers.get_all("Content-Encoding", [])
    normalized = [value.strip().lower() for value in encodings]
    if normalized == ["gzip"]:
        return gzip_body(stream, expected), media_type
    if normalized and normalized != ["identity"]:
        raise ValueError(
            f"HTTP 200 with unsupported Content-Encoding {encodings!r}"
        )
    body = stream.read(expected.bytes + 1)
    if len(body) > expected.bytes:
        raise ValueError(
            f"HTTP 200 body exceeds expected {expected.bytes} bytes"
        )
    return body, media_type


def check_bytes(body, expected):
    actual_hash = digest(body)
    if len(body) != expected.bytes or actual_hash != expected.sha256:
        raise ValueError(
            f"HTTP 200 body has {len(body)} bytes and SHA-256 {actual_hash}, "
            f"expected {expected.bytes} bytes and SHA-256 {expected.sha256}"
        )


def verify_response(origin, expected, deadline):
    if origin not in ORIGINS.values() or (
        expected.path not in ENTRY_PATHS
        and not ASSET_PATH.fullmatch(expected.path)
    ):
        raise ValueError("Request is outside the frontend release allowlist")
    seconds = min(REQUEST_SECONDS, deadline - time.monotonic())
    if seconds < 0.1:
        raise ValueError("Verification time budget exhausted")
    command = [
        "curl",
        "--disable",
        "--noproxy",
        "*",
        "--proto",
        "=https",
        "--http1.1",
        "--max-redirs",
        "0",
        "--silent",
        "--include",
        "--request",
        "GET",
        "--max-time",
        f"{seconds:.3f}",
        "--max-filesize",
        str(MAX_ASSET_BYTES),
        "--header",
        "Accept-Encoding: gzip, identity",
        origin + expected.path,
    ]
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as curl:
        try:
            body, media_type = response_body(curl.stdout, expected)
            if curl.wait() != 0:
                raise ValueError(
                    f"Incomplete HTTP transfer (curl {curl.returncode})"
                )
        finally:
            if curl.poll() is None:
                curl.kill()
    check_bytes(body, expected)
    return media_type


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("manifest", "verify"))
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--environment", required=True, choices=ORIGINS)
    parser.add_argument(
        "--source", required=True, help="Artifact or local build ID"
    )
    parser.add_argument("--previous-manifest", type=Path)
    parser.add_argument(
        "--expected-manifest-json",
        help="Require the exact output of manifest mode from before upload",
    )
    args = parser.parse_args()
    if not valid_source(args.source):
        parser.error(
            "--source must be a nonblank identity of at most 200 characters"
        )
    if args.mode == "manifest" and args.previous_manifest:
        parser.error("--previous-manifest requires verify mode")
    if args.mode == "manifest" and args.expected_manifest_json is not None:
        parser.error("--expected-manifest-json requires verify mode")

    origin = ORIGINS[args.environment]
    try:
        current = expected_build(args.build, origin, args.source)
        if args.mode == "manifest":
            print(json.dumps(current, indent=2))
            return 0
        if (
            args.expected_manifest_json is not None
            and args.expected_manifest_json != json.dumps(current, indent=2)
        ):
            raise ValueError("Build differs from the pre-upload manifest")
        previous_source, previous = (
            previous_assets(args.previous_manifest, origin)
            if args.previous_manifest
            else (None, {})
        )
        plan = verification_plan(current, previous)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")

    report = {
        "scope": "Public frontend byte comparison from this runner",
        "startedAt": datetime.now(timezone.utc).isoformat(),
        "current": current,
        "results": [],
    }
    if previous_source is not None:
        report["previous"] = {
            "source": previous_source,
            "assets": [asdict(asset) for asset in previous.values()],
        }
    deadline = time.monotonic() + RUN_SECONDS
    for expected in plan:
        result = {"path": expected.path, "matched": True}
        try:
            result["contentType"] = verify_response(origin, expected, deadline)
        except (OSError, ValueError) as error:
            result.update(matched=False, error=str(error))
        report["results"].append(result)
    print(json.dumps(report, indent=2))
    return 0 if all(row["matched"] for row in report["results"]) else 1


if __name__ == "__main__":
    sys.exit(main())
