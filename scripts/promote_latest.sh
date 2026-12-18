#!/usr/bin/env bash
# Publish latest only for the highest release, including a just-pushed tag.
set -euo pipefail
version="${1:?missing app version}"
image="ghcr.io/${GITHUB_REPOSITORY_OWNER,,}/homeassistant-orca"
git fetch origin --tags
highest="$(git tag --list 'v*' --sort=-v:refname |
  awk '/^v[0-9]+\.[0-9]+\.[0-9]+-[1-9][0-9]*$/ && !seen++ {print}')"
if [ -z "$highest" ] || [ "$highest" = "v$version" ]; then
  docker buildx imagetools create -t "$image:latest" "$image:$version"
else
  echo "Highest tag is $highest, leaving latest unchanged"
fi
