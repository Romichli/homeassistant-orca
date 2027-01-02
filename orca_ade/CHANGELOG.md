# Changelog

## 1.4.330-1

- Update to [Orca 1.4.330](https://github.com/stablyai/orca/releases/tag/v1.4.330).

## 1.4.329-1

- Update to [Orca 1.4.329](https://github.com/stablyai/orca/releases/tag/v1.4.329).

## 1.4.328-1

- Update to [Orca 1.4.328](https://github.com/stablyai/orca/releases/tag/v1.4.328).

## 1.4.327-1

- Update to [Orca 1.4.327](https://github.com/stablyai/orca/releases/tag/v1.4.327).

## 1.4.326-1

- Update to [Orca 1.4.326](https://github.com/stablyai/orca/releases/tag/v1.4.326).

## 1.4.324-2

- Update Pi to 1.12.0, Claude Code to 2.1.358, Codex to 0.180.0 and the `pi-provider-litellm` extension to 5.1.0.

## 1.4.324-1

- Update to [Orca 1.4.324](https://github.com/stablyai/orca/releases/tag/v1.4.324).

## 1.4.323-1

- Update to [Orca 1.4.323](https://github.com/stablyai/orca/releases/tag/v1.4.323).

## 1.4.322-1

- Update to [Orca 1.4.322](https://github.com/stablyai/orca/releases/tag/v1.4.322).

## 1.4.321-3

- Fix missing Whisper and Parakeet models in the mobile app when **Local speech models** is enabled. Turning the option off hides local models and keeps existing downloads.

## 1.4.321-2

- Enable **Local speech models** to transcribe phone dictation on the Home Assistant host with Whisper, Parakeet or SenseVoice. The option is off by default. Choose models to download in the mobile app. Backups exclude the recognizer and downloaded models.

## 1.4.321-1

- Update to [Orca 1.4.321](https://github.com/stablyai/orca/releases/tag/v1.4.321).

## 1.4.320-2

- Publish amd64 and arm64 images through GitHub Container Registry.
- Check release metadata for private information while preserving SPDX and SLSA records.

## 1.4.320-1

- Update to [Orca 1.4.320](https://github.com/stablyai/orca/releases/tag/v1.4.320).

## 1.4.319-1

- Update to [Orca 1.4.319](https://github.com/stablyai/orca/releases/tag/v1.4.319).

## 1.4.318-5

- Remove the DeepSeek-specific `deepseek_api_key` and `deepseek_base_url` options and the `dsh` (DeepSeek Harness) agent from the configuration. Sign in to OpenCode or Pi with their own provider login, or provide API keys through `env_vars`.

## 1.4.318-4

- Stream an Orca browser tab to a paired phone while your desktop is off. Enable **Orca browser (experimental)** in the app configuration and restart to download the verified browser package. The option is off by default.
- Run the browser under a separate user with a temporary profile. Restarting the app clears browser logins and downloads.
- Let agents control browser tabs through the local Orca CLI. Run `orca-browser-check --debug` in a registered workspace to test a button click and diagnose socket access.

## 1.4.318-1

- Update to [Orca 1.4.318](https://github.com/stablyai/orca/releases/tag/v1.4.318).

## 1.4.316-1

- Update to [Orca 1.4.316](https://github.com/stablyai/orca/releases/tag/v1.4.316).

## 1.4.314-3

- Apply the Agent CLIs selection to new Orca workspaces and sessions at each app start. Deselecting Claude Code also hides Claude Agent Teams. Installed files and accounts are preserved.
- Include third-party notices for the JavaScript bundled with Corepack and Yarn Classic.

## 1.4.314-2

- Include additional license notices for the Node.js base image and bundled npm dependencies.
- Check both platform images against their package inventories and collect the corresponding Debian sources before distribution.
- Keep the bundled Orca version at 1.4.314. Repository installs can now download the verified image from GitHub Container Registry.

## 1.4.314-1

- Update to [Orca 1.4.314](https://github.com/stablyai/orca/releases/tag/v1.4.314).

## 1.4.313-10

- Use the `app_config` mapping introduced in Supervisor 2026.07.1.
  Update Supervisor before installing if you run an older version.
  Existing installations keep their files and instructions in `/config`.
- Show live validation status and version badges in the public README.

## 1.4.313-9

Initial release of Orca ADE for Home Assistant.

- Run Orca on Home Assistant OS and connect from a desktop or phone.
- Choose from OpenCode, Pi, Codex, Claude Code and DeepSeek Harness.
- Work on shared projects and manage Home Assistant with the built-in
  Home Assistant skill and optional MCP integration.
- Turn off startup pairing links after connecting your devices.
- Verify Orca downloads and automatically restore the previous compatible
  server if an upgrade fails to start.

**Before installing**, make a backup. Agents have administrator access to
Home Assistant Core. Keep TCP port 6768 off the public internet.
