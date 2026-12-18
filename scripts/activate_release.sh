#!/usr/bin/env bash
# Only a verified, publicly downloadable version may enter the app catalog.
set -euo pipefail
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "refs/tags/v$version^{commit}")" = "$GITHUB_SHA"
git fetch origin main
git merge-base --is-ancestor origin/main HEAD
if [[ "$(git rev-parse origin/main)" != "$GITHUB_SHA" ]]; then
  refs=(HEAD:refs/heads/main)
  if [[ "$GITHUB_REF_NAME" == orca-ci/* ]]; then
    test "$(git rev-parse "refs/remotes/origin/$GITHUB_REF_NAME")" = "$GITHUB_SHA"
    refs+=(":refs/heads/$GITHUB_REF_NAME")
  fi
  git push --atomic origin "${refs[@]}"
fi
gh release edit "v$version" --prerelease=false --latest
