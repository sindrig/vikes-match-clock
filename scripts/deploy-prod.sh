#!/usr/bin/env bash
#
# Manual production deploy for the clock frontend.
# Use when GitHub Actions is unavailable.
#
# Prerequisites:
#   - AWS CLI configured with production access (eu-west-1)
#   - Terraform installed
#   - pnpm installed
#   - Firebase CLI installed and logged in (`firebase login`)
#   - Linux with Python 3.10+, GNU timeout and curl with HTTPS support
#
# Usage:
#   ./scripts/deploy-prod.sh            # full deploy from master
#   ./scripts/deploy-prod.sh --skip-checks  # skip branch/clean checks (dangerous)

set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLOCK_DIR="$REPO_ROOT/clock"
INFRA_DIR="$REPO_ROOT/infra/prod"
BUILD_DIR="$CLOCK_DIR/build"

SKIP_CHECKS=false
if [[ "${1:-}" == "--skip-checks" ]]; then
  SKIP_CHECKS=true
fi

FIREBASE_PROJECT="vikes-match-clock-firebase"
STADIUM_PREFIXES=(vikinni vikuti safamyriuti hasteinsvollur kopavogsvollur krvollur meistaravellir)

log()   { echo -e "${GREEN}[deploy]${NC} $*"; }
warn()  { echo -e "${YELLOW}[deploy]${NC} $*"; }
error() { echo -e "${RED}[deploy]${NC} $*" >&2; }
die()   { error "$@"; exit 1; }

# ── Pre-flight checks ────────────────────────────────────────────────

log "Pre-flight checks..."

command -v aws       >/dev/null 2>&1 || die "aws CLI not found"
command -v terraform >/dev/null 2>&1 || die "terraform not found"
command -v pnpm      >/dev/null 2>&1 || die "pnpm not found"
command -v firebase  >/dev/null 2>&1 || die "firebase CLI not found"
command -v python3   >/dev/null 2>&1 || die "python3 not found (3.10+ required)"
command -v timeout   >/dev/null 2>&1 || die "GNU timeout not found"
command -v curl      >/dev/null 2>&1 || die "curl not found"

if [[ "$SKIP_CHECKS" == false ]]; then
  CURRENT_BRANCH="$(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD)"
  if [[ "$CURRENT_BRANCH" != "master" ]]; then
    die "Must be on master branch (currently on '$CURRENT_BRANCH'). Use --skip-checks to override."
  fi

  if ! git -C "$REPO_ROOT" diff --quiet || ! git -C "$REPO_ROOT" diff --cached --quiet; then
    die "Working tree is dirty. Commit or stash changes first. Use --skip-checks to override."
  fi

  log "Pulling latest master..."
  git -C "$REPO_ROOT" pull --ff-only origin master
else
  warn "Skipping branch and clean-tree checks (--skip-checks)"
fi

# ── Build ─────────────────────────────────────────────────────────────

log "Installing dependencies..."
(cd "$CLOCK_DIR" && pnpm install)

log "Building clock frontend..."
(cd "$CLOCK_DIR" && pnpm build)

if [[ ! -d "$BUILD_DIR" ]] || [[ ! -f "$BUILD_DIR/index.html" ]]; then
  die "Build failed — $BUILD_DIR/index.html not found"
fi

log "Build complete: $BUILD_DIR"

source "$REPO_ROOT/scripts/frontend-root-publication.sh"

log "Checking the production root build inventory..."
RELEASE_FILES="$(root_release_files "$REPO_ROOT/scripts" "$BUILD_DIR")" \
  || die "Could not admit the production build for publication"

# Pin the entry and its direct assets before the first upload. HEAD alone
# doesn't identify the bytes of a local build, especially with --skip-checks.
SOURCE="manual/$(git -C "$REPO_ROOT" rev-parse --verify HEAD)/skip-checks=$SKIP_CHECKS"
VERIFIER="$REPO_ROOT/scripts/verify_frontend_release.py"
TARGET=(--environment production --build "$BUILD_DIR" --source "$SOURCE")
MANIFEST="$(env -i PATH="$PATH" python3 -IB "$VERIFIER" manifest "${TARGET[@]}")"

# ── Terraform outputs ─────────────────────────────────────────────────

log "Fetching infrastructure details from Terraform..."
(cd "$INFRA_DIR" && terraform init -backend=true -input=false >/dev/null 2>&1)

FRONTEND_BUCKET="$(cd "$INFRA_DIR" && terraform output -raw frontend_bucket)"
CF_DISTRIBUTION_ID="$(cd "$INFRA_DIR" && terraform output -raw cloudfront_distribution_id)"

if [[ -z "$FRONTEND_BUCKET" ]] || [[ -z "$CF_DISTRIBUTION_ID" ]]; then
  die "Failed to get Terraform outputs (bucket='$FRONTEND_BUCKET', distribution='$CF_DISTRIBUTION_ID')"
fi

log "S3 bucket:       $FRONTEND_BUCKET"
log "CloudFront dist: $CF_DISTRIBUTION_ID"

# ── Deploy to S3 ──────────────────────────────────────────────────────

log "Uploading admitted release files to s3://$FRONTEND_BUCKET ..."
upload_root_release "$BUILD_DIR" "$FRONTEND_BUCKET" "$RELEASE_FILES"

log "S3 upload complete"

# ── CloudFront invalidation ──────────────────────────────────────────

log "Invalidating /index.html on CloudFront..."
INVALIDATION_ID="$(aws cloudfront create-invalidation \
  --distribution-id "$CF_DISTRIBUTION_ID" \
  --paths "/index.html" \
  --query 'Invalidation.Id' \
  --output text)"

log "Invalidation created: $INVALIDATION_ID"
log "Waiting up to 12 minutes for CloudFront invalidation to complete..."
timeout --kill-after=5s 12m aws cloudfront wait invalidation-completed \
  --distribution-id "$CF_DISTRIBUTION_ID" \
  --id "$INVALIDATION_ID"
log "Invalidation complete"

log "Checking published production bytes against the pre-upload manifest..."
env -i PATH="$PATH" timeout --signal=KILL 90s python3 -IB "$VERIFIER" verify \
  "${TARGET[@]}" --expected-manifest-json "$MANIFEST" \
  || die "Publication may be live. Verification failed; no screen refresh requested."

# ── Refresh stadium screens ──────────────────────────────────────────

log "Requesting stadium screen refresh..."
REFRESH_TOKEN="$(uuidgen 2>/dev/null || python3 -c 'import uuid; print(uuid.uuid4())')"

for prefix in "${STADIUM_PREFIXES[@]}"; do
  firebase -P "$FIREBASE_PROJECT" database:set \
    "/states/$prefix/controller/refreshToken" \
    -f -d "\"$REFRESH_TOKEN\"" >/dev/null 2>&1
  echo -n "."
done
echo ""
log "Refresh tokens written for all venues"

# ── Done ──────────────────────────────────────────────────────────────

log "Production deploy complete!"
log "  URL: https://klukka.irdn.is"
