#!/usr/bin/env bash
# The app release selects exact direct dependencies. Never execute a fetched
# shell installer or forward Supervisor/provider credentials to npm.
set -euo pipefail
umask 077
state="$HOME/.cache/orca-install"
mkdir -p "$state"
log() { printf '[orca-ade] %s\n' "$*"; }

# Ignore user npm configuration during managed installs. Never retain a
# registry credential in the install command or the update marker.
export NPM_CONFIG_USERCONFIG=/dev/null
export NPM_CONFIG_REGISTRY=https://registry.npmjs.org/
export NPM_CONFIG_AUDIT=false
export NPM_CONFIG_FUND=false
cd "$state"

# Without strict mode npm can warn and still run an unlisted dependency's script.
for agent in "$@"; do
  policy=(--ignore-scripts)
  case "$agent" in
    opencode)
      spec=opencode-ai@1.19.6
      policy=(--allow-scripts=opencode-ai --strict-allow-scripts) ;;
    pi) spec=@earendil-works/pi-coding-agent@1.10.0 ;;
    claude)
      spec=@anthropic-ai/claude-code@2.1.353
      policy=(--allow-scripts=@anthropic-ai/claude-code --strict-allow-scripts) ;;
    codex) spec=@openai/codex@0.179.0 ;;
    dsh)
      spec=@deepseek-ai/dsh@0.3.0-rc.4
      policy=("--allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty,protobufjs" --strict-allow-scripts) ;;
    *) exit 1 ;;
  esac
  stamp="$state/$agent.updated"
  if [ -x "$NPM_CONFIG_PREFIX/bin/$agent" ] && grep -Fxq "$spec" "$stamp" 2>/dev/null; then
    continue
  fi
  log "installing $spec"
  if timeout 900 npm install -g "$spec" "${policy[@]}" >"$state/$agent.log" 2>&1 &&
      [ -x "$NPM_CONFIG_PREFIX/bin/$agent" ]; then
    printf '%s\n' "$spec" > "$stamp"
    log "$agent ready"
  else
    log "WARNING: $agent installer failed (see $state/$agent.log), retrying next start"
  fi
done

# Keep existing choices, including previously removed defaults.
pi="$NPM_CONFIG_PREFIX/bin/pi"
if [[ " $* " == *" pi "* ]] && [ -x "$pi" ]; then
  offered="$HOME/.pi-defaults-offered"
  defaults=(
    @juicesharp/rpiv-todo@2.16.0
    @juicesharp/rpiv-ask-user-question@2.16.0
    pi-subagents@0.91.0
    pi-provider-litellm@5.0.0
    pi-web-access@0.49.0
  )
  for spec in "${defaults[@]}"; do
    pkg="${spec%@*}"
    grep -qxF "$pkg" "$offered" 2>/dev/null && continue
    if NPM_CONFIG_IGNORE_SCRIPTS=true timeout 240 "$pi" install "npm:$spec" >/dev/null 2>&1; then
      printf '%s\n' "$pkg" >> "$offered"
    else
      log "WARNING: installing Pi package $pkg failed, retrying next start"
    fi
  done
fi
