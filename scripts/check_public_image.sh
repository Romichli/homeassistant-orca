#!/usr/bin/env bash
# Pull both complete images without the job's registry credentials.
set -euo pipefail
source scripts/parallel.sh
image="${1:?missing image}"
version="${2:?missing version}"
digest="${3:?missing index digest}"
review="$RUNNER_TEMP/approved/distribution/review.json"
work="$(mktemp -d)"
export HOME="$work" XDG_RUNTIME_DIR="$work" DOCKER_CONFIG="$work/docker"
mkdir "$DOCKER_CONFIG"
skopeo inspect --no-creds --raw "docker://$image:$version" > "$work/index.json"
test "sha256:$(sha256sum "$work/index.json" | cut -d' ' -f1)" = "$digest"
pull_image() {
  local arch="$1" expected
  expected="$(jq -er --arg arch "$arch" '.images[$arch].image' "$review")"
  skopeo --override-os linux --override-arch "$arch" copy --preserve-digests --retry-times 3 \
    --src-no-creds "docker://$image:$version" "dir:$work/$arch"
  test "sha256:$(sha256sum "$work/$arch/manifest.json" | cut -d' ' -f1)" = "$expected"
}
run_parallel pull_image amd64 arm64
