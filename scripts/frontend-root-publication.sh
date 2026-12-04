#!/usr/bin/env bash
# Shared by the manual root deployment scripts. Callers select their targets.

root_release_files() {
  local scripts_dir="$1" build_dir="$2"

  # Inventory rejects line breaks in paths. Return the entire admitted list
  # before any upload, with the mutable entry ordered last.
  python3 -B -I - "$scripts_dir" "$build_dir" <<'PY'
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from inventory_frontend_release import ENTRY, inventory_build

try:
    inventory = inventory_build(Path(sys.argv[2]))
except (OSError, ValueError, RuntimeError) as error:
    sys.exit(str(error))

for file in inventory["files"]:
    if file["path"] != ENTRY:
        print(file["path"])
print(ENTRY)
PY
}

upload_root_release() {
  local build_dir="$1" bucket="$2" files="$3" path

  # Keep the path list separate from the AWS CLI's standard input.
  while IFS= read -r -u 3 path; do
    aws s3 cp "$build_dir/$path" "s3://$bucket/$path" \
      --no-follow-symlinks \
      --region eu-west-1 || return $?
  done 3<<< "$files"
}
