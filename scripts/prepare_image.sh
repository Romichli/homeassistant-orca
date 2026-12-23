#!/usr/bin/env bash
# Produce a single export, then import that export for the shared runtime tests.
set -euo pipefail
arch="${PLATFORM#linux/}"
case "$arch" in
  amd64) ha_arch=amd64 ;;
  arm64) ha_arch=aarch64 ;;
  *) exit 1 ;;
esac
commit="$(git rev-parse HEAD)"
version="$(python3 scripts/update_upstream.py --verify | sed -n 's/^version=//p')"
if [[ "$GITHUB_REF_TYPE" == tag && "v$version" != "$GITHUB_REF_NAME" ]]; then
  echo "Tag does not match app version" >&2
  exit 1
fi
project="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"
archive="$RUNNER_TEMP/candidate.tar"
report="$RUNNER_TEMP/review-$arch"
mkdir "$report"
docker buildx build ./orca_ade --platform "$PLATFORM" --sbom=true --provenance=mode=min \
  --output "type=oci,dest=$archive" --tag orca-ade-validate:local \
  --label "io.hass.version=$version" --label io.hass.type=app --label "io.hass.arch=$ha_arch" \
  --label "io.hass.name=Orca ADE" --label "io.hass.description=Headless Orca Agent Development Environment" \
  --label "io.hass.url=$project" --label "org.opencontainers.image.source=$project" \
  --label "org.opencontainers.image.version=$version" --label "org.opencontainers.image.revision=$commit" \
  --label "org.opencontainers.image.documentation=$project/blob/$commit/orca_ade/licenses/README.md"
python3 -m scripts.check_release_privacy image "$archive" --arch "$arch" --commit "$commit"
skopeo copy "oci-archive:$archive" docker-daemon:orca-ade-validate:local
id="$(docker image inspect --format '{{.Id}}' orca-ade-validate:local)"
docker image save -o "$RUNNER_TEMP/loaded.tar" orca-ade-validate:local
docker run --rm -i --network none --entrypoint python3 "$id" -I - \
  < scripts/image_inventory.py > "$report/inventory.json"
python3 -m scripts.review_oci "$archive" "$report" "$arch" "$id" "$RUNNER_TEMP/loaded.tar" "$commit"
digest="$(skopeo inspect --raw "oci-archive:$archive" | sha256sum | cut -d' ' -f1)"
test "sha256:$digest" = "$(jq -er .index "$report/image.json")"
python3 -m scripts.check_release_privacy report "$report" --arch "$arch"
