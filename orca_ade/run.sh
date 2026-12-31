#!/usr/bin/env bash
set -euo pipefail

log() { printf '[orca-ade] %s\n' "$*"; }
warn() { printf '[orca-ade] WARNING: %s\n' "$*"; }
die() { printf '[orca-ade] ERROR: %s\n' "$*" >&2; exit 1; }

OPTIONS_FILE=/data/options.json
[ -f "$OPTIONS_FILE" ] || die "no /data/options.json — is this started as a Home Assistant app?"

opt()      { jq -r --arg k "$1" --arg d "$2" 'if (.[$k] // "") == "" then $d else (.[$k] | tostring) end' "$OPTIONS_FILE" 2>/dev/null || printf '%s' "$2"; }
opt_raw()  { jq -r --arg k "$1" '.[$k] // empty' "$OPTIONS_FILE" 2>/dev/null || true; }
opt_bool() { jq -r --arg k "$1" --argjson d "${2:-false}" 'if has($k) then .[$k] else $d end' "$OPTIONS_FILE" 2>/dev/null || printf 'false'; }

jq -e 'type == "object" and
  ((has("pairing_address") | not) or (.pairing_address |
    type == "string" and (test("^-|[\u0000\r\n]") | not))) and
  ((has("show_pairing_on_start") | not) or (.show_pairing_on_start | type == "boolean")) and
  ((has("mobile_pairing") | not) or (.mobile_pairing | type == "boolean")) and
  ((has("enable_browser") | not) or (.enable_browser | type == "boolean")) and
  ((has("enable_local_speech") | not) or (.enable_local_speech | type == "boolean")) and
  ((.extra_args // []) | type == "array" and all(.[];
    type == "string" and . != "--" and
    (test("[\u0000\r\n]|^--(no-pairing|mobile-pairing|refuse-public)=") | not))) and
  ((.install_agents // []) | type == "array" and
  all(.[]; . == "pi" or . == "opencode" or . == "claude" or . == "codex"))' \
  "$OPTIONS_FILE" >/dev/null 2>&1 || die "invalid app configuration"
PAIRING_ADDRESS="$(opt pairing_address auto)"
SHOW_PAIRING_ON_START="$(opt_bool show_pairing_on_start true)"
MOBILE_PAIRING="$(opt_bool mobile_pairing true)"
GIT_SNAPSHOT="$(opt_bool git_snapshot)"
ENABLE_BROWSER="$(opt_bool enable_browser)"
ENABLE_LOCAL_SPEECH="$(opt_bool enable_local_speech)"
TERMINAL_MEMORY_MAX="$(opt_raw terminal_memory_max)"
mapfile -t AGENTS < <(jq -r '(.install_agents // [])[]' "$OPTIONS_FILE")

# Only forward supported orcad options. In particular a missing value must
# never consume --refuse-public, and legacy --no-pairing always wins.
extra_args=()
project_path=false
desktop_control=false
extra_lines="$(jq -r '(.extra_args // [])[]' "$OPTIONS_FILE")" || die "could not read extra_args"
while IFS= read -r extra; do
  if [ "$project_path" = true ]; then
    [[ "$extra" == /* ]] || die "extra_args requires an absolute --project-root path"
    extra_args+=(--project-root "$extra")
    project_path=false
    continue
  fi
  case "$extra" in
    --no-pairing) SHOW_PAIRING_ON_START=false ;;
    --mobile-pairing) MOBILE_PAIRING=true ;;
    --refuse-public|"") ;;
    --project-root) project_path=true ;;
    --grant-desktop-control) desktop_control=true ;;
    *) die "unsupported or conflicting extra_args" ;;
  esac
done <<< "$extra_lines"
[ "$project_path" = false ] || die "missing --project-root path in extra_args"
if [ "$desktop_control" = true ] && { [ "$MOBILE_PAIRING" = true ] || [ "$SHOW_PAIRING_ON_START" = false ]; }; then
  die "extra_args desktop control requires desktop pairing"
fi

ORCA_HOME=/data/orca
ORCA_SERVER=/data/orca-server
PORT=6768
HA_BASE=/opt/orca-ha

if [ -L "$ORCA_HOME" ]; then die "refusing a symlinked app home"; fi
mkdir -p "$ORCA_HOME" /share/projects
chmod 700 "$ORCA_HOME"
export HOME="$ORCA_HOME"
export NPM_CONFIG_PREFIX="$HOME/.npm-global"
AGENT_PATH="$HOME/.npm-global/bin:$HOME/.opencode/bin:$HOME/.local/bin:$HOME/.pi/bin:$PATH"
mkdir -p "$NPM_CONFIG_PREFIX/bin" "$NPM_CONFIG_PREFIX/lib/node_modules"

# --- Agent CLIs (Pi, OpenCode, Claude Code, Codex) ----------
ensure_shell_path() {
  local block='# managed by the Orca ADE app: agent CLIs on PATH (npm first)'
  local line='export PATH="$HOME/.npm-global/bin:$HOME/.opencode/bin:$HOME/.local/bin:$HOME/.pi/bin:$PATH"'
  local rc
  for rc in "$HOME/.profile" "$HOME/.bashrc"; do
    touch "$rc"
    grep -qF "$block" "$rc" || printf '\n%s\n%s\n' "$block" "$line" >> "$rc"
  done
}

# --- Install the Orca server ------------------------------------------------
ORCA_VERSION="${ORCA_DEFAULT_VERSION:?missing version pin}"
/install-orca.sh "$ORCA_VERSION" "$ORCA_SERVER"

env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" NPM_CONFIG_PREFIX="$NPM_CONFIG_PREFIX" \
  "$HA_BASE/scripts/install-agents.sh" "${AGENTS[@]}"
ensure_shell_path

# --- Optional local speech recognizer (Whisper, Parakeet, ...) --------------
# Orca 1.4.321 overrides the environment hint and checks the server's
# node_modules. Clear only our link before verification and any rollback.
unset ORCA_SPEECH_RECOGNIZER_DIR
speech_dir=/data/orca-speech
for link in "$ORCA_SERVER/node_modules" "${ORCA_SERVER}.previous/node_modules"; do
  if [ -L "$link" ]; then
    find "$link" -maxdepth 0 -type l -lname "$speech_dir/node_modules" -delete
  fi
done
if [ "$ENABLE_LOCAL_SPEECH" = true ]; then
  if env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" \
      "$HA_BASE/scripts/install-speech.sh" "$speech_dir" &&
      ln -sT "$speech_dir/node_modules" "$ORCA_SERVER/node_modules"; then
    export ORCA_SPEECH_RECOGNIZER_DIR="$speech_dir/node_modules"
  else
    warn "Local speech unavailable. Continuing without it and retrying next start."
  fi
fi

# --- Environment variables -------------------------------------------------
# 1) env files (KEY=VALUE only, no shell evaluation)  2) env_vars option.
set_agent_var() {
  case "$1" in
    extra_args|desktop_control|HOME|PATH|AGENTS|AGENT_PATH|OPTIONS_FILE|PORT|ORCA_HOME|ORCA_SERVER|ORCA_VERSION|ORCA_DEFAULT_VERSION|HA_BASE|SUPERVISOR_TOKEN|HASS_TOKEN|HASS_SERVER|PAIRING_ADDRESS|SHOW_PAIRING_ON_START|MOBILE_PAIRING|ENABLE_BROWSER|ENABLE_LOCAL_SPEECH|ORCA_BROWSER_EXECUTABLE|ORCA_SERVE_APPIMAGE|ORCA_SPEECH_RECOGNIZER_DIR|GIT_SNAPSHOT|TERMINAL_MEMORY_MAX)
      warn "ignoring reserved environment variable $1"
      return ;;
  esac
  export "$1=$2"
  log "env: $1 set"
}

load_env_file() {
  local f="$1" line name value n=0
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    n=$((n + 1))
    if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      name="${BASH_REMATCH[2]}"; value="${BASH_REMATCH[3]}"
      if [ "${#value}" -ge 2 ]; then
        case "$value" in
          \"*\"|\'*\') value="${value:1:${#value}-2}" ;;
        esac
      fi
      set_agent_var "$name" "$value"
    else
      warn "${f}: line ${n} skipped (not KEY=VALUE)"
    fi
  done < "$f"
}

if [ -f /share/orca/agent.env ]; then
  warn "shared agent.env ignored, migrate settings to env_vars or /data/orca/agent.env"
fi
if [ -f "$HOME/agent.env" ]; then load_env_file "$HOME/agent.env"; fi

while IFS= read -r b64; do
  [ -n "$b64" ] || continue
  name="$(printf '%s' "$b64" | base64 -d 2>/dev/null | jq -r '.name // empty' 2>/dev/null || true)"
  value="$(printf '%s' "$b64" | base64 -d 2>/dev/null | jq -r '.value // empty' 2>/dev/null || true)"
  [[ "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || die "invalid environment variable name"
  set_agent_var "$name" "$value"
done < <(jq -r '(.env_vars // [])[] | @base64' "$OPTIONS_FILE" 2>/dev/null || true)

export HASS_SERVER="http://supervisor/core"
export HASS_TOKEN="${SUPERVISOR_TOKEN:-}"

# --- /config seed (app_config) ---------------------------------------------
CONFIG_DIR=/config
if [ -d "$CONFIG_DIR" ]; then
  if [ ! -f "$CONFIG_DIR/AGENTS.md" ] && cp "$HA_BASE/seed/AGENTS.md" "$CONFIG_DIR/AGENTS.md" 2>/dev/null; then
    log "seed: created /config/AGENTS.md"
  fi
  mkdir -p "$CONFIG_DIR/skills"
fi

# --- Shared instructions and skills for every agent ------------------------
write_agent_instructions() {
  local out="$1" tmp
  tmp="$(mktemp)"
  {
    printf '<!-- generated by the Orca ADE app on every start; edit /config/AGENTS.md -->\n\n'
    cat "$HA_BASE/AGENTS.base.md"
    if [ "$ENABLE_BROWSER" = true ]; then
      printf '\n'
      cat "$HA_BASE/browser.md"
    fi
    if [ -f "$CONFIG_DIR/AGENTS.md" ]; then
      printf '\n---\n\n# User instructions (from /config/AGENTS.md)\n\n'
      cat "$CONFIG_DIR/AGENTS.md"
    fi
  } > "$tmp"
  if [ -f "$out" ] && cmp -s "$tmp" "$out"; then
    rm -f "$tmp"; return
  fi
  if [ -f "$out" ]; then
    local backup
    backup="$HOME/.orca-backups/${out#"$HOME"/}"
    mkdir -p "$(dirname "$backup")"
    cp "$out" "$backup.$(date +%s%N)"
  fi
  mkdir -p "$(dirname "$out")"
  mv "$tmp" "$out"
}

write_agent_instructions "$HOME/.claude/CLAUDE.md"
write_agent_instructions "$HOME/.pi/agent/AGENTS.md"
write_agent_instructions "$HOME/.codex/AGENTS.md"
write_agent_instructions "$HOME/.config/opencode/AGENTS.md"

link_skills() {
  local dest="$1" src name
  mkdir -p "$dest"
  for src in "$HA_BASE"/skills/*/; do
    [ -d "$src" ] || continue
    name="$(basename "$src")"
    [ -e "$dest/$name" ] || ln -sfn "${src%/}" "$dest/$name"
  done
  for src in "$CONFIG_DIR"/skills/*/; do
    [ -d "$src" ] || continue
    name="$(basename "$src")"
    ln -sfn "${src%/}" "$dest/$name"
  done
}
link_skills "$HOME/.agents/skills"
link_skills "$HOME/.claude/skills"
link_skills "$HOME/.codex/skills"
link_skills "$HOME/.config/opencode/skills"

# --- Wire the Home Assistant MCP server ------------------------------------
setup_ha_mcp() {
  local url="http://supervisor/core/api/mcp" code detected=false
  if [ -n "${SUPERVISOR_TOKEN:-}" ]; then
    code="$(curl -q --noproxy supervisor -sS -o /dev/null -w '%{http_code}' --connect-timeout 5 --max-time 10 \
        -H @- <<<"Authorization: Bearer ${SUPERVISOR_TOKEN}" "$url" 2>/dev/null || true)"
    case "$code" in
      2??|405) detected=true; log "HA MCP server detected (HTTP ${code})" ;;
      *) log "HA MCP server not detected (HTTP ${code:-000}); agents fall back to REST/WebSocket/CLI." ;;
    esac
  fi

  # Migrate old headers even when Core is offline or Pi was deselected.
  # The configuration writer needs only the variable name, never its value.
  env -i HOME="$HOME" /usr/bin/python3 -I "$HA_BASE/scripts/setup_mcp.py" \
    "$url" "$detected" "${AGENTS[@]}" || warn "could not configure Home Assistant MCP"
}

# --- Git access: gh credential helper and private SSH configuration ---------------------------
setup_git_access() {
  if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    git config --global credential.https://github.com.helper '!gh auth git-credential' 2>/dev/null || true
  fi
  # Retire only the exact Include previously prepended by this app.
  # Keep existing trust records and all user-managed SSH configuration intact.
  local ssh="$HOME/.ssh" tmp
  if [ ! -L "$ssh" ] && [ -f "$ssh/config" ] && [ ! -L "$ssh/config" ] &&
      [ "$(head -n 1 "$ssh/config")" = "Include $ssh/orca_identities" ]; then
    tmp="$(mktemp "$ssh/config.XXXXXXXX")"
    tail -n +2 "$ssh/config" > "$tmp"
    mv "$tmp" "$ssh/config"
    warn "automatic SSH identities disabled, review ~/.ssh/config and known_hosts"
  fi
  if [ ! -f "$HOME/.gitconfig" ] || ! grep -q '\[user\]' "$HOME/.gitconfig" 2>/dev/null; then
    git config --global user.name "Orca Agent" 2>/dev/null || true
    git config --global user.email "orca-agent@homeassistant.local" 2>/dev/null || true
  fi
}

setup_ha_mcp
if [ "$GIT_SNAPSHOT" = true ] && [ -d /homeassistant ]; then
  env -i HOME="$HOME" PATH="$PATH" LANG="${LANG:-C.UTF-8}" "$HA_BASE/scripts/snapshot.sh" /homeassistant || warn "git_snapshot: snapshot failed"
fi
setup_git_access

# --- Determine the address clients dial ------------------------------------
detect_host_ip() {
  [ -n "${SUPERVISOR_TOKEN:-}" ] || return 1
  curl -q --noproxy supervisor -fsS --connect-timeout 5 --max-time 10 -H @- <<<"Authorization: Bearer ${SUPERVISOR_TOKEN}" \
       http://supervisor/network/info 2>/dev/null \
    | /usr/bin/python3 -I "$HA_BASE/scripts/pairing_address.py"
}

if [ "$SHOW_PAIRING_ON_START" = true ] && [ "$PAIRING_ADDRESS" = "auto" ]; then
  if ! PAIRING_ADDRESS="$(detect_host_ip)" || [ -z "$PAIRING_ADDRESS" ]; then
    SHOW_PAIRING_ON_START=false
    warn "No usable host IPv4 address from Supervisor. Starting without a pairing link. Set pairing_address to the host LAN or Tailscale IP and restart the app."
  fi
fi

# --- 'orca' on PATH ---------------------------------------------------------
if [ ! -e /usr/local/bin/orca ]; then
  printf '%s\n' '#!/bin/sh' 'exec /data/orca-server/bin/orca-ide "$@"' > /usr/local/bin/orca
  chmod +x /usr/local/bin/orca
fi

if [ -n "$TERMINAL_MEMORY_MAX" ]; then
  export ORCA_TERMINAL_MEMORY_MAX="$TERMINAL_MEMORY_MAX"
  export ORCA_TERMINAL_MEMORY_SWAP_MAX=0
fi

# Only expose the native launcher for a verified, explicitly enabled browser.
unset ORCA_BROWSER_EXECUTABLE ORCA_SERVE_APPIMAGE
env -i HOME="$HOME" PATH=/usr/bin:/bin /usr/bin/python3 -I "$HA_BASE/scripts/browser.py" reset ||
  die "Cannot secure browser startup. Check for an existing native orca-ide executable."
if [ "$ENABLE_BROWSER" = true ]; then
  log "Preparing experimental Orca browser"
  if ! env -i HOME="$HOME" PATH=/usr/bin:/bin timeout -k 5 150 /usr/bin/python3 -I "$HA_BASE/scripts/browser.py" enable "$ORCA_VERSION" 2>/dev/null; then
    warn "Browser preparation failed. Continuing with the headless server."
  else
    env -i HOME="$HOME" /usr/bin/python3 -I "$HA_BASE/scripts/sync_agents.py" --browser "$$" &
  fi
fi

ARGS=(--port "$PORT" --bind 0.0.0.0)
if [ "$SHOW_PAIRING_ON_START" = true ]; then
  ARGS+=(--pairing-address "$PAIRING_ADDRESS")
  if [ "$MOBILE_PAIRING" = true ]; then ARGS+=(--mobile-pairing); fi
  if [ "$desktop_control" = true ]; then ARGS+=(--grant-desktop-control); fi
  log "After pairing, turn off show_pairing_on_start and restart the app to stop creating startup links."
fi
ARGS+=("${extra_args[@]}")
if [ "$SHOW_PAIRING_ON_START" = false ]; then ARGS+=(--no-pairing); fi
# Orca may allow public peers based on pairing history or a hostname.
ARGS+=(--refuse-public)
export PATH="$AGENT_PATH"
log "Orca starting on 0.0.0.0:${PORT}"
# Wait for the local API in parallel. Only an explicit list controls launchers.
if jq -e '.install_agents | type == "array"' "$OPTIONS_FILE" >/dev/null; then
  env -i HOME="$HOME" /usr/bin/python3 -I "$HA_BASE/scripts/sync_agents.py" "$$" "${AGENTS[@]}" &
fi
exec /usr/bin/python3 -I "$HA_BASE/scripts/start_orca.py" "$ORCA_SERVER" "$PORT" "${ARGS[@]}"
