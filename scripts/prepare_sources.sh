#!/usr/bin/env bash
# Keep the raw sources outside the directory uploaded to the public repository.
set -euo pipefail
test "$(git -c safe.directory="$PWD" rev-parse HEAD)" = "$EXPECTED_SHA"
version="$(python3 scripts/update_upstream.py --app-version)"
mkdir distribution
for arch in amd64 arm64; do
  report="review-$arch"
  jq -e --arg sha "$EXPECTED_SHA" --arg arch "$arch" \
    '.commit == $sha and .arch == $arch' "$report/image.json"
  for field in debian:debian.tsv inventory:inventory.json sbom:sbom.spdx.json; do
    expected="$(jq -er --arg key "${field%:*}_sha256" '.[$key]' "$report/image.json")"
    test "$(sha256sum "$report/${field#*:}" | cut -d' ' -f1)" = "$expected"
  done
  if [[ -n "${RECIPIENT:-}" ]]; then test -s "$report/candidate.tar.age"; fi
done
python3 scripts/collect_sources.py debian review-{amd64,arm64}/debian.tsv
cp debian/sources.json distribution/
# Include the exact inventories, image build recipe, helper scripts and notices.
git -c safe.directory="$PWD" archive --format=tar "$EXPECTED_SHA" orca_ade scripts > build-materials.tar
tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner -cf sources.tar \
  debian build-materials.tar review-{amd64,arm64}/{image.json,debian.tsv,inventory.json,sbom.spdx.json}
python3 -m scripts.check_release_privacy sources sources.tar --commit "$EXPECTED_SHA"
sealed=false
bash scripts/seal_review.sh sources.tar distribution/sources.tar.age
if [[ -n "${RECIPIENT:-}" ]]; then
  test -s distribution/sources.tar.age
  sealed=true
fi
sources_sha256="$(sha256sum sources.tar | cut -d' ' -f1)"
jq -n --arg version "$version" --arg sha "$EXPECTED_SHA" --arg run "$GITHUB_RUN_ID" \
  --arg sources "$sources_sha256" --argjson sealed "$sealed" \
  --slurpfile amd review-amd64/image.json --slurpfile arm review-arm64/image.json \
  '{version:$version, commit:$sha, run:$run, sealed:$sealed, sources_sha256:$sources,
    images:{amd64:$amd[0], arm64:$arm[0]}}' > distribution/review.json
{
  echo "## Image distribution review"
  echo "Candidate $version at $EXPECTED_SHA from run $GITHUB_RUN_ID"
  echo "Sealed archives retained for seven days: $sealed"
  echo
  sha256sum distribution/review.json
  echo
  echo "$sources_sha256  sources.tar"
} >> "$GITHUB_STEP_SUMMARY"
