#!/usr/bin/env bash
# Run from infra/staging or infra/prod. Never upload or log the JSON plan.
set -euo pipefail
target=${PWD##*/}
[[ $target == staging || $target == prod ]]
umask 077
plan_dir=$(mktemp -d)
trap 'rm -rf -- "$plan_dir"' EXIT
terraform init -backend=true -input=false -lockfile=readonly
terraform plan -input=false -out="$plan_dir/plan"
decision=$(terraform show -json "$plan_dir/plan" | python3 -IB ../../scripts/frontend_terraform_plan.py "$target")
case "$decision" in
  apply) terraform apply -input=false "$plan_dir/plan" ;;
  preserve-live-log-policy)
    echo '::warning::Only pending change removes the SSE-C block on the log bucket. Leaving live settings and Terraform state unchanged.'
    echo 'Frontend publication used existing outputs. Log-bucket encryption reconciliation remains outstanding.' >> "$GITHUB_STEP_SUMMARY"
    ;;
  *) exit 1 ;;
esac
