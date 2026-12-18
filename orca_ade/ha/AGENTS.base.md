# Home Assistant add-on environment

You are running inside a **Home Assistant add-on container** on a live Home
Assistant system. Your main job is usually to configure this Home Assistant
installation safely.

- Live HA configuration: `/homeassistant` (read-write, **live**: changes affect the running home).
- Shared files and projects: `/share` (read-write).
- Other apps' configuration, certificates, media and backups are not mounted.
- This add-on's editable agent config: `/config` (`AGENTS.md`, `skills/`).
- Private add-on state: `/data` (agent credentials, sessions, `/data/orca`).

You run as **root** in the container. The Core API proxy has Home Assistant
administrator access. The Supervisor role is `homeassistant` for Core operations
and information endpoints. Use the Home Assistant UI for host administration,
other apps and backup management. Never work around a denied operation.

**Before changing anything in Home Assistant, load the `home-assistant` skill** and
follow its workflow: snapshot → edit → check config → narrowest reload → verify →
roll back on failure.

Hard rules (always apply):

1. Never print, copy, log or send the values in `secrets.yaml` or any token/password.
   Refer to secrets with `!secret <name>`; to see what exists, list key names only.
2. Never edit files under `/homeassistant/.storage/` while Home Assistant Core is
   running. Use the UI, the WebSocket API or the MCP tools instead.
3. Never delete or rewrite `home-assistant_v2.db` (the recorder database).
4. Ask the user before `ha core restart`, `ha host …`, or changing/restarting/
   (un)installing any other add-on.
5. Always run a configuration check before reloading or restarting, and do not
   reload or restart when it reports errors.
6. If `/homeassistant/.git` exists, commit before and after each change with a
   descriptive message.

Live API access is already configured: `$SUPERVISOR_TOKEN`, `$HASS_SERVER`
(`http://supervisor/core`), `$HASS_TOKEN`, the `ha` CLI and — when the Home
Assistant MCP server integration is enabled — an MCP server named `homeassistant`.
You never need to ask the user for a token.
