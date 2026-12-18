---
name: home-assistant
description: Inspect and operate a live Home Assistant installation from the Orca app. Use for entities, automations, dashboards, YAML, logs, configuration checks, reloads and Core restarts.
---

# Home Assistant

## Identify the target and available tools

- `/homeassistant` is the live Core configuration. Follow `!include` and
  `packages:` to the owning file. The app's `/config` contains agent instructions
  and skills. Shared files and projects live in `/share`.
- Check which tools the current client exposes for the `homeassistant` MCP
  server. Inspect their descriptions and input schemas before use. Tools vary
  by installation and client. For inspection, use read-only operations.
- If MCP is unavailable or lacks a capability, use the authorized Core API
  or `ha` CLI for the requested task. Stop on permission denials. Never work
  around a restriction or enable additional access on your own.
- The Core proxy acts as an administrator. The Supervisor role is
  `homeassistant`. Use the Home Assistant UI for backups, host management and
  other apps. Ask before a Core restart, host operations or changes to other apps.

## Inspect without exposing credentials

Use the existing environment. Never print, copy, log or send passwords,
tokens, pairing links or values from `secrets.yaml`. Reference secrets by
`!secret <name>`. Keep shell tracing off and filter API and log output before
displaying it. For example, to check a known entity in Bash:

```bash
set -o pipefail
curl -q --noproxy supervisor -fsS -H @- "$HASS_SERVER/api/states/$entity_id" \
  <<<"Authorization: Bearer $HASS_TOKEN" | jq '{entity_id, state}'
```

Check real IDs and available actions before making changes. Use
`GET /api/services` for service discovery and the Core WebSocket API for
registries and dashboards. Never edit `/homeassistant/.storage/` while Core
runs. Never delete or rewrite `home-assistant_v2.db`.

## Change configuration safely

1. Inspect the current state and make a rollback plan. If `/homeassistant/.git`
   exists, commit a scoped snapshot before editing. Review paths for sensitive
   data and preserve unrelated staged and unstaged work. For risky changes,
   confirm a recent backup is available.
2. Make the smallest change in the owning file or through the appropriate API.
3. Run `ha core check` before any reload or restart. If validation fails or
   cannot run, stop before applying changes. Undo only your own edits and
   check again. Report any remaining errors.
4. Reload only the affected domain if needed, for example `automation.reload`
   or `script.reload`. Ask before `ha core restart` if a reload cannot apply
   the change.
5. Read the resulting state back and check relevant, redacted Core logs.
   Avoid triggering real devices just to test a change. On failure, restore
   the prior configuration, validate it before reloading and verify recovery.
   On success, commit the scoped result if the configuration is under Git.
