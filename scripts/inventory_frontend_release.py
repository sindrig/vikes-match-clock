"""Inventory every file in an already validated root Clock build offline."""

import argparse
import hashlib
import json
import os
import stat
import sys
import unicodedata
from pathlib import Path

from verify_frontend_release import MAX_HTML, EntryReferences

FORMAT = "clock-root-build-inventory-v1"
ENTRY = "index.html"
# Keep in sync with the release-owned root files copied from clock/public.
PUBLIC_FILES = {
    "android-chrome-192x192.png",
    "android-chrome-512x512.png",
    "apple-touch-icon.png",
    "browserconfig.xml",
    "favicon-16x16.png",
    "favicon-32x32.png",
    "favicon.ico",
    "favicon_package_v0.16.zip",
    "manifest.json",
    "mstile-150x150.png",
    "safari-pinned-tab.svg",
    "site.webmanifest",
}
CHUNK_BYTES = 1024 * 1024


def safe_name(name):
    return (
        name == unicodedata.normalize("NFC", name)
        and name == name.strip(" .")
        and all(
            char in " _-.'" or unicodedata.category(char)[0] in "LMN"
            for char in name
        )
    )


def file_state(info):
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def read_file(directory, name, path, info, references):
    if info.st_nlink != 1:
        raise ValueError(f"Hard-linked file in build: {path!r}")
    fd = os.open(
        name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory
    )
    with os.fdopen(fd, "rb") as stream:
        before = file_state(info)
        if before != file_state(os.fstat(fd)):
            raise ValueError(f"Build file changed before reading: {path!r}")
        if path == ENTRY:
            html = stream.read(MAX_HTML + 1)
            if not 0 < len(html) <= MAX_HTML:
                raise ValueError(f"Expected 1 to {MAX_HTML} bytes in {ENTRY}")
            references.feed(html.decode("utf-8"))
            references.close()
            chunks = (html,)
        else:
            chunks = iter(lambda: stream.read(CHUNK_BYTES), b"")

        size = 0
        digest = hashlib.sha256()
        for chunk in chunks:
            size += len(chunk)
            if size > info.st_size:
                raise ValueError(f"Build file grew while reading: {path!r}")
            digest.update(chunk)
        if size != info.st_size or before != file_state(os.fstat(fd)):
            raise ValueError(f"Build file changed while reading: {path!r}")
    return {"path": path, "bytes": size, "sha256": digest.hexdigest()}


def collect_files(directory, prefix, rows, references):
    before = file_state(os.fstat(directory))
    names = set()
    for name in os.listdir(directory):
        path = prefix + name
        folded = unicodedata.normalize("NFC", name.casefold())
        if not safe_name(name) or folded in names:
            raise ValueError(f"Unsafe or ambiguous build path: {path!r}")
        names.add(folded)

        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if stat.S_ISDIR(info.st_mode):
            if not prefix and name != "assets":
                raise ValueError(f"Unexpected root build directory: {path!r}")
            child = os.open(
                name,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=directory,
            )
            try:
                collect_files(child, path + "/", rows, references)
            finally:
                os.close(child)
        elif stat.S_ISREG(info.st_mode):
            if not prefix and name != ENTRY and name not in PUBLIC_FILES:
                raise ValueError(f"Unexpected root build file: {path!r}")
            rows[path] = read_file(directory, name, path, info, references)
        else:
            raise ValueError(f"Symlink or nonregular build entry: {path!r}")
    if before != file_state(os.fstat(directory)):
        raise ValueError(f"Build directory changed while reading: {prefix!r}")


def inventory_build(build):
    root = build.absolute()
    if root != root.resolve(strict=True):
        raise ValueError("Build path must use no symlinks or parent traversal")

    rows = {}
    references = EntryReferences()
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        collect_files(directory, "", rows, references)
    finally:
        os.close(directory)

    if ENTRY not in rows:
        raise ValueError(f"Build is missing {ENTRY}")
    if not references.has_module:
        raise ValueError("Entry HTML needs a local hashed module script")
    for reference in sorted(references.assets):
        path = reference[1:]
        if path not in rows or not rows[path]["bytes"]:
            raise ValueError(f"Missing or empty entry asset: {path!r}")

    payload = {
        "format": FORMAT,
        "files": [rows[path] for path in sorted(rows)],
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    inventory_sha256 = hashlib.sha256(canonical.encode("ascii")).hexdigest()
    return {**payload, "inventorySha256": inventory_sha256}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        inventory = inventory_build(args.build)
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(inventory, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
