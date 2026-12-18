#!/usr/bin/env bash
set -euo pipefail

[[ "$BRANCH" =~ ^orca-ci/[0-9]+-[0-9]+$ ]] || exit 1
[[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+-1$ ]] || exit 1
notes="$(mktemp)"
trap 'rm -f "$notes"' EXIT
awk -v ver="$VER" '/^## /{if (found) exit; found=($2==ver); next} found' orca_ade/CHANGELOG.md > "$notes"
grep -q '^-' "$notes"
# A rerun may already have pushed the tag. Never move an existing tag.
if git rev-parse --verify -q "refs/tags/v$VER" >/dev/null; then
  test "$(git rev-parse "v$VER^{commit}")" = "$(git rev-parse HEAD)"
else
  git push --atomic origin HEAD:refs/heads/main "HEAD:refs/tags/v$VER" ":refs/heads/$BRANCH"
fi
if ! gh release view "v$VER" >/dev/null 2>&1; then
  gh release create "v$VER" --verify-tag --title "Orca ADE $VER" --notes-file "$notes"
fi
