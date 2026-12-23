<img src="orca_ade/logo.png" width="350" alt="Orca for Home Assistant">

# Orca ADE for Home Assistant

[![Validate](https://github.com/Romichli/homeassistant-orca/actions/workflows/validate.yaml/badge.svg?branch=main)](https://github.com/Romichli/homeassistant-orca/actions/workflows/validate.yaml)
[![App version](https://img.shields.io/badge/dynamic/yaml?url=https%3A%2F%2Fraw.githubusercontent.com%2FRomichli%2Fhomeassistant-orca%2Fmain%2Forca_ade%2Fconfig.yaml&query=%24.version&label=App&color=blue)](orca_ade/CHANGELOG.md)
[![Orca version](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FRomichli%2Fhomeassistant-orca%2Fmain%2Forca_ade%2Forca-checksums.json&query=%24.version&label=Orca&color=4c6ef5)](https://github.com/stablyai/orca/releases)
[![Architectures](https://img.shields.io/badge/arch-amd64%20%7C%20aarch64-success)](#install)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Run [Orca](https://orca.dev/) on Home Assistant OS. Pair your phone or desktop
to work on projects, review automations and run coding agents while your
computer is off. The optional [Orca browser](orca_ade/DOCS.md#experimental-orca-browser)
streams web pages to the paired mobile app while the desktop is off. Agents can
control tabs through the local Orca CLI. Run [the browser check](orca_ade/DOCS.md#browser-automation)
from a registered workspace to test the connection. The server has no web
interface for connecting to Orca.

[Install](#install) · [First start](#first-start) · [User guide](orca_ade/DOCS.md) ·
[Troubleshooting](orca_ade/DOCS.md#troubleshooting) · [Changelog](orca_ade/CHANGELOG.md)

## Security

**Only install this app if you trust your agents and paired devices with
administrator access to your home.** Agents run as root in the container.
They have Home Assistant Core administrator access and can change live
configuration and shared files. AppArmor is disabled. Keep Protection mode on.

Make an [encrypted backup](orca_ade/DOCS.md#backup-and-recovery) first.
Use a private network or [Relay](orca_ade/DOCS.md#relay). Never forward TCP
port **6768** to the internet. Keep links, QR codes and logs private.

## Install

You need Home Assistant OS on **amd64** or **aarch64** with **Supervisor
2026.07.1 or later**, outbound internet, free disk space and an
[Orca client](https://orca.dev/). Supervisor downloads the prebuilt image
for the app version and your host architecture. Version 1.4.320-1 uses the
[original public image](https://github.com/rboeters/homeassistant-orca/pkgs/container/homeassistant-orca).
Later releases use the Romichli package after publication approval. The first start still downloads
the Orca server and selected agents. Allow several minutes for these downloads.
Choose one method. Only one installation can use port 6768. Update an
existing installation from its own app page to keep its data.

### Moving an existing installation

If you installed Orca from the original repository, read the
[migration and rollback guide](MIGRATION.md) first. The new URL creates
a separate app. Keep the original installation for its private data.

### Repository installation

Use the buttons below in order. The repository is public. You do not need
a GitHub account or access token to install the app.

1. Add the repository and confirm the URL in Home Assistant.

   [![Add the Orca repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FRomichli%2Fhomeassistant-orca)

2. Wait for the app catalog to refresh. Open **Orca ADE (headless)** and
   select **Install**.

   [![Open Orca ADE in Home Assistant](https://my.home-assistant.io/badges/supervisor_app.svg)](https://my.home-assistant.io/redirect/supervisor_app/?app=7df2a34e_orca_ade)

If the buttons do not open your instance, go to **Settings → Apps → Install
app**. Open the menu, select **Repositories** and add the exact URL below.
Then find **Orca ADE (headless)** under **Orca ADE for Home Assistant**.

```text
https://github.com/Romichli/homeassistant-orca
```

Home Assistant derives the app ID from the repository URL. A different URL
can give the app a different ID. Open existing installations and manually
copied apps from the app catalog.

### Local installation

1. On your workstation, [download the source](https://github.com/Romichli/homeassistant-orca/archive/refs/heads/main.zip)
   and extract it. Copy the contents of `orca_ade/` to `/local_apps/orca_ade/` on
   the host. Older tools expose this as `/addons/orca_ade/`. The folder must
   contain `config.yaml` and `Dockerfile` directly.
2. Open **Settings → Apps → Install app**. Choose **Check for updates** from
   the menu and find **Orca ADE (headless)** under **Local apps**.
3. Select **Install**. For updates, replace the files in the same folder and
   check for updates again.

A local copy also uses the published image. To test changes to the Dockerfile
or runtime scripts, remove the `image:` line from your local `config.yaml`
before installing or rebuilding. Keep that change out of the repository.

## First start

1. In **Configuration**, select the agents you trust. New installs offer
   OpenCode, Pi and Codex by default. You can start with one agent.
   Restart the app after changing **Agent CLIs** to update the choices for new workspaces.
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

## Using Orca

- [Choose an agent and sign in](orca_ade/DOCS.md#agents-and-sign-in).
  Claude Code is optional. Bring your own accounts.
- [Enable local speech models](orca_ade/DOCS.md#local-speech-models) to
  transcribe phone dictation on the Home Assistant host with Whisper or Parakeet.
- [Pair another device or replace a phone](orca_ade/DOCS.md#pairing).
- [Configure Home Assistant tools and agent instructions](orca_ade/DOCS.md#home-assistant-access).
- [Back up and restore your projects](orca_ade/DOCS.md#backup-and-recovery).
  Include **Share** for projects in `/share/projects`.

## Support and licensing

Use the [issue forms](https://github.com/Romichli/homeassistant-orca/issues/new/choose)
with the app version, architecture and steps using sample data. Report
vulnerabilities and leaks [privately](SECURITY.md).

The [MIT license](LICENSE) covers this wrapper. See [third-party notices](orca_ade/licenses/README.md)
and [Orca service terms](https://orca.dev/terms). Review
[Anthropic's terms](https://code.claude.com/docs/en/legal-and-compliance)
before enabling Claude Code. This project is independent of Stably AI,
the Open Home Foundation and the agent vendors.

The badges track validation and the app and Orca versions on `main`.
Renovate proposes [dependency updates](RELEASING.md#dependency-updates).
See [release approval](RELEASING.md#automated-upstream-releases) and [pinned versions](VERSIONS.md).
