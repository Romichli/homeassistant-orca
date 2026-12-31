# Orca ADE (headless) — Home Assistant app

Connect to the Orca server from your desktop or phone. The client runs on
your device and the agents run on your Home Assistant host.

[First start](#first-start) · [Options](#options) · [Pairing](#pairing) ·
[Backup and recovery](#backup-and-recovery) · [Troubleshooting](#troubleshooting)

## Before you start

Use Home Assistant OS on **amd64** or **aarch64** with **Supervisor 2026.07.1
or later** and a desktop or mobile [Orca client](https://orca.dev/).
Supervisor provides the app's own `/config` folder through the
[`app_config` mapping](https://github.com/home-assistant/supervisor/releases/tag/2026.07.1).
Use the Orca client to connect and open [browser tabs](#experimental-orca-browser).
The server needs outbound internet for its first downloads. See the [installation guide](https://github.com/Romichli/homeassistant-orca#install)
if you are reading this before installation.

Review the [permissions](#security) and make a backup. Agents have administrator
access to Home Assistant Core and can change live configuration and shared
files. AppArmor is disabled. Keep Protection mode on. Never expose TCP port **6768** to the internet.

### Disk space and time

Supervisor downloads the versioned app image from GitHub Container Registry
(`ghcr.io`). To keep your data and pairings, update the existing installation
from its app page.

Allow several minutes for the image, server and agent downloads. Keep several
GiB free for the image, npm cache and temporary copies during upgrades.
On one amd64 test host the unpacked server used about 183 MiB. Separate
fresh installs of Pi with its extensions and Codex used about 404 MiB and
583 MiB respectively, including their npm caches. These examples exclude
the container image, OpenCode, projects and backups. Actual usage varies.

## First start

1. In **Configuration**, select the agents you trust. New installs offer
   OpenCode, Pi and Codex by default. You can start with one agent.
2. Leave **Show pairing link at startup** on. For a phone, keep **Mobile
   pairing** on. For desktop, turn **Mobile pairing** off. Save the settings.
3. Start the app and open **Log** privately. The app verifies the Orca
   download and installs the selected agents. Wait for `Orca server ready`.
4. On mobile, scan the pairing QR code in Orca. On desktop, paste the private
   link into **Settings → Remote Orca Servers → Add server**.
5. Sign in to your chosen agent. Start with a test project in
   `/share/projects` before letting an agent edit `/homeassistant`.

After pairing, turn off **Show pairing link at startup** (`show_pairing_on_start`),
save and restart the app. Orca will stop creating startup links. Paired devices
keep their access. Keep earlier logs, links and QR codes private.

### Start with one agent

To try Codex on a phone, choose these settings in **Configuration**.
In YAML mode, merge these fields into your existing options. Save before
starting the app. For desktop change `mobile_pairing` to `false`.

```yaml
install_agents:
  - codex
pairing_address: auto
show_pairing_on_start: true
mobile_pairing: true
git_snapshot: false
extra_args: []
```

After [signing in](#agents-and-sign-in), create a project in
`/share/projects/orca-test` and ask the agent to create a README there.
Check the result in the client. This keeps your first task away from live
configuration. Agents still have [administrator access](#security).

## Options

| Option | Default | Effect |
|---|---|---|
| `pairing_address` | `auto` | Use a host IPv4 address from Supervisor, preferring the primary interface. If unavailable, the server starts without a link. Set a reachable LAN or Tailscale IP manually. |
| `show_pairing_on_start` | `true` | Create a pairing link in the startup log. Turn off after pairing to start with `--no-pairing` and skip address detection. |
| `enable_browser` | `false` | Download the verified Electron package for [browser streaming](#experimental-orca-browser) to a paired phone. Restarting clears the browser profile. |
| `enable_local_speech` | `false` | Install the recognizer (about 70 MB) for [local speech models](#local-speech-models) such as Whisper and Parakeet. |
| `mobile_pairing` | `true` | Choose a phone QR code and link (on) or a desktop link (off) when startup pairing is enabled. |
| `install_agents` | `[opencode, pi, codex]` | Agent CLIs to install and enable in Orca. Add `claude` for Claude Code. |
| `git_snapshot` | `false` | Commit changes in `/homeassistant` at app startup. Review files for embedded secrets first. |
| `env_vars` | `[]` | Extra environment variables for daemon and agents (e.g. `ANTHROPIC_API_KEY`, `GH_TOKEN`). Only names are logged. |
| `terminal_memory_max` | — | Optional per-terminal cap (needs cgroup v2; usually unavailable in containers). |
| `extra_args` | `[]` | Additional server arguments, one per item. An existing `--no-pairing` overrides both pairing switches. Remove it to use the switches. |

Save and restart the app to apply changes. The app pins the Orca version.
Leave `extra_args` empty for normal use. Set the advertised host with
`pairing_address`. The app accepts `--project-root` followed by an absolute
path, `--grant-desktop-control` for desktop pairing only, and the legacy
`--no-pairing`, `--mobile-pairing` and `--refuse-public` switches. Remove
manual pairing flags to use the switches in Configuration. Unsupported or
conflicting arguments stop startup before installation.

## Experimental Orca browser

1. Allow space for both the app image and the browser. After installation
   leave at least 4 GiB free before starting with the browser enabled.
   The image includes GTK and Xvfb. Electron downloads only when enabled
   (about 253 MiB cached, plus approximately 793 MiB unpacked on amd64).
2. In **Configuration**, enable **Orca browser (experimental)**. Save and
   restart this app. Keep phone pairing on for the first connection.
3. Look for `Orca browser streaming ready` in the app log. Connect with
   Orca on the phone and open a browser tab in a workspace. The host
   renders the page, so the desktop can stay off.
4. To return to the headless server, switch the option off and restart.
   The app discards the temporary browser profile on restart, including
   cookies, logins and downloads. The verified installer stays cached.

Use trusted pages. The browser has a dedicated unprivileged user, a private
virtual display and no Home Assistant mounts or agent environment. It shares
the app network and can reach local services. Paired agents retain their
usual administrator access. The browser is separate from Home Assistant's
web interface. Do not forward the app port to the internet.

A download, checksum, storage or sandbox failure can leave Orca running
without browser tabs. Check the log, space and network first. The browser
needs unprivileged user namespaces. Keep Protection mode and the Chromium
sandbox enabled. A conflicting native orca-ide executable stops startup
to prevent running the wrong program as root.

### Browser automation

From the root of a project open in this Orca instance, run
`orca-browser-check --debug`. It opens an offline page in a new tab, reads
the button, clicks it, checks that **Test** changes to **123** and closes
that tab. Run it in the agent session to test that session's access.

For regular tasks use `orca tab create --environment local --worktree "path:$PWD" --url https://example.org --json`.
Use the returned `result.browserPageId` with `orca snapshot --environment local --page ID --interactive`
and `orca click --environment local --page ID --element @e1` (replace both
the ID and the example reference). For a tab already open on the phone,
find the matching ID with `orca tab list --environment local --worktree "path:$PWD" --json`.
Avoid sharing the output, which can include private URLs.

- `runtime_access_denied` with `EPERM` means the session cannot reach Orca's
  socket. The agent can request approval for individual commands. If approval
  is unavailable, run the check in this app's own Orca workspace terminal.
  Approval for the check only covers the check.
- `browser_unavailable` means the server has no available browser. Check
  the app instance, option and startup log.
- `selector_not_found` means Orca could not match the workspace directory.
  Check `orca worktree ps --environment local` for the registered path.

The bundled `agent-browser --session` command starts a separate daemon
and looks for its own Chrome. Its debug log may report a socket bind
failure before Chrome is even selected. The managed browser uses a private
display. Leave `DISPLAY` unset and let Orca call `browser-launcher` internally.

## Local speech models

Orca can transcribe phone dictation on the Home Assistant host. The
`enable_local_speech` option is off by default.

1. Allow about 70 MB for the recognizer and 46–886 MB for each model.
2. In **Configuration**, enable **Local speech models**. Save and restart.
   The app installs the pinned transcribe-cpp recognizer and native libraries
   in `/data/orca-speech`.
3. In the Orca mobile app, open dictation settings and choose a local model
   such as Whisper Tiny, Parakeet or SenseVoice. Orca downloads the selected
   model to `/data/orca/.config/orca/speech-models` on the host.

Start with Whisper Tiny on slower hosts. Transcription uses the CPU and
larger models can take longer. If installation fails, Orca starts without
local speech and retries on the next start.

Disabling the option keeps downloaded files on disk. Backups exclude both
the recognizer and models. After a restore, the app reinstalls the recognizer
if enabled. Download your chosen models again in the mobile app.

## Backup and recovery

1. Pause agent work. In **Settings → System → Backups**, create an encrypted
   backup including **Orca ADE (headless)** for settings, credentials,
   sessions and `/config`. Include **Share** for `/share/projects` and
   **Home Assistant** for `/homeassistant`.
2. Confirm that the backup completed at the intended locations. Keep an
   off-host copy and store the [backup emergency kit](https://www.home-assistant.io/more-info/backup-emergency-kit)
   separately in a safe place. You need its key to restore encrypted data.
3. To recover, preserve any newer work first. Restore the app and select
   only the additional folders you need. Restoring those folders can
   overwrite changes made since the backup.
4. Allow outbound downloads for the [excluded files](#persistence). Check
   for `Orca server ready` and agent warnings. Reinstall any extra global
   npm tools. Verify your project files and test an agent. Review restored
   device access and provider credentials, especially after an incident.

### Automatic server recovery

The app starts the installed `orcad` directly with its verified Node runtime.
It leaves any alternative server builds in the profile untouched. Neither
automatic updates nor update requests from paired devices can switch the
running server. Use Home Assistant to update the app. The Orca CLI remains
available for pairing and management.

- At startup the app checks the archive digest marker, the installed launcher
  and its support for `--refuse-public`. An older installation without a
  digest marker needs internet access for a one-time download. A failed
  check of the pinned version triggers a verified download of that same
  version. The installer refuses a downgrade when a
  newer version is installed. Download or verification failures stop startup
  before replacement. Check connectivity, the pinned release and free space.
- An upgrade temporarily needs room for both servers and the download.
  The app keeps the previous compatible server until the new process reports
  `Orca server ready` and accepts a TCP connection on port 6768. If it exits
  early or fails to become ready within three minutes, the app logs a warning,
  restores the previous server and starts it once with the same options.
  Restarting the app retries the pinned version. Stopping the app during the
  check preserves the fallback for the next start.
- Recovery covers the server files only. It leaves the app version, agent
  installations, settings and projects in place. First installs and restores
  without a previous server have no fallback. If the previous copy fails its
  check, the installer first checks a working replacement and then sets the
  failed copy aside under `/data/orca-server.install.*/previous`. This copy
  uses disk space and is excluded from backups. The log shows its location.
  Verify the running server and your backup before removing that copy.
  A crash after readiness follows the normal Home Assistant watchdog behavior.

## Uninstall

Save work, confirm your [backup](#backup-and-recovery) and revoke unwanted
[device access](#pairing). Revoke provider keys and sessions separately at
each provider. Stop the app and select **Uninstall** on its Home Assistant
app page. This removes private app data in `/data`. Projects under `/share`
and changes to `/homeassistant` remain. Remove the repository from the app
catalog if you no longer use it. Keep old backups private.

## Home Assistant access

The app can read and write these directories.

| Path | Access | What |
|---|---|---|
| `/homeassistant` | rw | Live HA configuration |
| `/config` | rw | This app's editable agent config (`AGENTS.md`, `skills/`) |
| `/share` | rw | Shared files, projects (`/share/projects`) |

It exports `SUPERVISOR_TOKEN`, `HASS_SERVER=http://supervisor/core`,
`HASS_TOKEN`, ships the `ha` CLI (Supervisor role `homeassistant`), bundles the `home-assistant`
skill and writes combined instructions to every agent's global file
(`~/.claude/CLAUDE.md`, `~/.pi/agent/AGENTS.md`, `~/.codex/AGENTS.md`,
`~/.config/opencode/AGENTS.md`). Skills from `/config/skills` override bundled
ones.

When the Home Assistant **Model Context Protocol Server** integration is
detected, the app adds a missing `homeassistant` MCP entry for Claude Code,
Codex, OpenCode and, when selected, Pi. Each client reads the Supervisor
token from its environment. To keep a connection off across restarts,
disable it in the client. Deleting the entry allows the app to recreate it.

The bundled skill asks agents to check the tools available in their current
client. If MCP is unavailable, the Core API and CLI remain available for
authorized tasks. Disabling MCP alone does not remove administrator access.

At startup the app replaces literal Bearer credentials in the
`homeassistant` entry for `http://supervisor/core/api/mcp` in Pi, Claude Code
and OpenCode with environment references. This also works when Core is
offline or Pi is no longer selected. Custom URLs, variable references and
other settings stay intact. The app skips invalid or symlinked files and
logs a warning. Keep older backups private as they may contain credentials.

## Agents and sign-in

Choose **Agent CLIs** (`install_agents`), save and restart the app. At each
start the app enables the selected launchers and disables the other launchers
from this list in the active Orca profile. This overrides manual changes to
these switches in Orca. Claude Agent Teams follows Claude Code. An empty
list disables all five launchers. Other agents keep their Orca settings.

Wait for `Orca agent selection verified` in the app log, then reopen the
new workspace dialog. The selection applies to new sessions. Deselecting
an agent stops managed installs and keeps files, sign-ins and terminal
commands available. Failed installs retry on the next start. See
`/data/orca/.cache/orca-install/` for private logs.

Use `env_vars` for agent settings. These take precedence over a private
`/data/orca/agent.env` file (mode 600, one `KEY=VALUE` per line). Configure
Git access with `gh auth login` or SSH settings in `/data/orca/.ssh/config`.

| Agent | Sign in or configure |
|---|---|
| Codex (`codex`) | In Orca use **Accounts → Codex → Add account**. Alternatively run `codex login` in the server terminal and select **System default**. |
| Claude Code (`claude`) | Review the [terms](#licensing-and-accounts) before enabling it. Use **Accounts → Claude → Add account**, or start `claude` and enter `/login` with **System default** selected. |
| OpenCode (`opencode`) | Start `opencode` and use `/connect` to choose a provider. |
| Pi (`pi`) | Start `pi` and use `/login` to choose a provider, or provide an API key through `env_vars`. Review the [default extensions](#pi-defaults). |

Managed CLI versions update when their package pins change. Credentials
persist in the app. Treat every selected tool as trusted with every key
you provide to the app.

## Pairing

Treat a pairing URL or QR code like a password. For the first device, follow
[First start](#first-start). With startup links off, you can still pair another
device without restarting the server. Run the matching command
in a terminal inside the connected Orca client. Replace `<ip>` with the host's
reachable LAN or Tailscale address.

| Device | Command |
|---|---|
| Desktop | `orca pair --address <ip>` |
| Phone | `orca pair --mobile --address <ip>` |

### Replacing a device or recovering access

- **New phone or desktop** — Pair the new device first and test that it
  reconnects. In a terminal on the server, run `orca pair devices` to list
  devices and access links. Run `orca pair revoke <id>` for the old device
  and check the list again.
- **No connected client** — In the Home Assistant app configuration, enable
  **Show pairing link at startup**, remove `--no-pairing` from `extra_args`
  and select the correct **Mobile pairing** setting. Set `pairing_address`
  manually if needed. Save, restart and open **Log** privately. Pair, then
  turn startup links off again and restart.
- **Lost device or exposed link** — Revoke the affected device or link ID
  immediately from a trusted server terminal. Revoke any unknown devices
  too. Run `orca pair --mobile --rotate` for a fresh phone link or
  `orca pair --rotate` for desktop. Keep the replacement private.
  Rotation leaves paired devices connected. Turning startup pairing off
  leaves earlier links valid. If you suspect active misuse, stop the app
  and follow the [security policy](https://github.com/Romichli/homeassistant-orca/blob/main/SECURITY.md).

Run these commands inside the app as the account running Orca. A local
terminal on your laptop controls a different server.

## Relay

Relay uses an outbound connection. You can connect from outside your home
without opening a router port.

1. In an Orca terminal on the server, run `orca auth login` and approve the
   sign-in in a browser.
2. Run `orca pair --mobile --relay` and pair the phone privately.

## Persistence

| Path | Survives update | Included in HA backups | Survives uninstall |
|---|---|---|---|
| `/data/orca` (HOME, credentials, sessions) | ✅ | ✅ | ❌ |
| `/share/projects` (repos) | ✅ | With Share | ✅ |
| `/homeassistant` | ✅ | With Home Assistant | ✅ |

The app backup excludes `/data/orca-server`, its rollback and temporary
upgrade directories, global npm installs (`~/.npm-global`), `~/.cache`,
`~/.npm/_cacache`, `~/.npm/_logs`, `/data/orca-speech` and
`~/.config/orca/speech-models`. These exclusions apply only at those locations.
A project under `~/projects/orca-server` or a skill under
`/config/skills/orca-server` stays in the app backup. A new backup is needed
to include files that older backups omitted.

Choose the folder when adding a project. Repositories in `/share/projects`
survive an uninstall and can be shared over Samba. Terminals start in `$HOME` (`/data/orca`).

## Security

- Only pair devices you trust with **administrator access** to your home.
  Agents run as root inside the container. They can read and write the live
  configuration, this app's data and the entire shared folder. Agent instructions
  guide their behavior and provide no technical isolation.
- The [Supervisor role](https://developers.home-assistant.io/docs/apps/security/)
  `homeassistant` allows Core management and information endpoints, including
  LAN address discovery. The separate Core API proxy grants Home Assistant
  administrator rights even with this narrower Supervisor role.
- The app enforces `--refuse-public` at startup. Never forward port 6768 to the
  internet. Use LAN, Tailscale or outbound Relay. After pairing, turn off
  `show_pairing_on_start` and restart the app. Review and
  [revoke old links and devices](#replacing-a-device-or-recovering-access).
- API keys in the app configuration or `env_vars` live in `/data/options.json`
  and are part of HA backups. The startup script logs variable names only.
- With `git_snapshot: true`, the app makes local commits in `/homeassistant`
  at startup. It skips pending staged work and appends missing ignore rules
  to `.gitignore` when the rule set changes. The [snapshot script](https://github.com/Romichli/homeassistant-orca/blob/main/orca_ade/scripts/snapshot.sh)
  also excludes matching paths directly from staging, including tracked files
  and files re-included by nested ignore rules. Examples include `secrets.yaml`,
  `.storage`, `.git-credentials`, `.netrc`, `.npmrc` and common private key files.
  Review your files first. The filter cannot detect embedded credentials or
  remove secrets from history. Keep independent backups.
- Treat app logs, backups and agent sessions as private. If exposed, revoke
  affected devices and rotate provider keys at the provider before replacing
  them in the app. Never paste a full log into an issue.

## Supply chain notes

- The image includes the pinned SHA-256 digests of the x64 and arm64 Orca
  archives. Before extraction the installer checks that the release lists
  the selected archive exactly once, that its digest matches the pin and
  that the downloaded bytes match that digest. A missing or inconsistent
  checksum stops installation. The app records the verified archive digest
  alongside the server for reuse on restart. This marker does not verify
  individual files after extraction. The image build also checks the
  SHA-256 digest of the Home Assistant CLI.
- The app installs exact npm versions of the selected CLIs and, for Pi, the
  initial extensions. See [install-agents.sh](https://github.com/Romichli/homeassistant-orca/blob/main/orca_ade/scripts/install-agents.sh)
  for versions and allowed installation scripts. Managed installs disable npm
  install scripts for Pi and Codex. For OpenCode and Claude Code, npm rejects
  the installation if a package outside the approved
  list requires an install script. Report repeated failures with the agent
  name and app version. Transitive dependencies can change. Agents may also
  update themselves.
- Managed installs use a minimal environment. Installers still run as root
  with access to mounted files. Select only agents you trust.

## Pi defaults

When Pi is selected, the app offers five packages on first install.
They are `@juicesharp/rpiv-todo`, `@juicesharp/rpiv-ask-user-question`,
`pi-subagents`, `pi-provider-litellm` and `pi-web-access`. Remove a package
with `pi remove npm:<name>` in an Orca terminal. The app records successful
installs in `/data/orca/.pi-defaults-offered` so removed defaults stay removed.

## Limitations

- Use the Orca client for the interface and voice features. The app has no
  Home Assistant ingress panel.
- Check the TCP watchdog status in Home Assistant before relying on automatic
  recovery. Starting at boot is a separate setting.
- Edit `/config/AGENTS.md` to change your instructions. The app regenerates the
  agent files at startup and saves changed copies in `/data/orca/.orca-backups/`.
- Per-terminal memory limits require systemd and cgroup support that may be
  unavailable in the container.
- AppArmor is disabled. Keep Protection mode enabled.

## Troubleshooting

| Symptom | What to check |
|---|---|
| App missing from Local apps | Check that `config.yaml` sits directly inside the app folder, then check for updates. Look for an error under **Settings → System → Logs → Supervisor**. |
| Image download fails | Check Supervisor logs, free space and outbound HTTPS access to GitHub Container Registry. Refresh the app catalog and retry. The public image requires no GitHub credentials. |
| Server stops before it is ready | Check free space, outbound access to GitHub and whether another app uses port 6768. If verification fails, retry with the pinned release. Keep checksum verification enabled. |
| Conflicting `extra_args` | Clear `extra_args`, save and restart. Use the built-in address and pairing switches. |
| No usable host IPv4 address | Enter the host LAN or Tailscale IP in `pairing_address` and restart. Existing clients can still reconnect without a new link. |
| Previous server restored | Check space, network and the pinned release before restarting to retry. The app revision stays the same during server recovery. |
| No pairing code | Enable `show_pairing_on_start`, remove `--no-pairing` from `extra_args`, choose the client with `mobile_pairing`, save and restart the app. |
| Link opens but cannot connect | Set `pairing_address` to the host's reachable LAN or Tailscale IP. Verify private network access to TCP 6768 and pair again. |
| Agent missing after startup | Check **Agent CLIs** and look for `Orca agent selection verified`. This confirms launcher settings only. If installation failed, check npm connectivity and the private install log, then restart the app to retry. |
| Claude sign-in stalls | Select `claude`, restart the app, run `claude` in an Orca terminal and use `/login`. Choose **System default** in Accounts. |
| Home Assistant MCP server missing | Enable the **Model Context Protocol Server** integration and restart the app. The Core API remains available without MCP. |

For a bug report, give the app revision, host architecture and steps using
sample data. Keep logs, screenshots, QR codes and configuration files private.
Follow the [security policy](https://github.com/Romichli/homeassistant-orca/blob/main/SECURITY.md)
for vulnerabilities.

## Versioning

The app version combines the Orca version and an app revision. For example,
`1.4.313-2` uses Orca `1.4.313` with app revision 2. A new Orca version starts
at revision 1. App-only changes increment the revision.

## Licensing and accounts

This independent community app is not affiliated with or endorsed by Stably AI,
the Open Home Foundation or the agent vendors. The MIT license covers the
wrapper. See the [third-party notices](https://github.com/Romichli/homeassistant-orca/blob/main/orca_ade/licenses/README.md) for software in the image and
packages downloaded on your host. [Orca online services](https://orca.dev/terms),
including Relay, have separate terms.

Claude Code is optional and disabled by default.
Review [Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance)
before adding `claude` to `install_agents`. Each user authenticates directly
with their own credentials. No subscription or API credits are included.
Additional conditions apply to products and services that preinstall or run it.
