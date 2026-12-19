#!/usr/bin/env bash
# Only a verified, publicly downloadable version may enter the app catalog.
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"
branch="${CANDIDATE_BRANCH:-$GITHUB_REF_NAME}"
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
[[ "$branch" == "release-candidate/$version" || "$branch" =~ ^"orca-ci/$version/$REVIEW_RUN-"[1-9][0-9]*$ ]]
ref="refs/heads/$branch"
tag="refs/tags/v$version"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "$tag^{commit}")" = "$candidate"
git fetch origin main
git merge-base --is-ancestor origin/main "$candidate"
if [[ "$(git rev-parse origin/main)" != "$candidate" ]]; then
  test "$(git ls-remote --refs origin "$ref")" = "$candidate"$'\t'"$ref"
  git push origin "$candidate:refs/heads/main"
fi
gh release edit "v$version" --prerelease=false --latest

# A retry may find the branch already gone. Recheck the published refs and
# make deletion conditional on the branch still pointing at the reviewed SHA.
if ! refs=$(git ls-remote --refs origin refs/heads/main "$tag" "$ref"); then
  echo "::warning::Could not check published refs. Review $branch manually."
elif ! grep -Fqx "$candidate"$'\t'"refs/heads/main" <<< "$refs" ||
     ! grep -Fqx "$candidate"$'\t'"$tag" <<< "$refs"; then
  echo "::warning::Check main and $tag before cleaning up $branch."
elif grep -Fq $'\t'"$ref" <<< "$refs" &&
     ! git push --force-with-lease="$ref:$candidate" origin ":$ref"; then
  echo "::warning::Release is stable. Could not safely delete $branch. Check its tip and permissions."
fi
