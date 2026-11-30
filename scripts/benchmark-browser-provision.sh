#!/usr/bin/env bash
set -euo pipefail

measure() {
  local label=$1
  shift
  local TIMEFORMAT="$label elapsed_seconds=%R"
  time "$@"
}

check_emulators() {
  local rules_url='http://127.0.0.1:9000/.settings/rules.json?ns=vikes-match-clock-test'
  local curl_args=(--silent --show-error --max-time 10)
  curl "${curl_args[@]}" --fail --output /dev/null \
    'http://127.0.0.1:9099/emulator/v1/projects/vikes-match-clock-test/config'
  # The app uses this namespace rather than the CLI's default RTDB namespace.
  curl "${curl_args[@]}" --fail --output /dev/null --request PUT \
    -H 'Authorization: Bearer owner' -H 'Content-Type: application/json' \
    --data-binary @firebase-rules.json "$rules_url"
  curl "${curl_args[@]}" --fail -H 'Authorization: Bearer owner' "$rules_url" |
    node -e 'require("node:assert/strict").deepEqual(
      JSON.parse(require("node:fs").readFileSync(0, "utf8")),
      require("./firebase-rules.json"),
    )'
  local storage_status functions_status
  storage_status=$(curl "${curl_args[@]}" --output /dev/null --write-out '%{http_code}' \
    'http://127.0.0.1:9199/v0/b/vikes-match-clock-test.appspot.com/o')
  functions_status=$(curl --silent --show-error --max-time 60 \
    --output "$VIKES_BENCH_DIR/callable.json" --write-out '%{http_code}' \
    -H 'Content-Type: application/json' --data '{"data":{}}' \
    'http://127.0.0.1:5001/vikes-match-clock-test/us-central1/listUsers')
  echo "Storage HTTP $storage_status, Functions HTTP $functions_status"
  test "$storage_status" = 403
  test "$functions_status" = 401
  node -e 'require("node:assert/strict").equal(
    require(process.argv[1]).error.status, "UNAUTHENTICATED",
  )' "$VIKES_BENCH_DIR/callable.json"
}

check_browser() (
  cd clock
  test "$(pnpm exec playwright --version)" = 'Version 1.57.0'
  node --input-type=module <<'NODE'
import { chromium } from "@playwright/test";

import { probeBrowser } from "../scripts/benchmark-browser-render-probe.mjs";

await probeBrowser(chromium);
NODE
)

run_assertions() (
  measure "Emulator readiness and namespace rules" check_emulators
  local rules_status=0 e2e_status=0
  bash scripts/benchmark-browser-provision.sh _rules || rules_status=$?
  bash scripts/benchmark-browser-provision.sh _e2e || e2e_status=$?
  printf "Rules exit=%s, Playwright exit=%s\n" "$rules_status" "$e2e_status"
  (( rules_status == 0 && e2e_status == 0 ))
)

run_rules() (
  cd functions
  export RUN_RULES_TESTS=true
  measure "Firebase rules suites" npm exec -- vitest run --maxWorkers=1 --no-file-parallelism \
    src/__tests__/audit-rules.test.ts \
    src/__tests__/perimeter-overlay-rules.test.ts \
    src/__tests__/scorer-storage-rules.test.ts \
    src/__tests__/storage-rules.test.ts \
    --reporter="${PWD%/*}/scripts/benchmark-browser-vitest-reporter.mjs"
)

run_e2e() (
  cd clock
  export VITE_USE_EMULATOR=true PORT=4600
  setsid pnpm start --strictPort > "$VIKES_BENCH_DIR/vite.log" 2>&1 &
  vite_pid=$!
  trap 'kill -- "-$vite_pid" 2>/dev/null || true; wait "$vite_pid" || true' EXIT
  measure "SDK generation and Vite readiness" timeout 120 bash -c '
    until curl -fsS --max-time 2 http://localhost:4600/ > /dev/null 2>&1; do
      sleep 1
    done
  ' || { cat "$VIKES_BENCH_DIR/vite.log"; return 1; }
  local selection=()
  if [[ ${DIAGNOSE_SESSION:-false} == true ]]; then
    selection=(e2e/stale-session.spec.ts --retries=0)
  fi
  measure "Clock Playwright suite" timeout 10m pnpm e2e "${selection[@]}" \
    --reporter="${PWD%/*}/scripts/benchmark-browser-playwright-reporter.mjs"
)

# These modes are invoked by the runner wrapper below.
case "${1:-}" in
  _prepare)
    node --version
    npm --version
    java -version
    npm install --global --no-audit --no-fund pnpm@10.34.9 firebase-tools@15.34.2
    pnpm --version
    firebase --version
    measure "Clock dependency install" pnpm --dir clock install --frozen-lockfile \
      --store-dir "$VIKES_BENCH_DIR/pnpm-store"
    (cd functions && measure "Functions dependency install and build" bash -c 'npm ci && npm run build')
    (
      cd "$VIKES_BENCH_DIR"
      for service in database storage ui; do
        measure "Download Firebase $service binary" firebase "setup:emulators:$service"
      done
    )
    exit
    ;;
  _install)
    cd clock
    measure "Chromium and system deps install" pnpm exec playwright install --with-deps chromium
    exit
    ;;
  _probe)
    measure "Chromium, WebGL and font preflight" check_browser
    exit
    ;;
  _check)
    probe_status=0
    bash scripts/benchmark-browser-provision.sh _probe || probe_status=$?
    measure "Emulator lifecycle and assertions" firebase emulators:exec --non-interactive --ui \
      --only auth,database,storage,functions --project vikes-match-clock-test \
      'bash scripts/benchmark-browser-provision.sh _assertions'
    exit "$probe_status"
    ;;
  _assertions)
    run_assertions
    exit
    ;;
  _rules) run_rules; exit ;;
  _e2e) run_e2e; exit ;;
  first|warm|prepare|install|check|pull) ;;
  *) echo "Usage: $0 {first|warm}" >&2; exit 2 ;;
esac

cd "${GITHUB_WORKSPACE:?}"
bench_dir="${RUNNER_TEMP:?}/clock-browser-benchmark"
node_root=$(dirname "$(dirname "$(command -v node)")")
mkdir -p "$bench_dir/home"

uptime_ms() {
  local seconds hundredths
  IFS='. ' read -r seconds hundredths _ < /proc/uptime
  printf '%s\n' "$((10#$seconds * 1000 + 10#$hundredths * 10))"
}

write_timing() {
  local name=$1 started=$2 status=$3 ended
  ended=$(uptime_ms)
  printf '{"ms":%d,"exitCode":%d}\n' "$((ended - started))" "$status" \
    > "$bench_dir/evidence/$name.json"
  printf '%s elapsed_ms=%d exit=%d\n' "$name" "$((ended - started))" "$status"
}

timed_phase() {
  local name=$1 started status=0
  shift
  started=$(uptime_ms)
  "$@" || status=$?
  write_timing "$name" "$started" "$status"
  return "$status"
}

case "$1" in
  first)
    IFS=. read -r seconds hundredths < "$bench_dir/start"
    first_start=$((10#$seconds * 1000 + 10#$hundredths * 10))
    trap 'write_timing first "$first_start" "$?"' EXIT
    VIKES_BENCH_DIR="$bench_dir" node scripts/benchmark-browser-evidence.mjs stamp "$(git rev-parse HEAD)"

    case "${BENCHMARK_VARIANT:?}" in
      playwright-image)
        image_present=false
        if docker image inspect "$BENCHMARK_IMAGE" > /dev/null 2>&1; then
          image_present=true
          echo "::warning::Pinned image already present before the first pull"
        fi
        printf '{"exactImagePresent":%s,"layerCache":"unknown","osCache":"unknown"}\n' \
          "$image_present" > "$bench_dir/evidence/cache.json"
        timed_phase provision bash "$0" pull
        timed_phase prepare bash "$0" prepare
        ;;
      ubuntu-install)
        timed_phase prepare bash "$0" prepare
        if [[ -e $bench_dir/browsers ]]; then
          echo "Expected an empty browser cache before the first install" >&2
          exit 1
        fi
        printf '{"browserCache":"empty","aptCache":"unknown","osCache":"unknown"}\n' \
          > "$bench_dir/evidence/cache.json"
        timed_phase provision bash "$0" install
        ;;
      *) echo "Unknown benchmark variant: $BENCHMARK_VARIANT" >&2; exit 2 ;;
    esac

    timed_phase check bash "$0" check
    exit
    ;;
  warm)
    if [[ $BENCHMARK_VARIANT == ubuntu-install ]]; then
      test -d "$bench_dir/browsers/chromium-1200"
      timed_phase warm bash "$0" install
    else
      docker image inspect "$BENCHMARK_IMAGE" > /dev/null
      timed_phase warm bash "$0" pull
    fi
    exit
    ;;
  pull)
    docker pull --platform linux/amd64 "$BENCHMARK_IMAGE"
    docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}} {{json .RepoDigests}}' "$BENCHMARK_IMAGE"
    test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$BENCHMARK_IMAGE")" = linux/amd64
    exit
    ;;
esac

runtime_env() {
  local work=$1 node_dir=$2 jdk_dir=$3 browsers=$4
  runtime=(
    /usr/bin/env -i CI=true LANG=C.UTF-8 TZ=UTC
    "DIAGNOSE_SESSION=${DIAGNOSE_SESSION:-false}"
    "HOME=$work/home"
    "PATH=$work/bin:$node_dir/bin:$jdk_dir/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    "JAVA_HOME=$jdk_dir" "VIKES_BENCH_DIR=$work"
    "npm_config_userconfig=$work/npmrc" "npm_config_cache=$work/npm-cache"
    "npm_config_prefix=$work" "FIREBASE_EMULATORS_PATH=$work/emulators"
    "PLAYWRIGHT_BROWSERS_PATH=$browsers"
    bash scripts/benchmark-browser-provision.sh "_$phase"
  )
}

phase=$1
case "$BENCHMARK_VARIANT" in
  ubuntu-install)
    runtime_env "$bench_dir" "$node_root" "${JAVA_HOME:?}" "$bench_dir/browsers"
    if [[ $phase == check ]]; then
      # Give the test processes loopback and no route off the VM.
      exec sudo unshare --net -- bash -ec '
        ip link set lo up
        exec setpriv --reuid "$1" --regid "$2" --init-groups -- "${@:3}"
      ' _ "$(id -u)" "$(id -g)" "${runtime[@]}"
    fi
    exec "${runtime[@]}"
    ;;
  playwright-image)
    docker_network=bridge
    if [[ $phase == check ]]; then
      docker_network=none
    fi
    runtime_env /bench /opt/node22 /opt/java21 /ms-playwright
    exec docker run --rm --init --ipc=host --network "$docker_network" \
      --platform linux/amd64 --pull=never --user "$(id -u):$(id -g)" \
      -v "$PWD:/workspace" -v "$bench_dir:/bench" \
      -v "$node_root:/opt/node22:ro" -v "${JAVA_HOME:?}:/opt/java21:ro" \
      -w /workspace --entrypoint "${runtime[0]}" "${BENCHMARK_IMAGE:?}" "${runtime[@]:1}"
    ;;
  *) echo "Unknown benchmark variant: $BENCHMARK_VARIANT" >&2; exit 2 ;;
esac
