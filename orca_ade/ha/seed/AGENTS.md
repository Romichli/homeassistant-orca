# Your shared instructions for every agent

Write your own rules here. They are appended to the bundled Home Assistant
guidance and loaded by every agent (Pi, Claude Code, Codex, OpenCode).

Examples:

- My lights are named `light.<room>_<fixture>`.
- Always put new automations in `packages/<topic>.yaml`.
- Before editing light groups, read `/config/AGENTS.md` and `DECISIONS.md`.

Do not put secrets here: use `env_vars` in the app configuration.
