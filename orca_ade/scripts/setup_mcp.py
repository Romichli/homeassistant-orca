"""Add missing Home Assistant MCP entries and retire inline Supervisor headers."""
import json
from pathlib import Path
import re
import sys
import tempfile
import tomllib

HOME = Path.home()
ENV_HEADER = "Bearer ${SUPERVISOR_TOKEN}"
OPENCODE_HEADER = "Bearer {env:SUPERVISOR_TOKEN}"


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return result


def update_json(text, section, defaults, create):
    data = json.loads(text or "{}", object_pairs_hook=unique_keys)
    if not isinstance(data, dict) or not isinstance(data.get(section, {}), dict):
        raise ValueError("Invalid MCP configuration")
    servers = data.setdefault(section, {})
    if "homeassistant" not in servers:
        if not create:
            return None
        servers["homeassistant"] = defaults
    else:
        # Only a literal bearer at the original Supervisor endpoint is a
        # legacy credential. Preserve custom URLs, expressions and all options.
        entry = servers["homeassistant"]
        if not isinstance(entry, dict) or entry.get("url") != defaults["url"]:
            return None
        headers = entry.get("headers")
        auth = headers.get("Authorization") if isinstance(headers, dict) else None
        if not isinstance(auth, str) or not re.fullmatch(r"Bearer [A-Za-z0-9._~+/-]+=*", auth):
            return None
        headers["Authorization"] = defaults["headers"]["Authorization"]
    return json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def update_codex(text, url):
    servers = tomllib.loads(text).get("mcp_servers", {})
    if not isinstance(servers, dict) or "homeassistant" in servers:
        return None
    candidate = text + f'''
# added by the Orca ADE app (Home Assistant MCP server)
[mcp_servers.homeassistant]
url = "{url}"
bearer_token_env_var = "SUPERVISOR_TOKEN"
'''
    # Inline tables cannot be extended by appending another table.
    tomllib.loads(candidate)
    return candidate


def configure(client, relative, update, *args):
    path = HOME / relative
    try:
        if path.resolve() != path or (path.exists() and not path.is_file()):
            raise ValueError("Unsafe configuration path")
        text = path.read_bytes().decode("utf-8") if path.exists() else ""
        updated = update(text, *args)
        if updated is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write privately beside the destination for an atomic replacement.
        tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
        pending = Path(tmp.name)
        try:
            with tmp:
                tmp.write(updated.encode("utf-8"))
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    except (OSError, ValueError, RuntimeError):
        # Parse errors and paths may include user configuration.
        print(f"[orca-ade] WARNING: skipped {client} MCP configuration, check {relative} privately")


def main(url, detected, *agents):
    online = detected == "true"
    common = {"url": url, "headers": {"Authorization": ENV_HEADER}}
    configure("Pi", ".pi/agent/mcp.json", update_json, "mcpServers",
              common, online and "pi" in agents)
    configure("Claude Code", ".claude.json", update_json, "mcpServers",
              {**common, "type": "http"}, online)
    configure("OpenCode", ".config/opencode/opencode.json", update_json, "mcp",
              {"type": "remote", "oauth": False, "url": url, "enabled": True,
               "headers": {"Authorization": OPENCODE_HEADER}}, online)
    if online:
        configure("Codex", ".codex/config.toml", update_codex, url)


if __name__ == "__main__":
    main(*sys.argv[1:])
