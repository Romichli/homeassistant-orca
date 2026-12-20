#!/usr/bin/env bash
# An automatic preparation starts at main, then builds its single child commit.
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"
branch="${CANDIDATE_BRANCH:-$GITHUB_REF_NAME}"
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "refs/remotes/origin/$branch")" = "$candidate"
git merge-base --is-ancestor origin/main "$candidate"
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
current="$(git show origin/main:orca_ade/config.yaml | sed -n 's/^version: "\(.*\)"$/\1/p')"
test -n "$current"
test "$current" != "$version"
test "$(printf '%s\n' "$current" "$version" | sort -V | tail -1)" = "$version"
run="$RUNNER_TEMP/run.json"
jq -e --arg id "$REVIEW_RUN" --arg repo "$GITHUB_REPOSITORY" '
  (.id|tostring) == $id and .conclusion == "success" and .head_repository.full_name == $repo
' "$run"
case "$branch" in
  orca-ci/*)
    [[ "$branch" == "orca-ci/$version/$REVIEW_RUN-"* ]]
    test "$(git show -s --format=%P "$candidate")" = "$(git rev-parse origin/main)"
    jq -e --arg base "$(git rev-parse origin/main)" '
      .head_branch == "main" and .head_sha == $base and .path == ".github/workflows/auto-update.yaml"
      and (.event == "push" or .event == "schedule" or .event == "workflow_dispatch")' "$run"
    ;;
  release-candidate/*)
    jq -e --arg sha "$candidate" --arg branch "$branch" '
      .head_branch == $branch and .head_sha == $sha and (.event == "workflow_dispatch" or .event == "push")
      and .path == ".github/workflows/prepare-image.yaml"' "$run"
    ;;
  *) exit 1 ;;
esac
