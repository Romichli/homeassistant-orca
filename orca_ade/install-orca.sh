#!/usr/bin/env bash
# Verify the requested bundle before replacing an existing installation.
set -euo pipefail

log() { printf '[install-orca] %s\n' "$*"; }
die() { printf '[install-orca] ERROR: %s\n' "$*" >&2; exit 1; }

VERSION="${1:-latest}"
TARGET_DIR="${2:-/data/orca-server}"
TARGET_DIR="${TARGET_DIR%/}"
[[ "$TARGET_DIR" == /* && "$TARGET_DIR" != / ]] || die "expected an absolute installation directory"
case "$(uname -m)" in
  x86_64 | amd64)  ARCH=x64 ;;
  aarch64 | arm64) ARCH=arm64 ;;
  *) die "unsupported architecture" ;;
esac

# A power loss between the two renames must not lose the old installation.
PREVIOUS="${TARGET_DIR}.previous"
if [ -L "$TARGET_DIR" ] || [ -L "$PREVIOUS" ]; then
  die "refusing a symlinked server directory"
fi
if [ -e "$PREVIOUS" ]; then
  [ -d "$PREVIOUS" ] || die "unexpected previous installation path"
  if [ ! -e "$TARGET_DIR" ]; then
    log "restoring previous installation after an interrupted switch"
    mv -T "$PREVIOUS" "$TARGET_DIR"
  fi
fi
if [ "$VERSION" = latest ]; then
  VERSION="$(curl -fsSL --connect-timeout 10 --max-time 30 \
    https://api.github.com/repos/stablyai/orca/releases/latest | jq -er '.tag_name')" \
    || die "could not resolve latest to a specific release"
fi
VERSION="${VERSION#v}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "invalid Orca version"
BASE="https://github.com/stablyai/orca/releases/download/v${VERSION}"
PINS="$(dirname "$0")/orca-checksums.json"
EXPECTED="$(jq -ers --arg version "$VERSION" --arg arch "$ARCH" '
  select(length == 1) | .[0] |
  select((del(.browser) | keys) == ["arm64", "version", "x64"] and .version == $version) |
  select(all(.x64, .arm64; type == "string" and test("^[0-9a-f]{64}\\z"))) |
  .[$arch]
' "$PINS")" || die "missing or invalid archive pins for Orca ${VERSION}"

mkdir -p "$(dirname "$TARGET_DIR")"
WORK="$(mktemp -d "${TARGET_DIR}.install.XXXXXXXX")"
trap 'rm -rf "$WORK"' EXIT

probe() {
  local home
  [ ! -L "$1/bin" ] && [ ! -L "$1/bin/orca-ide" ] || return 1
  [ -f "$1/bin/orca-ide" ] && [ -x "$1/bin/orca-ide" ] || return 1
  home="$(mktemp -d "$WORK/probe.XXXXXXXX")" || return 1
  env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 \
    timeout -k 5 90 /usr/bin/python3 -I /opt/orca-ha/scripts/start_orca.py --launch "$1" --help >"$WORK/help" 2>&1 &&
    grep -qw -- --refuse-public "$WORK/help" &&
    env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 \
      timeout -k 5 90 "$1/bin/orca-ide" serve --help >"$WORK/help" 2>&1 &&
    grep -qw -- --refuse-public "$WORK/help"
}

# Only set a failed fallback aside once another server has passed its check.
# Keep its files for inspection in case the probe failed transiently.
check_fallback() {
  local quarantine
  if [ -d "$PREVIOUS" ] && ! probe "$PREVIOUS"; then
    quarantine="$(mktemp -d "${TARGET_DIR}.install.XXXXXXXX")"
    mv -T "$PREVIOUS" "$quarantine/previous"
    log "WARNING: previous server failed its check and was set aside in $quarantine/previous"
  fi
}

STAMP="$TARGET_DIR/.orca-server-version"
if [ ! -f "$STAMP" ] && [ "$TARGET_DIR" = /data/orca-server ]; then
  STAMP=/data/.orca-server-version
fi
INSTALLED="$(cat "$STAMP" 2>/dev/null || true)"
if [ "$INSTALLED" = "$VERSION" ]; then
  # Older installs lack a verified archive marker. Refresh them once.
  if [ "$(cat "$TARGET_DIR/.orca-server-sha256" 2>/dev/null || true)" = "$EXPECTED" ] &&
      probe "$TARGET_DIR"; then
    check_fallback
    log "Orca ${VERSION} (${ARCH}) is already installed"
    exit 0
  fi
  log "cached Orca ${VERSION} needs verification, reinstalling the pinned bundle"
elif [[ "$INSTALLED" =~ ^[0-9]+(\.[0-9]+)*$ ]] &&
    [ "$(printf '%s\n' "$VERSION" "$INSTALLED" | sort -V | tail -1)" = "$INSTALLED" ]; then
  probe "$TARGET_DIR" || die "newer Orca ${INSTALLED} failed its check, refusing downgrade"
  check_fallback
  log "keeping newer Orca ${INSTALLED}, skipping downgrade to ${VERSION}"
  exit 0
fi

ARCHIVE="orca-server-linux-${ARCH}.tar.gz"
log "Downloading ${BASE}/${ARCHIVE}"
curl -fsSL --connect-timeout 15 --max-time 900 --retry 3 --retry-delay 5 \
  -o "${WORK}/${ARCHIVE}" "${BASE}/${ARCHIVE}" || die "archive download failed"
curl -fsSL --connect-timeout 15 --max-time 60 --retry 3 \
  -o "$WORK/sums" "${BASE}/orca-server-sha256sums.txt" || die "checksum download failed"

# Check only the exact archive, never arbitrary paths from the remote list.
awk -v file="$ARCHIVE" -v expected="$EXPECTED" '
  $2 == file || $2 == "*" file {
    if (NF != 2 || tolower($1) != expected) exit 1
    count++
  }
  END { if (count != 1) exit 1 }
' "$WORK/sums" || die "missing, ambiguous or mismatched release checksum"
printf '%s  %s\n' "$EXPECTED" "$ARCHIVE" > "$WORK/check"
( cd "$WORK" && sha256sum --check --strict check ) || die "checksum verification failed"

mkdir "$WORK/new"
tar -xzf "$WORK/$ARCHIVE" -C "$WORK/new" --strip-components=1 --no-same-owner
printf '%s\n' "$VERSION" > "$WORK/new/.orca-server-version"
printf '%s\n' "$EXPECTED" > "$WORK/new/.orca-server-sha256"
probe "$WORK/new" || die "server failed its pre-install check or lacks --refuse-public"
check_fallback
displaced="$WORK/displaced"
if [ -d "$TARGET_DIR" ]; then
  # Never replace a pending fallback with an unconfirmed or damaged build.
  if [ ! -d "$PREVIOUS" ] && [ "$INSTALLED" != "$VERSION" ] && probe "$TARGET_DIR"; then
    displaced="$PREVIOUS"
  fi
  mv -T "$TARGET_DIR" "$displaced"
fi
if ! mv -T "$WORK/new" "$TARGET_DIR"; then
  if [ -d "$displaced" ]; then mv -T "$displaced" "$TARGET_DIR"; fi
  die "failed to activate Orca"
fi
log "Orca ${VERSION} installed in ${TARGET_DIR}"
