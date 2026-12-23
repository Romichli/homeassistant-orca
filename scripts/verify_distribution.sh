#!/usr/bin/env bash
# Only a reviewed, sealed run can reach registry login. Never rebuild on promotion.
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"
branch="${CANDIDATE_BRANCH:-${GITHUB_REF_NAME:-}}"
umask 077
export -n IDENTITY
review="$RUNNER_TEMP/approved/distribution/review.json"
[[ "$APPROVED" =~ ^[a-f0-9]{64}$ ]]
test "$(sha256sum "$review" | cut -d' ' -f1)" = "$APPROVED"
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
if [[ "$GITHUB_REF_TYPE" == tag ]]; then test "$branch" = "v$version"; fi
test "$(git rev-parse --verify "refs/tags/v$version^{commit}")" = "$candidate"
jq -e --arg version "$version" --arg sha "$candidate" --arg run "$REVIEW_RUN" \
  '.sealed == true and .version == $version and .commit == $sha and .run == $run
    and (.images | keys) == ["amd64","arm64"]' "$review"
url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/releases/download/v$version/orca-sources-$version.tar"
curl -q -fsSL --proto '=https' --retry 3 --max-time 900 "$url" -o "$RUNNER_TEMP/sources.tar"
test "$(sha256sum "$RUNNER_TEMP/sources.tar" | cut -d' ' -f1)" = "$(jq -er .sources_sha256 "$review")"
for arch in amd64 arm64; do
  sealed="$RUNNER_TEMP/approved/review-$arch/candidate.tar.age"
  archive="$RUNNER_TEMP/$arch.tar"
  # Only the exact bytes inspected before creating the release may be pushed.
  test -s "$sealed" && test -s "$archive" || exit 1
  expected="$(jq -er --arg arch "$arch" '.images[$arch].archive_sha256' "$review")"
  test "$(sha256sum "$archive" | cut -d' ' -f1)" = "$expected"
  digest="$(skopeo inspect --raw "oci-archive:$archive" | sha256sum | cut -d' ' -f1)"
  test "sha256:$digest" = "$(jq -er --arg arch "$arch" '.images[$arch].index' "$review")"
done
