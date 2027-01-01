#!/usr/bin/env bash
# Keep each test in a fresh container, pinned to the same local build.
set -euo pipefail
source scripts/parallel.sh
image="$(docker image inspect --format '{{.Id}}' orca-ade-validate:local)"
smoke=/opt/orca-ha/scripts/smoke_serve.sh
fixture=()

run_fixture() {
  # Bound each test inside its container so timeout also stops its children.
  docker run --rm -i --platform "$PLATFORM" "${fixture[@]}" --entrypoint timeout "$image" -k 10s "$@"
}

# At most two servers and one CLI install share a runner. Balance the longer
# browser test against the pinned client without sharing any app state.
check_image() {
  local check="$1"
  SECONDS=0
  echo "Starting $check"
  case "$check" in
    pairing)
      run_fixture 8m bash "$smoke"
      if [[ $GITHUB_EVENT_NAME == pull_request ]]; then
        run_fixture 10m python3 -I - < tests/smoke_pinned.py
      fi ;;
    no-pairing)
      run_fixture 8m bash "$smoke" --no-pairing
      if [[ $GITHUB_EVENT_NAME == pull_request ]]; then
        run_fixture 8m bash "$smoke" --browser-ci
      fi ;;
    agents) run_fixture 20m bash -s < scripts/smoke_agents.sh ;;
    *) exit 1 ;;
  esac
  echo "Passed $check in ${SECONDS}s"
}

docker run --rm -i --network none --platform "$PLATFORM" --entrypoint timeout "$image" -k 10s 2m bash -s \
  < scripts/smoke_npm_policy.sh
checks=(pairing no-pairing)
if [[ $PLATFORM == linux/amd64 ]]; then checks+=(agents); fi
run_parallel check_image "${checks[@]}"

# Exercise the first self-updating release on PRs against the older catalog.
# Never edit the checked-out pins or share writable files with the containers.
if [[ $GITHUB_EVENT_NAME == pull_request && $(jq -er .version orca_ade/orca-checksums.json) == 1.4.328 ]]; then
  fixture=(-e ORCA_DEFAULT_VERSION=1.4.329 -v "$PWD/tests/orca-1.4.329.json:/orca-checksums.json:ro")
  run_parallel check_image pairing no-pairing
fi
