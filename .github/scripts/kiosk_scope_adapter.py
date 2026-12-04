"""Read offline Git evidence and report advisory kiosk validation scope."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from kiosk_scope import VerifiedPullRequestDiff, classify_kiosk_pr
from scope_git import read_local_diff


@dataclass(frozen=True)
class KioskScopeResult:
    revision: str
    scope: Literal["full", "kiosk-only"]


def classify_kiosk_checkout(
    event_name: str, event_path: Path, tested: str, *, checkout: Path
) -> KioskScopeResult:
    """Classify one event at a clean local checkout of its tested revision.

    Checkout identity failures propagate. Other missing evidence gives full
    validation. Use the result only for the supplied event and revision.
    """
    diff = read_local_diff(event_name, event_path, tested, cwd=checkout)
    if diff is None or diff.head is None:
        return KioskScopeResult(tested, "full")

    evidence = VerifiedPullRequestDiff(
        diff.revision, diff.base, diff.head, diff.paths
    )
    scope = classify_kiosk_pr(event_name, diff.event, tested, evidence)
    return KioskScopeResult(tested, scope)
