#!/usr/bin/env bash
set -euo pipefail

# setup-java's cache label and the runtime's reported version are separate
# evidence. Print both before testing so even a failed check is diagnosable.
printf 'JDK path: %s\n' "${JAVA_HOME:?}"
grep -E '^(IMPLEMENTOR|JAVA_VERSION|JAVA_RUNTIME_VERSION|FULL_VERSION)=' "$JAVA_HOME/release"
"$JAVA_HOME/bin/java" -version
settings=$("$JAVA_HOME/bin/java" -XshowSettings:properties -version 2>&1)
runtime=$(awk '$1 == "java.runtime.version" && $2 == "=" {print $3}' <<< "$settings")
printf 'Observed java.runtime.version: <%s>\n' "$runtime"
# setup-java labels this four-component release as 21.0.13+2 in its cache.
[[ "$runtime" == '21.0.13.1+2-LTS' ]] || {
  echo 'Expected Temurin runtime build 21.0.13.1+2-LTS' >&2
  exit 1
}
