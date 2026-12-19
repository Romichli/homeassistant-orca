#!/usr/bin/env bash
# Only a verified, publicly downloadable version may enter the app catalog.
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"
branch="${CANDIDATE_BRANCH:-$GITHUB_REF_NAME}"
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "refs/tags/v$version^{commit}")" = "$candidate"
git fetch origin main
git merge-base --is-ancestor origin/main "$candidate"
if [[ "$(git rev-parse origin/main)" != "$candidate" ]]; then
  refs=("$candidate:refs/heads/main")
  if [[ "$branch" == orca-ci/* ]]; then
    test "$(git rev-parse "refs/remotes/origin/$branch")" = "$candidate"
    refs+=(":refs/heads/$branch")
  fi
  git push --atomic origin "${refs[@]}"
fi
gh release edit "v$version" --prerelease=false --latest
