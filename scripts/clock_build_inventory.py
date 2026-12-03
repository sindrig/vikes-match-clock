"""Record or check a Clock release-tree digest in CI."""

import argparse
import re
from pathlib import Path

from inventory_frontend_release import inventory_build


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--build", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--print-sha256", action="store_true")
    mode.add_argument("--expect-sha256")
    args = parser.parse_args()

    expected = args.expect_sha256
    if expected is not None and not re.fullmatch(r"[0-9a-f]{64}", expected):
        parser.error("Expected a lowercase Clock build inventory SHA-256")
    try:
        actual = inventory_build(args.build)["inventorySha256"]
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(2, f"Could not inventory Clock build: {error}\n")

    if args.print_sha256:
        print(actual)
    elif actual != expected:
        parser.exit(
            1,
            f"Clock build tree digest mismatch: expected {expected}, "
            f"computed {actual}\n",
        )


if __name__ == "__main__":
    main()
