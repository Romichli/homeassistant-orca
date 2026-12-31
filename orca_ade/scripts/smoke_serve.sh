#!/usr/bin/env bash
# For disposable CI containers only. Exercise the actual app entrypoint.
set -euo pipefail
umask 077
mkdir -p /data /config "$HOME"
if [ -e /data/options.json ] || [ -n "${SUPERVISOR_TOKEN:-}" ] || [ -e "$HOME/.pi" ] || [ -L "$HOME/.pi" ]; then
  echo "Refusing to run the smoke test on a configured app" >&2
  exit 1
fi

ADDR="$(ip -4 addr show scope global | awk '/inet /{split($2,a,"/"); print a[1]; exit}')"
ADDR="${ADDR:-127.0.0.1}"
browser=false
speech=false
case "${1:-}" in
  "") show_pairing=true ;;
  --no-pairing) show_pairing=false; speech=true ;;
  --browser|--browser-ci) show_pairing=false; browser=true ;;
  *) echo "Unexpected smoke test mode" >&2; exit 1 ;;
esac
jq -n --arg addr "$ADDR" --argjson show "$show_pairing" --argjson browser "$browser" --argjson speech "$speech" \
  '{pairing_address:$addr,show_pairing_on_start:$show,mobile_pairing:true,enable_browser:$browser,enable_local_speech:$speech,install_agents:[]}' > /data/options.json
LOG="$(mktemp)"
cleanup() {
  if [ -n "${PID:-}" ]; then
    kill "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  rm -f "$LOG" /data/options.json
}
trap cleanup EXIT

/install-orca.sh "${ORCA_DEFAULT_VERSION:?missing Orca pin}" /data/orca-server
if ! cmp -s /usr/share/doc/orca-ade/Orca-MIT /data/orca-server/LICENSE; then
  echo "Orca license missing or changed. Review the upstream terms and update the reference." >&2
  exit 1
fi
HELP="$(/data/orca-server/bin/orca-ide serve --help 2>&1)"
for flag in --port --bind --pairing-address --mobile-pairing --no-pairing --refuse-public; do
  grep -qw -- "$flag" <<<"$HELP" || { echo "serve is missing flag $flag"; exit 1; }
done

# Simulate a pending upgrade without downloading a second Orca release.
# The real server must pass the runtime checks before the backup is retired.
cp -al /data/orca-server /data/orca-server.previous

# Simulate an older Pi installation with Core offline and Pi deselected.
mkdir -p "$HOME/.pi/agent"
cat > "$HOME/.pi/agent/mcp.json" <<'JSON'
{"mcpServers":{"homeassistant":{"url":"http://supervisor/core/api/mcp","enabled":false,"headers":{"Authorization":"Bearer fixture"}}}}
JSON

# Allow extra time for the embedded Node runtime under ARM emulation.
timeout -k 5 270 /run.sh >"$LOG" 2>&1 &
PID=$!
for _ in $(seq 1 120); do
  kill -0 "$PID" 2>/dev/null || break
  if grep -q "Orca server ready" "$LOG" &&
      grep -q "Orca agent selection verified" "$LOG" &&
      timeout 2 bash -c 'exec 3<>/dev/tcp/127.0.0.1/6768' 2>/dev/null; then
    # Orca can still listen when it has fallen back to in-process terminals.
    if ! grep -Eq 'Terminal daemon: live.*PTY self-test passed' "$LOG"; then
      echo "Terminal daemon unavailable or PTY self-test did not pass." >&2
      exit 1
    fi
    if [ "$show_pairing" = true ]; then
      if ! grep -q 'Mobile pairing QR:' "$LOG" || ! grep -q 'Pairing URL:' "$LOG"; then
        echo "Expected a mobile pairing offer." >&2
        exit 1
      fi
    elif ! grep -q 'Pairing unavailable: disabled_by_operator' "$LOG" ||
        grep -Eq 'Mobile pairing QR:|Pairing URL:|Web client URL:' "$LOG"; then
      echo "Could not confirm that startup pairing was disabled." >&2
      exit 1
    fi
    # Exercise native loading on both architectures without downloading any models.
    if [ "$speech" = true ]; then
      grep -q 'local speech recognizer ready' "$LOG"
      node --input-type=module -e '
        const speech = await import("/data/orca-speech/node_modules/transcribe-cpp/dist/index.js");
        await speech.initialize();
      '
      echo "Local speech recognizer initialized"
    else
      test ! -e /data/orca-speech
    fi
    # Check what the mobile client can discover through the running server.
    env -i HOME="$HOME" /usr/bin/python3 -I - "$speech" <<'PY'
from pathlib import Path
import sys

sys.path.insert(0, "/opt/orca-ha/scripts")
from sync_agents import request_local

try:
    result = request_local(Path.home() / ".config/orca", "speech.models.list", {})
    models = result["models"]
    if not isinstance(models, list):
        raise ValueError
    local = [model["label"] for model in models if model["provider"] == "local"]
except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
    raise SystemExit("Could not read the speech model list.") from None

if sys.argv[1] == "true":
    for family in ("Whisper", "Parakeet"):
        if not any(family in label for label in local):
            raise SystemExit(f"Missing local {family} models.")
elif local:
    raise SystemExit("Local speech models visible while disabled.")
print("Speech model discovery verified")
PY
    if [ "$browser" = true ]; then
      test -L /opt/Orca/orca-ide
      test -x /opt/orca-ha/browser-runtime/desktop/orca-ide
      if [ "$1" = --browser-ci ] && ! setpriv --reuid=42719 --regid=42719 --clear-groups \
          --no-new-privs unshare --user true 2>/dev/null; then
        # Default Docker policies can deny user namespaces. Never relax them.
        test ! -e /opt/orca-ha/browser-runtime/ready.json
        ! grep -q 'Orca browser streaming ready' "$LOG" || exit 1
        echo "User namespaces unavailable. Verified browser installation and headless fallback only."
      else
        grep -q 'Orca browser streaming ready' "$LOG" || { sleep 2; continue; }
        echo "Browser streaming ready"
      fi
    else
      test ! -L /opt/Orca/orca-ide
    fi
    test -s "$HOME/.codex/AGENTS.md"
    test -f "$HOME/.codex/skills/home-assistant/SKILL.md"
    grep -q 'Orca upgrade confirmed' "$LOG"
    test ! -e /data/orca-server.previous
    # Exercise re-enabling launchers against the real server without npm installs.
    env -i HOME="$HOME" /usr/bin/python3 -I /opt/orca-ha/scripts/sync_agents.py "$$" pi claude
    env -i HOME="$HOME" /usr/bin/python3 -I /opt/orca-ha/scripts/sync_agents.py "$$"
    # shellcheck disable=SC2016
    jq -e '.mcpServers.homeassistant | .enabled == false and .headers.Authorization == "Bearer ${SUPERVISOR_TOKEN}"' \
      "$HOME/.pi/agent/mcp.json" >/dev/null
    echo "Smoke test passed (upgrade confirmation, agent setup, offline MCP migration, terminal daemon and TCP port 6768)"
    exit 0
  fi
  sleep 2
done
# Orca logs can contain pairing credentials, even when startup fails.
echo "Orca startup, agent selection or TCP check failed. Server output withheld to protect pairing credentials." >&2
exit 1
