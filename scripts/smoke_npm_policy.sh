#!/usr/bin/env bash
# Exercise the image's npm with a local dependency whose script must never run.
set -euo pipefail
installer="${1:-/opt/orca-ha/scripts/install-agents.sh}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work"/{bin,child/package,parent/package,prefix/bin,prefix/lib/node_modules}

cat > "$work/child/package/package.json" <<'JSON'
{"name":"unreviewed-child","version":"1.0.0","scripts":{"postinstall":"touch $HOME/script-ran"}}
JSON
tar -czf "$work/child.tgz" -C "$work/child" package
printf '{"name":"test-parent","version":"1.0.0","dependencies":{"unreviewed-child":"file:%s/child.tgz"}}\n' \
  "$work" > "$work/parent/package/package.json"
tar -czf "$work/parent.tgz" -C "$work/parent" package

# Substitute only the package source. Keep the actual installer policy flags.
cat > "$work/bin/npm" <<'SH'
#!/usr/bin/env bash
set -eu
[[ "$1" == install && "$2" == -g && "$3" == opencode-ai@* ]]
exec "$REAL_NPM" install -g "$HOME/parent.tgz" --offline "${@:4}"
SH
chmod +x "$work/bin/npm"
env -i HOME="$work" PATH="$work/bin:$PATH" REAL_NPM="$(command -v npm)" \
  NPM_CONFIG_PREFIX="$work/prefix" bash "$installer" opencode >/dev/null
state="$work/.cache/orca-install"
test ! -e "$work/script-ran"
test ! -e "$state/opencode.updated"
grep -q 'ESTRICTALLOWSCRIPTS' "$state/opencode.log"
grep -q 'unreviewed-child' "$state/opencode.log"
echo "npm blocked the unreviewed install script"
