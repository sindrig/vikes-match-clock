"""Compare saved Firebase Storage release and ruleset records offline."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

# These are the same explicit destinations as set-storage-cors.sh.
TARGETS = {
    "staging": (
        "vikes-match-clock-staging",
        "vikes-match-clock-staging.appspot.com",
    ),
    "prod": (
        "vikes-match-clock-firebase",
        "vikes-match-clock-firebase.appspot.com",
    ),
}
SOURCE_FILE = "storage.rules"
MAX_BYTES = 1024 * 1024


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def reject_constant(_):
    raise ValueError("Invalid JSON constant")


def read_snapshot(path, label):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"{label} snapshot must be a regular file")
            raw = stream.read(MAX_BYTES + 1)
    except OSError:
        raise ValueError(f"Cannot read {label} snapshot") from None

    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError(
            f"{label} snapshot must contain 1 to {MAX_BYTES} bytes"
        )
    try:
        record = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        raise ValueError(f"{label} snapshot contains invalid JSON") from None
    if not isinstance(record, dict):
        raise ValueError(f"{label} snapshot must contain one JSON object")
    return record, hashlib.sha256(raw).hexdigest()


def local_git(checkout, *args):
    # Pin repository selection and prevent network access in partial clones.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_")
    }
    env.update(GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1")
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", checkout, *args],
            check=True,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError(
            "Cannot read the selected checkout using local Git"
        ) from None


def tracked_source(checkout, revision):
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected the full validated Git commit SHA")
    try:
        root = checkout.resolve(strict=True)
    except (OSError, RuntimeError):
        raise ValueError("Cannot resolve the selected checkout") from None
    selection = local_git(root, "rev-parse", "--show-toplevel", "HEAD")
    expected_selection = os.fsencode(root) + b"\n" + revision.encode() + b"\n"
    if selection != expected_selection:
        raise ValueError("Expected a checkout root at the validated commit")

    entry = local_git(root, "ls-tree", revision, "--", SOURCE_FILE)
    match = re.fullmatch(
        rb"100(?:644|755) blob ([0-9a-f]{40})\tstorage\.rules\n", entry
    )
    if match is None:
        raise ValueError("Expected a regular tracked storage.rules")
    blob = match[1].decode("ascii")
    size = int(local_git(root, "cat-file", "-s", blob))
    if not 0 < size <= MAX_BYTES:
        raise ValueError(
            f"Tracked storage.rules must contain 1 to {MAX_BYTES} bytes"
        )
    return local_git(root, "cat-file", "blob", blob)


def ruleset_source(ruleset):
    source = ruleset.get("source")
    files = source.get("files") if isinstance(source, dict) else None
    if not isinstance(files, list) or len(files) != 1:
        raise ValueError("Ruleset source must contain exactly one file")
    file = files[0]
    if not isinstance(file, dict) or file.get("name") != SOURCE_FILE:
        raise ValueError("Ruleset source file must be named storage.rules")
    content = file.get("content")
    if not isinstance(content, str):
        raise ValueError("Ruleset source must contain text")
    try:
        return content.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Ruleset source must be valid Unicode text") from None


def verify(target, checkout, revision, release_path, ruleset_path):
    project, bucket = TARGETS[target]
    release_name = f"projects/{project}/releases/firebase.storage/{bucket}"
    release, release_hash = read_snapshot(release_path, "Release")
    if release.get("name") != release_name:
        raise ValueError("Release name does not match the selected target")
    pointer = release.get("rulesetName")
    if not isinstance(pointer, str) or not re.fullmatch(
        rf"projects/{project}/rulesets/[A-Za-z0-9_-]{{1,128}}", pointer
    ):
        raise ValueError("Expected a release pointer in the selected project")

    ruleset, ruleset_hash = read_snapshot(ruleset_path, "Ruleset")
    if ruleset.get("name") != pointer:
        raise ValueError("Ruleset name does not match the release pointer")
    observed = ruleset_source(ruleset)
    expected = tracked_source(checkout, revision)
    if observed != expected:
        raise ValueError(
            "Ruleset source bytes differ from tracked storage.rules"
        )

    return {
        "status": "saved-records-match",
        "target": target,
        "revision": revision,
        "release": release_name,
        "ruleset": pointer,
        "releaseSnapshotSha256": release_hash,
        "rulesetSnapshotSha256": ruleset_hash,
        "storageRulesSha256": hashlib.sha256(expected).hexdigest(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--ruleset", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = verify(
            args.target,
            args.checkout,
            args.revision,
            args.release,
            args.ruleset,
        )
    except ValueError as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
