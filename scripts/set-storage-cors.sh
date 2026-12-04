#!/usr/bin/env bash
#
# Set CORS on one Firebase Storage bucket so the web perimeter renderer can
# fetch media with fetch() into Cache Storage. The perimeter media loader uses
# fetch(), which the browser blocks without Access-Control-Allow-Origin, while
# <img> tags elsewhere in the app work without it.
#
# Prerequisites:
#   - Google Cloud CLI authenticated for the selected Firebase project
#     (`gcloud auth login`, project permission storage.buckets.update)
#
# Usage:
#   ./scripts/set-storage-cors.sh staging    # staging only
#   ./scripts/set-storage-cors.sh prod       # prod only

set -euo pipefail

GREEN='\033[0;32m'
NC='\033[0m'

usage() {
  printf 'Usage: %s <staging|prod>\n' "$0" >&2
  exit 1
}

[[ $# -eq 1 ]] || usage
target="$1"
case "$target" in
  staging)
    bucket="gs://vikes-match-clock-staging.appspot.com"
    origin="https://staging-klukka.irdn.is"
    ;;
  prod)
    bucket="gs://vikes-match-clock-firebase.appspot.com"
    origin="https://klukka.irdn.is"
    ;;
  *) usage ;;
esac

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CORS_FILE="$REPO_ROOT/scripts/storage-cors.json"

command -v gcloud >/dev/null 2>&1 || { echo "gcloud CLI not found" >&2; exit 1; }

echo -e "${GREEN}[cors]${NC} Applying CORS to ${bucket} (${target})"
gcloud storage buckets update "$bucket" --cors-file="$CORS_FILE"

echo -e "${GREEN}[cors]${NC} Done. Verify with:"
printf "  gcloud storage buckets describe '%s'\n" "$bucket"
printf '  Compare the bucket CORS policy with scripts/storage-cors.json and check for %s.\n' "$origin"
