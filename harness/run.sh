#!/usr/bin/env bash
# Builds Coagulate, starts the isolated lab, probes the Java reference server and Coagulate, and
# prints a JSON report per server. Then it runs the join test (join.sh; SKIP_JOIN=1 skips it), the
# differential harness self-tests and the differential scenarios (diff/; SKIP_DIFF=1 skips them).
# CLIENT_SMOKE=1 also runs the real vanilla client against both servers (vanilla_client/run.sh).
# The exit status is not zero if one probe or one join fails.
set -euo pipefail
export MISE_QUIET=1

harness="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$harness")"
export PYTHONPATH="$repo${PYTHONPATH:+:$PYTHONPATH}"
version="26.4.1"
export COAGULATE_JAR_DIR="${COAGULATE_CACHE:-$HOME/.cache/coagulate}/jars/$version"

python3 "$repo/tools/vanilla/fetch-jar.py" "$version"

export PATH="$HOME/.local/share/coagulate/bin:$HOME/.blood/bin:$PATH"
mkdir -p "$harness/coagulate/bin"
# SKIP_BUILD=1 keeps the last binary, for example while the shared workspace does not compile.
if [[ "${SKIP_BUILD:-0}" == "1" && -x "$harness/coagulate/bin/coagulate" ]]; then
  echo "using the existing Coagulate binary (SKIP_BUILD=1)"
else
  (cd "$repo" && blood build coagulate.main -o "$harness/coagulate/bin/coagulate")
fi

mkdir -p "$harness/.secrets"
chmod 700 "$harness/.secrets"
if [[ ! -s "$harness/.secrets/rcon_password" ]]; then
  python3 -c 'import secrets; print(secrets.token_urlsafe(32), end="")' > "$harness/.secrets/rcon_password"
  chmod 644 "$harness/.secrets/rcon_password"
fi

# Both servers get the same server.properties: vanilla's defaults plus the profile's few changes.
export LAB_PROFILE="${LAB_PROFILE:-default}"
export COAGULATE_LAB_CONFIG="$(python3 -m harness.config.render "$LAB_PROFILE")"
echo "lab profile: $LAB_PROFILE ($COAGULATE_LAB_CONFIG/server.properties)"

cd "$harness"
cleanup() {
  if [[ "${KEEP_LAB:-0}" != "1" ]]; then
    docker compose --profile '*' down -v
  fi
}
trap cleanup EXIT

docker compose build coagulate
docker compose up -d --wait java-ref coagulate
status=0
docker compose run --rm probe --expect-version "$version" --expect-protocol 779 java-ref coagulate || status=$?
docker compose run --rm --entrypoint python probe -m harness.probe.edges --rcon-password-file /run/secrets/rcon_password coagulate || status=$?
if [[ "${SKIP_JOIN:-0}" != "1" ]]; then
  JOIN_LAB_READY=1 "$harness/join.sh" || status=$?
fi
if [[ "${SKIP_DIFF:-0}" != "1" ]]; then
  PYTHONDONTWRITEBYTECODE=1 python3 -m harness.diff.test_rules || status=$?
  PYTHONDONTWRITEBYTECODE=1 python3 -m harness.diff.orchestrate || status=$?
fi
# The real vanilla client runs in its own compose project with one server at a time; stop this lab
# first so that both do not hold memory at the same time.
if [[ "${CLIENT_SMOKE:-0}" == "1" ]]; then
  docker compose --profile '*' down -v
  LAB_PROFILE="$LAB_PROFILE" "$harness/vanilla_client/run.sh" || status=$?
fi
exit "$status"
