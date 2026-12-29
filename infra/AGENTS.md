# Infrastructure

Terraform-managed AWS infrastructure with modular design and OIDC-based GitHub Actions authentication.

## Prerequisites and navigation

The root [`.terraform-version`](../.terraform-version) selects Terraform **1.6.1**.
Use Docker for the Lambda module's Python 3.12 packaging and an approved AWS
CLI/SDK session for remote state and operator work. No checkout task implicitly
logs in or provisions infrastructure. Read the
[environment contract](../docs/environment.md#manual-aws-staging-operations)
before access/deployment work; Firebase authentication is separate from AWS OIDC.

From the repository root, `terraform fmt -check -recursive infra` checks local
formatting. Init/validate/plan require their relevant providers/backend setup;
apply changes state and requires explicit scope. Do not apply to recover access.
The [task index](../docs/README.md#operations-and-platforms) links deployment and
platform ownership. Update this guide for stack/command changes, the environment
contract for loaders, and [API preparation](../docs/api-client-preparation.md)
when schema-generation procedures change.

## Directory Structure

```
infra/
├── access/           # OIDC provider + IAM roles for GitHub Actions
├── devpod-creds/     # Legacy/specialized IAM key + remote Devpod provisioning
├── modules/
│   └── web/          # Reusable module for frontend + API stack
├── prod/             # Production environment
└── staging/          # Staging environment
```

## Terraform States

| State        | S3 Key                                             | Purpose                                    |
| ------------ | -------------------------------------------------- | ------------------------------------------ |
| access       | `vikes-match-clock/access/terraform.tfstate`       | GitHub OIDC provider, IAM roles            |
| devpod-creds | `vikes-match-clock/devpod-creds/terraform.tfstate` | IAM user + creds for devpod staging deploy |
| prod         | `vikes-match-clock/terraform.tfstate`              | Production infrastructure                  |
| staging      | `vikes-match-clock/staging/terraform.tfstate`      | Staging infrastructure                     |

All states use the `vikes-misc-tf-state` S3 bucket in `eu-west-1`.

## OIDC Authentication

GitHub Actions AWS deployment jobs authenticate via OIDC without static AWS
keys in those jobs. This claim is specific to CI: local operators use separately
approved AWS credentials, and the legacy `devpod-creds` stack creates a static
IAM access key. Firebase deployment authentication is separate.

In [Clock CI](../.github/workflows/build.yml), each frontend job holds its
environment lock through upload, database rules and a public byte check against
the downloaded build. A failed or timed-out check of `/`, `/index.html` or a
direct hashed JS/CSS reference stops the production refresh writes or staging
URL comment. Publication and rules may already be live. Inspect the failing
step's report before recovery. A separate runner checks the published build,
browser and API after successful deployment. Neither check confirms every CDN
edge or whether stadium clients actually refreshed.

The separately authorized [manual production script](../scripts/deploy-prod.sh)
requires HTTPS curl and a Git checkout. It records the local entry and direct
asset hashes before upload. After the CloudFront waiter, it checks that the
local manifest still matches and compares those bytes with the public site
before requesting any refresh, even with `--skip-checks`. Keep the checkout
and build directory exclusive to the release. If verification fails, the
upload may already be live. Inspect the report and public responses before
recovery; a completed invalidation alone is insufficient.

| Role                    | Assumable By                                      | Purpose                |
| ----------------------- | ------------------------------------------------- | ---------------------- |
| `github-master-deploy`  | `sindrig/vikes-match-clock:ref:refs/heads/master` | Production deployments |
| `github-staging-deploy` | `sindrig/vikes-match-clock:pull_request`          | Staging deployments    |

Both roles have:

- S3 read access to terraform state bucket (for `terraform output`)
- S3/CloudFront permissions for their respective environments (attached by web module)

## Recovering a Clock build without rebuilding

Clock CI requests seven days of `clock-build` retention for pushes to `master`
and one day for PRs, including staging. Retention starts at upload. Check the
artifact's actual `expires_at` and availability before relying on it.

1. Select a known-good **push to master** in [Build and deploy](../.github/workflows/build.yml).
   Confirm the production deploy and published checks succeeded for that
   revision and artifact. The **Validated Clock build** summary appears before
   deployment. On reruns, match the artifact ID in the production job rather
   than assuming the gate attempt produced the archive.
2. From a clean checkout of that revision, use a new, empty recovery directory
   outside the repository. Set `RUN_ID`, `REVISION`, `ARTIFACT_ID`, `ZIP_SHA256`
   and `INVENTORY_SHA256` from the summary and `RECOVERY` to the absolute
   directory path.
3. Check the metadata, download the original ZIP by ID, check its digest
   **before** unpacking, then verify the extracted files. Run from the
   repository root on Linux with Bash, GitHub CLI, jq and Python 3.12:

   ```bash
   (
     set -euo pipefail
     set -C
     [[ "$ARTIFACT_ID" =~ ^[1-9][0-9]*$ && "$RECOVERY" == /* ]]
     [[ "$ZIP_SHA256" =~ ^[0-9a-f]{64}$ && "$INVENTORY_SHA256" =~ ^[0-9a-f]{64}$ ]]
     test "$(git rev-parse HEAD)" = "${REVISION:?}"
     export RUN_ID REVISION ARTIFACT_ID ZIP_SHA256
     resource="repos/sindrig/vikes-match-clock/actions/artifacts/$ARTIFACT_ID"
     gh api "$resource" | jq -e '
       (.id | tostring) == env.ARTIFACT_ID and .name == "clock-build" and
       (.workflow_run.id | tostring) == env.RUN_ID and
       .workflow_run.head_branch == "master" and .workflow_run.head_sha == env.REVISION and
       .expired == false and .digest == ("sha256:" + env.ZIP_SHA256)'
     gh api "$resource/zip" > "$RECOVERY/clock.zip"
     (cd "$RECOVERY" && printf '%s  clock.zip\n' "$ZIP_SHA256" | sha256sum --check)
     mkdir "$RECOVERY/build"
     python3 -I -m zipfile -e "$RECOVERY/clock.zip" "$RECOVERY/build"
     python3 -B scripts/clock_build_inventory.py --build "$RECOVERY/build" --expect-sha256="$INVENTORY_SHA256"
   )
   ```

This recovers the frontend files locally. Publishing a rollback requires
separate authorization and compatibility checks against the current backend
and rules. `deploy-prod.sh` rebuilds the frontend.

## Web Module (`modules/web/`)

Reusable module that creates:

- CloudFront + S3 CDN for frontend
- API Gateway (HTTP) with custom domain
- Lambda functions: clock-api-v3
- ACM certificates
- Route53 records
- IAM deploy policy (attached to OIDC role)

### Variables

| Variable           | Description                                | Example                |
| ------------------ | ------------------------------------------ | ---------------------- |
| `stage`            | Environment name                           | `prod`, `staging`      |
| `frontend_domain`  | CloudFront domain                          | `klukka.irdn.is`       |
| `api_domain`       | API Gateway domain                         | `clock-api.irdn.is`    |
| `deploy_role_name` | IAM role name to attach deploy permissions | `github-master-deploy` |

### Outputs

| Output                       | Description                        |
| ---------------------------- | ---------------------------------- |
| `frontend_bucket`            | S3 bucket name for frontend assets |
| `cloudfront_distribution_id` | CloudFront distribution ID         |
| `api_endpoint`               | Full API URL                       |

## Applying Changes

CI uses a saved plan for frontend releases. If its only change would remove
the SSE-C block on the environment's existing access-log bucket, it reports
that drift and leaves the bucket and state unchanged. A mixed plan containing
that log encryption change stops release for infrastructure review. See
[`plan-frontend-infra.sh`](../scripts/plan-frontend-infra.sh).

These are infrastructure mutation steps for an explicitly authorized operator,
not checkout/bootstrap or a response to missing credentials. For local AWS
loaders and access retrieval, see [the environment contract](../docs/environment.md#manual-aws-staging-operations).

Order matters due to dependencies:

```bash
# 1. Access (creates OIDC roles that prod/staging reference)
cd infra/access && terraform apply

# 2. Prod (references access outputs)
cd ../prod && terraform apply

# 3. Staging (references access outputs)
cd ../staging && terraform apply
```

### Legacy Devpod credential provisioning

`devpod-creds/main.tf` is retained for the existing specialized operator path.
It creates an IAM user/static key, writes `devpod-creds.txt` as a sensitive local
Bash file, then provisions it over SSH to the configured Devpod host/user/path.
Those fixed remote settings describe that installation, not a portable
worktree requirement. Use only with deliberate authorization for that host and
IAM/state changes, plus the necessary AWS and SSH access. Ask the infrastructure
maintainer for ordinary staging access; missing/expired credentials do not call
for applying this stack or the staging stack.

## State Migration (Historical)

The `prod/moves.tf` file contains `moved {}` blocks from the original flat structure migration. These ensured existing resources weren't destroyed when modularizing. Safe to keep for reference.

## Lambda Source Paths

Lambda functions are built from `clock-api/` directory. The module uses relative paths:

```hcl
source_path = "${path.module}/../../../clock-api/v3"
```

Lambdas are built in Docker (`build_in_docker = true`) for consistent Python dependencies.

## VPC Configuration

The `clock-api-v3` Lambda does NOT run in VPC (only calls external APIs: Analyticom, vedur.is, OpenWeatherMap). This is important to note as it simplifies networking and avoids VPC interface endpoint costs.
