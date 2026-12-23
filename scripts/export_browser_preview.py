#!/usr/bin/env python3
"""Export a separate local Home Assistant test app from committed source."""
from pathlib import Path
import subprocess
import sys
import zipfile

import yaml


ROOT = Path(__file__).resolve().parents[1]
SLUG = "orca_browser_preview"
TITLE = "Orca ADE (browser preview)"
PORT = 6769


def local_file(name, data):
    if name == "config.yaml":
        manifest = yaml.safe_load(data)
        owner = "rboeters" if manifest["version"] == "1.4.320-1" else "romichli"
        if (manifest.pop("image") != f"ghcr.io/{owner}/homeassistant-orca"
                or manifest["slug"] != "orca_ade" or manifest["ports"] != {"6768/tcp": 6768}):
            raise ValueError("Check upstream app identity and network settings")
        manifest.update(name=TITLE, slug=SLUG, stage="experimental", boot="manual",
                        ports={f"{PORT}/tcp": PORT}, watchdog=f"tcp://[HOST]:[PORT:{PORT}]",
                        ports_description={f"{PORT}/tcp": manifest["ports_description"]["6768/tcp"]})
        manifest["options"]["install_agents"] = []
        manifest["backup_exclude"] = [s.replace("*_orca_ade/", f"*_{SLUG}/")
                                      for s in manifest["backup_exclude"]]
        return yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True).encode()
    if name == "Dockerfile":
        # A local Supervisor build must use the same pinned Node base as CI.
        base, sep, body = data.partition(b"\nFROM ${BUILD_FROM}\n")
        if not sep or not base.startswith(b"ARG BUILD_FROM=node:"):
            raise ValueError("Check upstream base image")
        data = b"FROM " + base.removeprefix(b"ARG BUILD_FROM=") + b"\n" + body
        return data.replace(b"EXPOSE 6768\n", f"EXPOSE {PORT}\n".encode())
    if name == "run.sh":
        return data.replace(b"\nPORT=6768\n", f"\nPORT={PORT}\n".encode())
    if name == "scripts/smoke_serve.sh":
        return (data.replace(b"/dev/tcp/127.0.0.1/6768", f"/dev/tcp/127.0.0.1/{PORT}".encode())
                    .replace(b"TCP port 6768", f"TCP port {PORT}".encode()))
    if name in {"DOCS.md", "README.md"} or name.startswith("translations/"):
        data = data.replace(b"6768", str(PORT).encode()).replace(b"Orca ADE (headless)", TITLE.encode())
    if name == "DOCS.md":
        start = data.index(b"Supervisor downloads the versioned app image")
        end = data.index(b"Allow several minutes", start)
        data = (data[:start] + b"Supervisor builds this preview locally from the included Dockerfile.\n\n"
                + data[end:])
        data = data.replace(b"New installs offer\n   OpenCode, Pi and Codex by default.",
                            b"No agents are selected by default.")
        data = data.replace(b"`[opencode, pi, codex]`", b"`[]`")
    if name == "README.md":
        data = data.replace(b"Orca, OpenCode, Pi and Codex by default.", b"Orca only by default.")
    if name in {"DOCS.md", "README.md"}:
        data = (f"# {TITLE}\n\n"
                "Experimental local build. Leave the stable app installed. This copy uses a separate "
                "profile but shares Home Assistant access and projects. Select any agents you need "
                "and enable **Orca browser (experimental)**. Save and start the app. When the log "
                f"shows `Orca browser streaming ready`, pair your phone on port {PORT}. "
                "Keep the port private. Browser logins expire on restart.\n\n").encode() + data.split(b"\n\n", 1)[1]
    return data


def export(output):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    revision = git("rev-parse", "HEAD").decode().strip()
    names = git("ls-tree", "-r", "--name-only", revision, "orca_ade").decode().splitlines()
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.comment = revision.encode()
        for filename in sorted(names):
            name = filename.removeprefix("orca_ade/")
            data = git("show", f"{revision}:{filename}")
            archive.writestr(f"{SLUG}/{name}", local_file(name, data))


if __name__ == "__main__":
    export(sys.argv[1])
