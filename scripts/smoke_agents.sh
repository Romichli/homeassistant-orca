#!/usr/bin/env bash
# Only for disposable validation containers with an empty app home.
set -euo pipefail
if [[ -e /data/options.json || -n ${SUPERVISOR_TOKEN:-} || -e $HOME/.npm-global ]]; then
  echo "Refusing to run the agent test on a configured app" >&2
  exit 1
fi

agents=(opencode pi codex claude dsh)
mkdir -p "$NPM_CONFIG_PREFIX/bin" "$NPM_CONFIG_PREFIX/lib/node_modules"
env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 NPM_CONFIG_PREFIX="$NPM_CONFIG_PREFIX" \
  /opt/orca-ha/scripts/install-agents.sh "${agents[@]}"
for agent in "${agents[@]}"; do
  spec="$(cat "$HOME/.cache/orca-install/$agent.updated")"
  version="$(timeout 60 "$NPM_CONFIG_PREFIX/bin/$agent" --version 2>/dev/null)"
  # Claude prints "<version> (Claude Code)". Codex prefixes its version.
  if [[ "$agent" == claude ]]; then version="${version%% *}"; fi
  [[ "${version##* }" == "${spec##*@}" ]] || { echo "$agent version mismatch"; exit 1; }
  echo "$agent version verified"
done
test "$(sort -u "$HOME/.pi-defaults-offered" | wc -l)" -eq 5
