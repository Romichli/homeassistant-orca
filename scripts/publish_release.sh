#!/usr/bin/env bash
set -euo pipefail
candidate="${CANDIDATE_SHA:-$GITHUB_SHA}"

umask 077
export -n IDENTITY
if [[ "${PUBLISH_ENV:-}" == orca-patches ]]; then
  recipient="$(printf '%s\n' "${IDENTITY:?Missing patch identity}" | age-keygen -y)"
  test "$recipient" = "${ORCA_PATCH_RECIPIENT:?Missing patch recipient}"
fi
dist="$RUNNER_TEMP/approved/distribution"
review="$dist/review.json"
test "$(sha256sum "$review" | cut -d' ' -f1)" = "$APPROVED"
VER="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
jq -e --arg sha "$candidate" --arg run "$REVIEW_RUN" --arg ver "$VER" '
  .sealed == true and .version == $ver and .commit == $sha and .run == $run
  and (.images | keys) == ["amd64","arm64"]' "$review"
source_file="orca-sources-$VER.tar"
archive="$RUNNER_TEMP/$source_file"
printf '%s\n' "${IDENTITY:?Missing review identity}" | age -d -i - -o "$archive" "$dist/sources.tar.age"
checksum="$(jq -er .sources_sha256 "$review")"
test "$(sha256sum "$archive" | cut -d' ' -f1)" = "$checksum"
notes="$(mktemp)"
trap 'rm -f "$notes"' EXIT
docs="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/blob/v$VER"
printf '%s\n' 'Run Orca on Home Assistant OS and connect from your phone or desktop.' > "$notes"
awk -v ver="$VER" '/^## /{if (found) exit; found=($2==ver); next} found' orca_ade/CHANGELOG.md >> "$notes"
grep -q '^-' "$notes"
cat >> "$notes" <<EOF

Back up before installing or updating. Agents have administrator access to Home Assistant Core.
Keep port 6768 off the public internet.

[Install]($docs/README.md#install) · [Permissions]($docs/README.md#security) · [User guide]($docs/orca_ade/DOCS.md)

## Image and sources

The [multi-platform package]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/pkgs/container/homeassistant-orca)
uses the app version as its tag. Home Assistant offers it after both public downloads pass.

Download [$source_file]($GITHUB_SERVER_URL/$GITHUB_REPOSITORY/releases/download/v$VER/$source_file)
for Debian sources, inventories, notices and build materials. Verify SHA-256 \`$checksum\` before extracting.

<!-- Approved distribution $APPROVED -->
EOF
# Reinspect both sealed images and corresponding sources with trusted main
# before the first irreversible step. Keep the identity out of subprocesses.
python3 -m scripts.check_release_privacy notes "$notes"
for arch in amd64 arm64; do
  sealed="$RUNNER_TEMP/approved/review-$arch/candidate.tar.age"
  image="$RUNNER_TEMP/$arch.tar"
  printf '%s\n' "$IDENTITY" | age -d -i - -o "$image" "$sealed"
  test "$(sha256sum "$image" | cut -d' ' -f1)" = "$(jq -er --arg arch "$arch" '.images[$arch].archive_sha256' "$review")"
  python3 -m scripts.check_release_privacy image "$image" --arch "$arch" --commit "$candidate"
done
python3 -m scripts.check_release_privacy publish "$archive" --commit "$candidate"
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
