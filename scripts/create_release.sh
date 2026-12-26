#!/usr/bin/env bash
# Called only after verification, on the same disposable publisher runner.
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"
VER="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
archive="$RUNNER_TEMP/orca-sources-$VER.tar"
notes="$RUNNER_TEMP/release-notes.md"
review="$RUNNER_TEMP/approved/distribution/review.json"
test "$(sha256sum "$review" | cut -d' ' -f1)" = "$APPROVED"
test "$(sha256sum "$archive" | cut -d' ' -f1)" = "$(jq -er .sources_sha256 "$review")"
test "$(sha256sum "$notes" | cut -d' ' -f1)" = "$(<"$RUNNER_TEMP/notes.sha256")"
if [[ "${PUBLISH_ENV:-}" == orca-patches ]]; then
  # The source revalidation can take minutes. Refuse a moved or already tagged release.
  refs="$(git ls-remote --refs origin refs/heads/main "refs/heads/$CANDIDATE_BRANCH" "refs/tags/v$VER" | sort)"
  test "$refs" = "$(printf '%s\t%s\n' "$GITHUB_SHA" refs/heads/main "$candidate" "refs/heads/$CANDIDATE_BRANCH" | sort)"
fi
if git rev-parse --verify -q "refs/tags/v$VER" >/dev/null; then
  test "$(git rev-parse "v$VER^{commit}")" = "$candidate"
else
  git push origin "$candidate:refs/tags/v$VER"
fi
# A retry can reuse only this exact approval. Never replace existing assets.
if gh release view "v$VER" --json body,isPrerelease > "$RUNNER_TEMP/release.json"; then
  jq -e --arg hash "$APPROVED" '.isPrerelease and (.body | contains("<!-- Approved distribution " + $hash + " -->"))' "$RUNNER_TEMP/release.json"
else
  gh release create "v$VER" "$archive" --verify-tag --prerelease --title "Orca ADE $VER" --notes-file "$notes"
fi
