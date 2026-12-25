#!/usr/bin/env bash
# Run only trusted main scripts. Read candidate data as files, never as commands.
set -euo pipefail
[[ "$REVIEW_RUN" =~ ^[1-9][0-9]*$ ]]
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
test "$(git rev-parse origin/main)" = "$GITHUB_SHA"
api="repos/$GITHUB_REPOSITORY/actions/runs/$REVIEW_RUN"
gh api "$api" > "$RUNNER_TEMP/run.json"
gh api "$api/artifacts" > "$RUNNER_TEMP/artifacts.json"
if jq -e '.total_count == 0' "$RUNNER_TEMP/artifacts.json" >/dev/null &&
    jq -e '.path == ".github/workflows/auto-update.yaml"' "$RUNNER_TEMP/run.json" >/dev/null &&
    [[ -z "${APPROVED:-}" ]]; then
  echo "No new upstream candidate." >> "$GITHUB_STEP_SUMMARY"
  exit 0
fi
python3 -I scripts/review_artifacts.py
review="$RUNNER_TEMP/approved/distribution/review.json"
digest=$(sha256sum "$review" | cut -d' ' -f1)
candidate=$(jq -er .commit "$review")
version=$(jq -er .version "$review")
[[ "$candidate" =~ ^[0-9a-f]{40}$ && "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*$ ]]
if jq -e '.path == ".github/workflows/auto-update.yaml"' "$RUNNER_TEMP/run.json" >/dev/null; then
  branch=$(git for-each-ref --points-at="$candidate" --format='%(refname:strip=3)' \
    "refs/remotes/origin/orca-ci/$version/$REVIEW_RUN-*")
  [[ "$branch" =~ ^orca-ci/[0-9.-]+/[0-9]+-[0-9]+$ ]]
else
  branch="release-candidate/$version"
fi
export CANDIDATE_SHA="$candidate" CANDIDATE_BRANCH="$branch"
git diff --quiet "$GITHUB_SHA" "$candidate" -- .github/workflows
if jq -e '.event == "schedule"' "$RUNNER_TEMP/run.json" >/dev/null; then
  python3 -m scripts.orca_patch review
elif [[ "${PUBLISH_ENV:-production}" != production ]]; then
  echo "Only a verified scheduled patch may use the patch environment."
  exit 1
fi
# Only these data files are needed for version validation and release notes.
for path in VERSIONS.md orca_ade/{Dockerfile,config.yaml,orca-checksums.json,CHANGELOG.md}; do
  git show "$candidate:$path" > "$path"
done
bash scripts/check_preparation.sh
test "$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')" = "$version"
if [[ -n "${EXPECTED_CANDIDATE:-}" ]]; then
  test "$candidate" = "$EXPECTED_CANDIDATE"
  test "$digest" = "$APPROVED"
  printf 'CANDIDATE_SHA=%s\nCANDIDATE_BRANCH=%s\n' "$candidate" "$branch" >> "$GITHUB_ENV"
else
  printf 'candidate=%s\nversion=%s\ndigest=%s\n' "$candidate" "$version" "$digest" >> "$GITHUB_OUTPUT"
  {
    echo "## Review Orca ADE $version"
    echo "[$branch]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/compare/$GITHUB_SHA...$candidate) at $candidate"
    echo
    echo "[Preparation and sealed artifacts]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$REVIEW_RUN)"
    echo
    echo "Review SHA-256 $digest"
    echo
    jq -r '.images | to_entries[] | "- " + .key + " manifest " + .value.image' "$review"
    echo
    echo "For production, review the distribution checklist in RELEASING.md before approving."
  } >> "$GITHUB_STEP_SUMMARY"
fi
