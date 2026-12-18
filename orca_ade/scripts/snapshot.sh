#!/usr/bin/env bash
# Called only when git_snapshot is enabled. Keep the user's index intact.
set -euo pipefail

cd "${1:?missing configuration directory}"
log() { printf '[orca-ade] git_snapshot: %s\n' "$*"; }
if ! git config --global --get-all safe.directory | grep -Fx -- "$PWD" >/dev/null; then
  git config --global --add safe.directory "$PWD"
fi
if [ ! -e .git ]; then
  git init -q -b main
  log "initialized repository"
fi

if [ -L .gitignore ]; then
  log "refusing to write through a .gitignore symlink"
  exit 1
fi

# The same list drives both .gitignore and explicit Git path exclusions.
# Ignore rules alone do not protect tracked files or override nested rules.
protected=(
  secrets.yaml secrets.yml .storage .cloud deps tts __pycache__ .ssh
  'secrets.yaml.*' 'secrets.yml.*' 'secrets.yaml~' 'secrets.yml~' '.secrets.yaml.*' '.secrets.yml.*'
  '*.db' '*.db-*' '*.sqlite' '*.sqlite-*' '*.sqlite3' '*.sqlite3-*'
  'home-assistant.log*' .HA_VERSION .ha_run.lock
  'id_*' '*.pem' '*.key' '*.p12' '*.pfx' '*.p8' '*.ppk' '*.keytab' '*.ovpn'
  '*.keystore' '*.jks' '*.kdbx' '*.kdb' .gnupg .password-store
  .env '.env.*' .envrc '*.token' .htpasswd .netrc _netrc .npmrc .pypirc
  .git-credentials .gitconfig .config/git/credentials .config/gh .config/gcloud
  .aws .kube .docker .azure
  auth.json token.json tokens.json credentials.json credentials.yaml credentials.yml
  'client_secret*.json' 'service-account*.json'
)
exclude=()
for pattern in "${protected[@]}"; do
  exclude+=(":(exclude,glob,icase)**/$pattern" ":(exclude,glob,icase)**/$pattern/**")
done

# Stage in a disposable index so failed staging or commits leave no partial
# snapshot in the user's index. Update the real index only on success.
index="$(git rev-parse --git-path index)"
tmp="$(mktemp -d "$(dirname "$index")/orca-snapshot.XXXXXXXX")"
trap 'rm -rf "$tmp"' EXIT
(set -C; : > "$index.lock")
trap 'rm -f "$index.lock"; rm -rf "$tmp"' EXIT
# Avoid committing anyone else's staged work, including during merges.
if ! git diff --cached --quiet; then
  log "pending index changes, skipping snapshot"
  exit 0
fi
for operation in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-apply rebase-merge sequencer; do
  if [ -e "$(git rev-parse --git-path "$operation")" ]; then
    log "another Git operation is in progress, skipping snapshot"
    exit 0
  fi
done

marker='# managed by the Orca ADE app (git_snapshot v3)'
if ! grep -Fxq "$marker" .gitignore 2>/dev/null; then
  # Append only missing rules, preserving earlier blocks and local edits.
  rules=()
  for pattern in "${protected[@]}"; do
    # Git anchors ignore rules containing a slash to the .gitignore directory.
    if [[ "$pattern" == */* ]]; then pattern="**/$pattern"; fi
    if ! grep -Fxq -- "$pattern" .gitignore 2>/dev/null; then
      rules+=("$pattern")
    fi
  done
  printf '\n%s\n' "$marker" >> .gitignore
  if [ "${#rules[@]}" -gt 0 ]; then printf '%s\n' "${rules[@]}" >> .gitignore; fi
fi

if [ -f "$index" ]; then cp "$index" "$tmp/index"; fi
export GIT_INDEX_FILE="$tmp/index"
git add -A -- . "${exclude[@]}"
if git diff --cached --quiet; then exit 0; fi
git -c user.name="${GIT_AUTHOR_NAME:-Orca Agent}" \
    -c user.email="${GIT_AUTHOR_EMAIL:-orca-agent@homeassistant.local}" \
    commit -qm "snapshot before app start"
mv "$tmp/index" "$index"
log "committed changes"
