# Upstream versions

The Orca row tracks the Dockerfile. Agent versions match the installer pins in the same commit.

| Component | Package | Pinned |
|---|---|---|
| Orca server | `stablyai/orca` | `1.4.321` |
| opencode | `opencode-ai` | `1.19.6` |
| pi | `@earendil-works/pi-coding-agent` | `1.10.0` |
| claude | `@anthropic-ai/claude-code` | `2.1.353` |
| codex | `@openai/codex` | `0.179.0` |

## Local speech recognizer (optional)

Installed at runtime only when `enable_local_speech` is enabled, by
`orca_ade/scripts/install-speech.sh`. The native packages are per-architecture.

| Component | Package | Pinned |
|---|---|---|
| transcribe-cpp bindings | `transcribe-cpp` | `0.6.0` |
| native library (x64) | `@transcribe-cpp/linux-x64-cpu-vulkan` | `0.6.0` |
| native library (arm64) | `@transcribe-cpp/linux-arm64-cpu-vulkan` | `0.6.0` |
| koffi FFI | `koffi` | `3.5.1` |
| koffi native (x64) | `@koromix/koffi-linux-x64` | `3.5.1` |
| koffi native (arm64) | `@koromix/koffi-linux-arm64` | `3.5.1` |
