#!/usr/bin/env bash
# Rehearse encryption locally when no offline recipient has been configured.
set -euo pipefail
umask 077
source_file="${1:?missing input}"
destination="${2:?missing encrypted output}"
if [[ -n "${RECIPIENT:-}" ]]; then
  [[ "$RECIPIENT" =~ ^age1[a-z0-9]+$ ]]
  recipients=(-r "$RECIPIENT")
  if [[ -n "${PATCH_RECIPIENT:-}" ]]; then
    [[ "$PATCH_RECIPIENT" =~ ^age1[a-z0-9]+$ ]]
    recipients+=(-r "$PATCH_RECIPIENT")
  fi
  age "${recipients[@]}" -o "$destination" "$source_file"
else
  work="$(mktemp -d)"
  trap 'rm -rf "$work"' EXIT
  age-keygen -o "$work/identity" 2>/dev/null
  age -r "$(age-keygen -y "$work/identity")" -o "$work/sample.age" "$source_file"
  age -d -i - "$work/sample.age" < "$work/identity" | cmp - "$source_file"
  echo "Temporary encryption check passed. Only review metadata will be retained."
fi
