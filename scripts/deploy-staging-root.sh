#!/usr/bin/env bash
# Publish an existing root clock/build using approved staging AWS access.

set -euo pipefail

if (( $# != 0 )); then
  echo "Usage: scripts/deploy-staging-root.sh (uses clock/build and staging environment variables)" >&2
  exit 1
fi

: "${STAGING_BUCKET:?Ask the infrastructure maintainer for staging bucket metadata.}"
: "${CLOUDFRONT_DISTRIBUTION_ID:?Ask the infrastructure maintainer for staging distribution metadata.}"
if [[ ! "$STAGING_BUCKET" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]]; then
  echo "STAGING_BUCKET must be a bare S3 bucket name." >&2
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="$REPO_ROOT/clock/build"
source "$REPO_ROOT/scripts/frontend-root-publication.sh"

echo "Checking the staging root build inventory..."
if ! RELEASE_FILES="$(root_release_files "$REPO_ROOT/scripts" "$BUILD_DIR")"; then
  echo "Could not admit the staging build for root publication." >&2
  exit 1
fi

echo "Uploading admitted release files to s3://$STAGING_BUCKET ..."
upload_root_release "$BUILD_DIR" "$STAGING_BUCKET" "$RELEASE_FILES"

INVALIDATION_ID="$(aws cloudfront create-invalidation \
  --distribution-id "$CLOUDFRONT_DISTRIBUTION_ID" \
  --paths "/index.html" \
  --query 'Invalidation.Id' --output text)"
echo "Invalidation ID: $INVALIDATION_ID"
aws cloudfront wait invalidation-completed \
  --distribution-id "$CLOUDFRONT_DISTRIBUTION_ID" \
  --id "$INVALIDATION_ID"
echo "Invalidation complete"
