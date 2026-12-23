#!/usr/bin/env bash
# Install the optional speech recognizer. run.sh supplies a clean environment.
set -euo pipefail
umask 077

speech_dir="${1:?missing speech installation directory}"
[[ "$speech_dir" == /* && "$speech_dir" != / && ! -L "$speech_dir" ]] || exit 1
state="$HOME/.cache/orca-install"
mkdir -p "$state" "$speech_dir"
chmod 700 "$speech_dir"
log() { printf '[orca-ade] %s\n' "$*"; }

case "$(uname -m)" in
  x86_64 | amd64) arch=x64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *) log "unsupported local speech architecture"; exit 1 ;;
esac

TRANSCRIBE_VERSION=0.6.0
KOFFI_VERSION=3.5.1
platform="@transcribe-cpp/linux-$arch-cpu-vulkan"
binding="@koromix/koffi-linux-$arch"
specs=(
  "transcribe-cpp@$TRANSCRIBE_VERSION"
  "$platform@$TRANSCRIBE_VERSION"
  "koffi@$KOFFI_VERSION"
  "$binding@$KOFFI_VERSION"
)

# Orca checks the package and contract before showing local models. The
# worker also needs the JS entry points and prebuilt native libraries.
verify_layout() {
  local modules=$1 spec
  for spec in "${specs[@]}"; do
    jq -e --arg version "${spec##*@}" '.version == $version' \
      "$modules/${spec%@*}/package.json" >/dev/null || return 1
  done
  jq -e --arg version "$TRANSCRIBE_VERSION" '.version == $version' \
    "$modules/$platform/contract.json" >/dev/null &&
    [ -s "$modules/transcribe-cpp/dist/index.js" ] &&
    [ -s "$modules/$platform/libtranscribe.so" ] &&
    [ -s "$modules/$platform/libggml.so" ] &&
    [ -s "$modules/$platform/libggml-base.so" ] &&
    [ -s "$modules/koffi/index.js" ] &&
    [ -s "$modules/$binding/index.js" ] &&
    [ -s "$modules/$binding/linux_$arch/koffi.node" ]
}

# Detect missing or truncated files without reading every library on startup.
inventory() {
  find "$1" -type f -printf '%P %s\n' | LC_ALL=C sort
}

modules="$speech_dir/node_modules"
stamp="$state/speech.files"
if [ -f "$stamp" ] && verify_layout "$modules" 2>/dev/null &&
    inventory "$modules" | cmp -s - "$stamp"; then
  log "local speech recognizer already installed"
  exit 0
fi

# Start with a clean project so npm cannot reuse a partial extraction,
# a hidden lockfile or project-specific npm configuration.
export NPM_CONFIG_USERCONFIG=/dev/null
export NPM_CONFIG_REGISTRY=https://registry.npmjs.org/
export NPM_CONFIG_AUDIT=false
export NPM_CONFIG_FUND=false
work="$speech_dir/.install"
rm -rf "$work"
mkdir "$work"
trap 'rm -rf "$work"' EXIT
cd "$work"
log "installing local speech recognizer"
if ! timeout -k 5 900 npm install --prefix "$work" --ignore-scripts --no-save "${specs[@]}" \
    >"$state/speech.log" 2>&1 || ! verify_layout "$work/node_modules" >>"$state/speech.log" 2>&1; then
  log "local speech installation failed (see $state/speech.log)"
  exit 1
fi
inventory "$work/node_modules" > "$work/speech.files"
rm -rf "$modules"
mv -T "$work/node_modules" "$modules"
mv -T "$work/speech.files" "$stamp"
log "local speech recognizer ready"
