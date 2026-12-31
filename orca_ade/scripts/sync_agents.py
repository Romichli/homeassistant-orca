"""Apply the app's CLI selection through the local Orca launch settings API."""
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time


# Claude Agent Teams uses the same executable as Claude Code.
LAUNCHERS = {
    "claude": "claude",
    "claude-agent-teams": "claude",
    "opencode": "opencode",
    "codex": "codex",
    "pi": "pi",
}


def request_local(directory, method, params=None):
    """Use only the current server's private Unix socket, never a network endpoint."""
    metadata = directory / "orca-runtime.json"
    if metadata.resolve() != metadata:
        raise ValueError("Unsafe metadata path")
    runtime = json.loads(metadata.read_bytes())
    endpoint = next((t["endpoint"] for t in runtime["transports"] if t["kind"] == "unix"), None)
    if not endpoint:
        raise ValueError("Missing local transport")
    path = Path(endpoint)
    if path.parent != directory or path.is_symlink():
        raise ValueError("Unsafe socket path")

    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(path))
        peer = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, _ = struct.unpack("3i", peer)
        if pid != runtime["pid"] or uid != os.getuid():
            raise ValueError("Unexpected Orca process")
        request = dict(id="app", method=method, authToken=runtime["authToken"])
        if params is not None:
            request["params"] = params
        client.sendall((json.dumps(request) + "\n").encode())
        with client.makefile("rb") as stream:
            reply = json.loads(stream.readline(1024 * 1024))
    if reply.get("id") != request["id"] or reply.get("ok") is not True:
        # Expose only this fixed refusal, never arbitrary server diagnostics.
        if reply.get("id") == request["id"] and "remote_update_manual_required" in (reply.get("error") or {}).values():
            raise ValueError("remote_update_manual_required")
        raise ValueError("Orca rejected the local request")
    return reply["result"]


def launch_settings(directory, agent=None, enabled=None):
    if agent is None:
        result = request_local(directory, "settings.getAgentLaunch")
    else:
        result = request_local(directory, "settings.mutateAgentLaunch",
                               dict(type="availability", agent=agent, enabled=enabled))
    disabled = result["settings"]["disabledTuiAgents"]
    if not isinstance(disabled, list) or not all(isinstance(item, str) for item in disabled):
        raise ValueError("Unexpected launch settings")
    return set(disabled)


def sync(directory, selected):
    if not selected <= set(LAUNCHERS.values()):
        raise ValueError("Unknown CLI")
    disabled = launch_settings(directory)
    desired = {agent for agent, cli in LAUNCHERS.items() if cli not in selected}
    # Change individual switches so unrelated settings survive concurrent edits.
    for agent in desired - disabled:
        launch_settings(directory, agent, False)
    for agent in (disabled & LAUNCHERS.keys()) - desired:
        launch_settings(directory, agent, True)
    if launch_settings(directory) & LAUNCHERS.keys() != desired:
        raise ValueError("Orca did not apply the selection")


def main(parent, selected):
    directory = Path.home() / ".config/orca"
    deadline = time.monotonic() + 180
    while os.getppid() == parent and time.monotonic() < deadline:
        try:
            sync(directory, selected)
        except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, json.JSONDecodeError):
            # A prior server's metadata may still be present during startup.
            time.sleep(0.5)
            continue
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
            # Never include runtime metadata or a settings response in the log.
            break
        print("[orca-ade] Orca agent selection verified")
        return 0
    if os.getppid() == parent:
        print("[orca-ade] WARNING: could not verify agent selection. Check Orca agent settings.")
    return 1


def check_browser(parent):
    deadline = time.monotonic() + 150
    while os.getppid() == parent and time.monotonic() < deadline:
        try:
            status = request_local(Path.home() / ".config/orca", "status.get")
            if {"browser.headless.v1", "browser.screencast.v1"} <= set(status["capabilities"]):
                print("[orca-ade] Orca browser streaming ready")
                return 0
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        time.sleep(2)
    if os.getppid() == parent:
        print("[orca-ade] WARNING: browser streaming unavailable. Check sandbox support.")
    return 1


if __name__ == "__main__":
    if sys.argv[1] == "--browser":
        sys.exit(check_browser(int(sys.argv[2])))
    sys.exit(main(int(sys.argv[1]), set(sys.argv[2:])))
