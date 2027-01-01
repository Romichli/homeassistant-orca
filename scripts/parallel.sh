#!/usr/bin/env bash
# Call as a standalone command under set -e so failures inside workers propagate.
# Each fixed argument gets its own subshell. Always reap every child, even on failure.
run_parallel() {
  local worker=$1 item pid status=0
  local -a pids=()
  shift
  for item in "$@"; do
    "$worker" "$item" &
    pids+=("$!")
  done
  for pid in "${pids[@]}"; do
    if ! wait "$pid"; then
      echo "$worker failed for $1" >&2
      status=1
    fi
    shift
  done
  return "$status"
}
