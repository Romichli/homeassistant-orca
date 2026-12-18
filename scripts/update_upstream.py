#!/usr/bin/env python3
"""Check upstream without writing files, or apply a strictly newer release."""
import argparse
import json
import os
import pathlib
import re
import sys
import urllib.request

REPO = pathlib.Path(__file__).resolve().parent.parent
DOCKERFILE = REPO / "orca_ade" / "Dockerfile"
CONFIG = REPO / "orca_ade" / "config.yaml"
CHECKSUMS = REPO / "orca_ade" / "orca-checksums.json"
ARCHES = ("x64", "arm64")
VERSIONS = REPO / "VERSIONS.md"
README = REPO / "README.md"
CHANGELOG = REPO / "orca_ade" / "CHANGELOG.md"
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
PKGS = {
    "opencode": "opencode-ai",
    "pi": "@earendil-works/pi-coding-agent",
    "claude": "@anthropic-ai/claude-code",
    "codex": "@openai/codex",
    "dsh": "@deepseek-ai/dsh",
}


def get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "homeassistant-orca"})
    token = os.environ.get("GH_TOKEN")
    if token and req.host == "api.github.com":
        req.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def single(pattern: str, text: str) -> str:
    matches = re.findall(pattern, text, re.M)
    if len(matches) != 1:
        sys.exit(f"Expected exactly one match for {pattern}")
    return matches[0]


def upstream_checksums(version: str) -> dict[str, str]:
    release = get(f"https://api.github.com/repos/stablyai/orca/releases/tags/v{version}")
    if release.get("tag_name") != f"v{version}" or release.get("draft") or release.get("prerelease"):
        sys.exit("Expected the requested stable Orca release")
    url = f"https://github.com/stablyai/orca/releases/download/v{version}/orca-server-sha256sums.txt"
    with urllib.request.urlopen(url, timeout=30) as response:
        rows = [line.split() for line in response.read().decode("utf-8").splitlines()]
    result = {"version": version}
    for arch in ARCHES:
        name = f"orca-server-linux-{arch}.tar.gz"
        assets = [a.get("digest") for a in release["assets"] if a.get("name") == name]
        matches = [row for row in rows if len(row) >= 2 and row[1] in (name, "*" + name)]
        if len(matches) != 1 or len(matches[0]) != 2:
            sys.exit(f"Missing, ambiguous or malformed checksum for {name}")
        digest = matches[0][0].lower()
        if not re.fullmatch("[0-9a-f]{64}", digest) or assets != [f"sha256:{digest}"]:
            sys.exit(f"Invalid or inconsistent GitHub asset digest for {name}")
        result[arch] = digest
    return result


def verify_checksums(version: str) -> None:
    def unique_keys(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Duplicate checksum key")
        return data

    try:
        values = json.loads(CHECKSUMS.read_text(), object_pairs_hook=unique_keys)
        if (isinstance(values, dict) and set(values) == {"version", *ARCHES} and values["version"] == version
                and all(re.fullmatch("[0-9a-f]{64}", values[arch]) for arch in ARCHES)):
            return
    except (OSError, ValueError, TypeError, KeyError):
        pass
    sys.exit("Missing, malformed or inconsistent orca-checksums.json")


def pins() -> tuple[str, str]:
    docker = DOCKERFILE.read_text()
    current = single(r"^ARG ORCA_VERSION=(.*)$", docker)
    if not re.fullmatch(VERSION, current) or not re.search(
        r"^FROM .+\n(?:.*\n)*?ARG ORCA_VERSION=", docker, re.M
    ):
        sys.exit("Invalid or misplaced ORCA_VERSION pin")
    app = single(r'^version: "([^"]+)"$', CONFIG.read_text())
    row = single(r"^\| Orca server \| `stablyai/orca` \| `([^`]+)` \|$", VERSIONS.read_text())
    if row != current or not re.fullmatch(re.escape(current) + r"-[1-9][0-9]*", app):
        sys.exit("Inconsistent Dockerfile, config.yaml or VERSIONS.md")
    verify_checksums(current)
    return current, app


def npm_latest(pkg: str, previous: str) -> str:
    try:
        version = get("https://registry.npmjs.org/" + pkg.replace("/", "%2F") + "/latest")["version"]
        if re.fullmatch(VERSION + r"(?:[-+][0-9A-Za-z.+-]+)?", version):
            return version
    except (OSError, ValueError, TypeError, KeyError):
        pass
    print(f"Could not refresh {pkg}, retaining previous version", file=sys.stderr)
    return previous


def apply(current: str, app: str, latest: str, checksums: dict[str, str]) -> None:
    new = f"{latest}-1"
    versions = VERSIONS.read_text().replace(f"`stablyai/orca` | `{current}`", f"`stablyai/orca` | `{latest}`")
    for name, pkg in PKGS.items():
        prefix = f"| {name} | `{pkg}` | "
        old = single("^" + re.escape(prefix) + r"`([^`]+)` \|$", versions)
        versions = versions.replace(prefix + f"`{old}`", prefix + f"`{npm_latest(pkg, old)}`")
    readme = README.read_text().replace(f"version-{app.replace('-', '--')}-blue", f"version-{latest}--1-blue")
    readme = readme.replace(f"Orca-{current}-4c6ef5", f"Orca-{latest}-4c6ef5")
    notes = CHANGELOG.read_text()
    if not notes.startswith("# Changelog\n") or f"\n## {new}\n" in notes:
        sys.exit("Invalid changelog or duplicate release")
    entry = f"\n## {new}\n\n- Update Orca to {latest} after the compatibility smoke test.\n"
    CHANGELOG.write_text(notes.replace("# Changelog\n", "# Changelog\n" + entry, 1))
    CHECKSUMS.write_text(json.dumps(checksums, indent=2) + "\n")
    README.write_text(readme)
    VERSIONS.write_text(versions)
    CONFIG.write_text(CONFIG.read_text().replace(f'version: "{app}"', f'version: "{new}"', 1))
    DOCKERFILE.write_text(DOCKERFILE.read_text().replace(f"ARG ORCA_VERSION={current}", f"ARG ORCA_VERSION={latest}", 1))
    if pins() != (latest, new):
        sys.exit("Failed to update all pins")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true", help="Check local pins without network access")
    parser.add_argument("--expected-checksums", help="Require the exact JSON checksums used for smoke tests")
    args = parser.parse_args()
    if args.expected_checksums is not None and not args.apply:
        parser.error("--expected-checksums requires --apply")
    current, app = pins()
    if args.verify:
        print(f"version={app}\norca={current}")
        return
    latest = os.environ.get("NEW_ORCA")
    if latest is None:
        latest = get("https://api.github.com/repos/stablyai/orca/releases/latest").get("tag_name")
    if not isinstance(latest, str) or not re.fullmatch("v?" + VERSION, latest):
        sys.exit("Expected a stable Orca release tag")
    latest = latest.removeprefix("v")
    update = tuple(map(int, latest.split("."))) > tuple(map(int, current.split(".")))
    if not update:
        if args.apply:
            sys.exit("Refusing to downgrade or reset the current app revision")
        print(f"current={current}\nlatest={latest}\nupdate=false")
        return
    checksums = upstream_checksums(latest)
    if args.apply:
        if args.expected_checksums is not None and args.expected_checksums != json.dumps(checksums):
            sys.exit("Orca checksums changed after the smoke tests")
        apply(current, app, latest, checksums)
        print(f"Applied app version {latest}-1")
    else:
        print(f"current={current}\nlatest={latest}\nupdate=true\nchecksums={json.dumps(checksums)}")


if __name__ == "__main__":
    main()
