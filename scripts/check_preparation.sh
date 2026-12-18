#!/usr/bin/env bash
# The scheduled run starts at main, then builds its single child commit.
set -euo pipefail
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse "refs/remotes/origin/$GITHUB_REF_NAME")" = "$GITHUB_SHA"
git merge-base --is-ancestor origin/main HEAD
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
current="$(git show origin/main:orca_ade/config.yaml | sed -n 's/^version: "\(.*\)"$/\1/p')"
test -n "$current"
test "$current" != "$version"
test "$(printf '%s\n' "$current" "$version" | sort -V | tail -1)" = "$version"
run="$RUNNER_TEMP/run.json"
jq -e --arg id "$REVIEW_RUN" --arg repo "$GITHUB_REPOSITORY" '
  (.id|tostring) == $id and .conclusion == "success" and .head_repository.full_name == $repo
' "$run"
case "$GITHUB_REF_NAME" in
  orca-ci/*)
    [[ "$GITHUB_REF_NAME" == "orca-ci/$version/$REVIEW_RUN-"* ]]
    test "$(git show -s --format=%P HEAD)" = "$(git rev-parse origin/main)"
    jq -e --arg base "$(git rev-parse origin/main)" '
      .head_branch == "main" and .head_sha == $base and .path == ".github/workflows/auto-update.yaml"
      and (.event == "schedule" or .event == "workflow_dispatch")' "$run"
    ;;
  release-candidate/*)
    jq -e --arg sha "$GITHUB_SHA" --arg branch "$GITHUB_REF_NAME" '
      .head_branch == $branch and .head_sha == $sha and .event == "workflow_dispatch"
      and .path == ".github/workflows/publish-image.yaml"' "$run"
    ;;
  *) exit 1 ;;
esac
