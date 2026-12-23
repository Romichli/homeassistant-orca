# AGENTS.md — repository guide for AI coding agents

This repository is a **Home Assistant app** (formerly add-on) that runs
[Orca](https://github.com/stablyai/orca) headless. Everything in code, comments,
log messages, workflow strings and new changelog entries must be **English**.

## Layout

| Path | Purpose |
|---|---|
| `orca_ade/config.yaml` | HA app manifest (maps, options, schema, ports, permissions) |
| `orca_ade/Dockerfile` | Image: `node:24-bookworm-slim` + `ha` CLI + `gh` + bubblewrap |
| `orca_ade/run.sh` | Startup script: agents, env, `/config` seed, skills/AGENTS, MCP wiring, git snapshot, pairing address, `orca-ide serve` |
| `orca_ade/install-orca.sh` | Downloads, sha256-verifies and unpacks the Orca server into `/data` (never downgrades silently) |
| `orca_ade/orca-checksums.json` | Pinned Orca version and SHA-256 digests for the x64 and arm64 Linux archives |
| `orca_ade/scripts/pairing_address.py` | Selects a host IPv4 address from Supervisor for startup pairing |
| `orca_ade/scripts/start_orca.py` | Confirms an upgrade after server readiness and TCP connectivity or restores the previous server once |
| `orca_ade/ha/` | Bundled `home-assistant` skill, `AGENTS.base.md`, `/config/AGENTS.md` seed |
| `orca_ade/scripts/smoke_serve.sh` | In-image smoke test (installs server, checks flags, waits for "Orca server ready") |
| `orca_ade/scripts/setup_mcp.py` | Adds missing MCP entries and replaces old inline Supervisor credentials with environment references |
| `scripts/smoke_agents.sh` | Installs and checks all five agent CLIs in a disposable amd64 container |
| `scripts/smoke_npm_policy.sh` | Verifies that npm blocks unreviewed dependency scripts offline |
| `orca_ade/translations/*.yaml` | 21 UI locales; every file must have the same keys as `config.yaml` `schema` |
| `renovate.json` | Dependency updates, including the proposed Orca tag in `.github/orca-version` |
| `scripts/update_upstream.py` | Verify the selected Orca release and stage tested pins with `--apply` |
| `.github/workflows/` | `validate.yaml` and `auto-update.yaml` share read-only `build.yaml`. GHCR publishing requires production approval via `publish-image.yaml` |
| `VERSIONS.md` | Pinned Orca version and agent CLI versions matching the installer |

## Invariants (enforced by CI — do not break)

1. **Version consistency**: `ARG ORCA_VERSION` appears **after** `FROM` in the
   Dockerfile and equals the Orca row in `VERSIONS.md`. The app version in
   `config.yaml` is `<orca-version>-<revision>` (e.g. `1.4.313-1`); the prefix always equals `ARG ORCA_VERSION`. A new Orca release resets the revision to `-1`; add-on-only fixes bump `-2`, `-3`, …
2. **Translations**: every `translations/*.yaml` has exactly the keys in
   `config.yaml: schema` (plus `network:`). Add a new option => add it to all
   locale files.
3. **No Dutch** in `orca_ade/*.sh`, `orca_ade/Dockerfile`, `orca_ade/config.yaml`,
   `.github/workflows/*.yaml`, `scripts/*.py` (comments, logs, messages).
4. **Fail closed**: each downloaded Orca archive must match the checked-in
   digest and its unique entry in `orca-server-sha256sums.txt`. Never commit secrets (`secrets.yaml`, `.storage`,
   `*.db`, private keys).
5. **Shell quality**: `bash -n`, `shellcheck -S warning`, `actionlint` must pass.
6. **Smoke parity**: the smoke test in both `validate.yaml` and `auto-update.yaml`
   must start Orca with the same flags `run.sh` uses (`--port`, `--bind 0.0.0.0`,
   `--pairing-address`, `--mobile-pairing`). `--mobile-pairing` requires
   `--bind 0.0.0.0`.
7. **Release flow**: `auto-update.yaml` runs only after the smoke test passes;
   failures must open or update an issue; the release commit is built via
   `workflow_call` with the bump commit SHA as `ref` (never rely on a
   `GITHUB_TOKEN` tag push to trigger a workflow). Pin external actions to
   full commit SHAs and record the corresponding version in a comment.
8. **Prebuilt images**: use `image: "ghcr.io/romichli/homeassistant-orca"`
   for new releases. Keep the original public image only for 1.4.320-1. Keep image names
   untagged. Never advance the catalog to a version without verified anonymous
   downloads for both architectures. Only the environment-protected
   `publish-image.yaml` workflow may request package write access, log in to
   GHCR or promote `latest`. Publication requires explicit opt-in for each
   candidate. Follow [RELEASING.md](RELEASING.md) for all new versions.

## Branch workflow

`main` is the only permanent branch. Home Assistant reads the published app
version from `orca_ade/config.yaml` on `main`. Never delete or force-push
`main`.

1. Fetch `origin` and fast-forward local `main` to `origin/main` before
   starting new work. Preserve local changes and investigate any divergence.
2. Create a short-lived branch from current `main`. Use `feature/<name>`
   for new functionality, `fix/<name>` for fixes, `ci/<name>` for workflows
   and builds, and `docs/<name>` for documentation. Test changes before
   merging. Land workflow changes on `main` before preparing a candidate.
3. For an app revision, create `release-candidate/<version>` from current
   `main`. Include the tested changes, version bump and changelog. Reserve
   `orca-ci/<version>/<run>-<attempt>` for automated upstream updates.
4. Follow [RELEASING.md](RELEASING.md). Keep the candidate unchanged during
   testing and approval, and keep both branches unchanged during publication.
   Only the release workflow may fast-forward `main` to the new app version
   after manual production approval and public download checks for both
   architectures.
5. After integration, fetch again and verify that each branch tip is in
   `origin/main` before deleting the completed branch locally and on GitHub.
   For release candidates, also verify that the release is stable and
   `v<version>` points to the candidate commit. Preserve all release tags.
   Once the release is stable, the workflow deletes only its matching remote
   `release-candidate/` or `orca-ci/` branch if the tip still matches the
   approved commit. Check any cleanup warning before intervening. Run
   `git fetch --prune origin` to refresh remote references in local clones.

## Local checks

The offline tests use PyYAML to read the app manifest.

```bash
for f in orca_ade/*.sh orca_ade/scripts/*.sh scripts/*.sh; do bash -n "$f" || exit 1; done
shellcheck -S warning orca_ade/*.sh orca_ade/scripts/*.sh scripts/*.sh
actionlint
python3 -m py_compile scripts/*.py orca_ade/scripts/*.py tests/*.py
python3 -m unittest discover -s tests -v
```

Docker build + smoke (optional, slow):

```bash
docker buildx build ./orca_ade --platform linux/amd64 --load -t orca-ade-dev
docker run --rm --entrypoint bash orca-ade-dev /opt/orca-ha/scripts/smoke_serve.sh
docker run --rm -i --network none --entrypoint bash orca-ade-dev -s < scripts/smoke_npm_policy.sh
docker run --rm -i --entrypoint bash orca-ade-dev -s < scripts/smoke_agents.sh
```

## How to change things

- **New option**: `config.yaml` (`options` + `schema`) → all `translations/*.yaml`
  → `run.sh` (read with `opt`/`opt_raw`/`opt_bool`, never log secrets) → docs
  (`README.md`, `orca_ade/DOCS.md`).
- **New agent CLI**: add to `install_agents` list in `config.yaml`, add
  a pinned spec and script policy in `orca_ade/scripts/install-agents.sh`, then
  update `VERSIONS.md`, the license inventory and documentation.
- **App-only release**: increase the revision in `config.yaml` (e.g.
  1.4.313-1 → 1.4.313-2) and update the app changelog. The README badges
  read the version fields from the manifest and archive pins on main.
- **Orca version bump**: Renovate merges minor and patch targets in
  `.github/orca-version` after PR checks pass. Review major upgrades manually.
  After merge, `auto-update.yaml` verifies and tests that tag before staging
  the Dockerfile, manifest, archive pins, version table and changelog for approval.

## Security expectations

Agents in the running app execute as root with HA config write access, a Core
administrator token and Supervisor `homeassistant` role. Keep `apparmor: false` documented, never
add `--allow-public` by default, never print tokens or `secrets.yaml` values, and
never merge code that writes secrets to disk unencrypted without `chmod 600`.
