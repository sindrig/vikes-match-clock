"""Acquire revision-bound, unfiltered tree diffs from a local checkout."""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LocalDiff:
    event: dict
    revision: str
    base: str
    head: str | None
    paths: bytes


def is_commit_sha(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"[a-f0-9]{40}", value) is not None
        and value != "0" * 40
    )


def git(*args, cwd=None):
    env = {
        **os.environ,
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_GRAFT_FILE": os.devnull,
        "GIT_NO_LAZY_FETCH": "1",
    }
    if cwd is not None:
        # An explicit checkout takes precedence over ambient repo selection.
        for key in (
            "GIT_COMMON_DIR",
            "GIT_DIR",
            "GIT_NAMESPACE",
            "GIT_WORK_TREE",
        ):
            env.pop(key, None)
    # Some Git versions advise against grafts even with an empty graft file.
    result = subprocess.run(
        [
            "git",
            "--no-replace-objects",
            "-c",
            "advice.graftFileDeprecated=false",
            *args,
        ],
        cwd=cwd,
        env=env,
        capture_output=True,
        check=True,
    )
    if result.stderr:
        raise ValueError("Git reported a diagnostic")
    return result.stdout


def event_revisions(event_name, event, tested, *, cwd):
    if event_name == "pull_request":
        base = event["pull_request"]["base"]["sha"]
        head = event["pull_request"]["head"]["sha"]
        if not is_commit_sha(base) or not is_commit_sha(head):
            raise ValueError("invalid pull request revisions")
        merge = git("rev-list", "--parents", "-n", "1", tested, cwd=cwd)
        if merge.split() != [tested.encode(), base.encode(), head.encode()]:
            raise ValueError("tested merge parents disagree with the event")
        return base, head

    if event["ref"] != "refs/heads/master" or event["after"] != tested:
        raise ValueError("unsupported push revision")
    base = event["before"]
    if not is_commit_sha(base):
        raise ValueError("missing or invalid push baseline")
    if git("rev-parse", "--verify", f"{base}^{{commit}}", cwd=cwd) != (
        base.encode() + b"\n"
    ):
        raise ValueError("push baseline is not a commit")
    return base, None


def split_diff_paths(diff: bytes) -> list[bytes]:
    if not diff:
        return []
    if not diff.endswith(b"\0"):
        raise ValueError("incomplete NUL-delimited diff")
    paths = diff[:-1].split(b"\0")
    if any(
        component in (b"", b".", b"..")
        for path in paths
        for component in path.split(b"/")
    ):
        raise ValueError("malformed repository-relative path")
    return paths


def read_local_diff(
    event_name: str,
    event_path: Path,
    tested: str,
    *,
    cwd: Path | None = None,
    allow_push: bool = False,
) -> LocalDiff | None:
    """Return evidence on a clean checkout at tested, or None if unavailable.

    Checkout identity is required even when the event is ineligible. Read the
    event once so policy can use the same payload that supplied the baseline.
    """
    if not is_commit_sha(tested) or git(
        "rev-parse", "--verify", "HEAD", cwd=cwd
    ) != tested.encode() + b"\n":
        raise ValueError("Checkout HEAD does not match GITHUB_SHA")

    if event_name != "pull_request" and not (
        allow_push and event_name == "push"
    ):
        return None

    try:
        event = json.loads(event_path.read_bytes())
        base, head = event_revisions(event_name, event, tested, cwd=cwd)
        diff = git(
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-renames",
            "--no-relative",
            "--ignore-submodules=none",
            "--name-only",
            "-z",
            base,
            tested,
            "--",
            cwd=cwd,
        )
        split_diff_paths(diff)
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        subprocess.CalledProcessError,
    ):
        return None
    return LocalDiff(event, tested, base, head, diff)
