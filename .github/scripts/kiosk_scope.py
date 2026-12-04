"""Classify ordinary PRs using the verified local tree diff from #265."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class VerifiedPullRequestDiff:
    """Diff from the event base to the checked-out merge of base and head.

    The caller verifies checkout identity, ordered merge parents and complete
    Git output with rename detection disabled before constructing this value.
    """

    revision: str
    base: str
    head: str
    paths: bytes


def classify_kiosk_pr(
    event_name: str,
    event: dict,
    tested: str,
    evidence: VerifiedPullRequestDiff | None,
) -> Literal["full", "kiosk-only"]:
    """Describe scope for this revision for validation planning."""
    if event_name != "pull_request" or evidence is None:
        return "full"

    try:
        if event["action"] not in ("opened", "synchronize", "reopened"):
            return "full"
        pr = event["pull_request"]
        if (tested, pr["base"]["sha"], pr["head"]["sha"]) != (
            evidence.revision,
            evidence.base,
            evidence.head,
        ):
            return "full"
        labels = pr["labels"]
        if not isinstance(labels, list):
            return "full"
        for label in labels:
            name = label["name"]
            if not isinstance(name, str):
                return "full"
            if name.strip().casefold() in ("", "sandbox-deploy"):
                return "full"
    except (KeyError, TypeError):
        return "full"

    diff = evidence.paths
    if not isinstance(diff, bytes) or not diff.endswith(b"\0"):
        return "full"
    for path in diff[:-1].split(b"\0"):
        components = path.split(b"/")
        if any(part in (b"", b".", b"..") for part in components):
            return "full"
        # Lockfiles require full validation independently of store cache scope.
        if components[-1].lower() == b"pnpm-lock.yaml":
            return "full"
        if not (
            path.startswith(b"kiosk/")
            or path == b".github/workflows/release.yml"
        ):
            return "full"
    return "kiosk-only"
