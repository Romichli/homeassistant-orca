#!/usr/bin/env python3
"""Verify the selected target or apply the tested Orca release."""
import argparse
import hashlib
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
IMAGE = "ghcr.io/romichli/homeassistant-orca"
ARCHES = ("x64", "arm64")
VERSIONS = REPO / "VERSIONS.md"
CHANGELOG = REPO / "orca_ade" / "CHANGELOG.md"
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
TARGET = REPO / ".github" / "orca-version"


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


def upstream_checksums(version: str, release=None) -> dict:
    if release is None:
        release = get(f"https://api.github.com/repos/stablyai/orca/releases/tags/v{version}")
    if release.get("tag_name") != f"v{version}" or release.get("draft") or release.get("prerelease"):
        sys.exit("Expected the requested stable Orca release")
    url = f"https://github.com/stablyai/orca/releases/download/v{version}/orca-server-sha256sums.txt"
    with urllib.request.urlopen(url, timeout=30) as response:
        raw = response.read(65537)
    sums = [a["digest"] for a in release["assets"] if a["name"] == "orca-server-sha256sums.txt"]
    if len(raw) > 65536 or sums != ["sha256:" + hashlib.sha256(raw).hexdigest()]:
        sys.exit("Invalid or inconsistent checksum file digest")
    rows = [line.split() for line in raw.decode("utf-8").splitlines()]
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
    result["browser"] = {}
    for arch in ("amd64", "arm64"):
        name = f"orca-ide_{version}_{arch}.deb"
        digests = [a.get("digest") for a in release["assets"] if a.get("name") == name]
        if len(digests) != 1 or not re.fullmatch(r"sha256:[0-9a-f]{64}", digests[0] or ""):
            sys.exit(f"Missing, ambiguous or malformed browser digest for {name}")
        result["browser"][arch] = digests[0][7:]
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
    manifest = CONFIG.read_text()
    app = single(r'^version: "([^"]+)"$', manifest)
    if single(r"^image:(.*)$", manifest) != f' "{IMAGE}"':
        sys.exit("Expected the public multi-platform image without a tag")
    row = single(r"^\| Orca server \| `stablyai/orca` \| `([^`]+)` \|$", VERSIONS.read_text())
    if row != current or not re.fullmatch(re.escape(current) + r"-[1-9][0-9]*", app):
        sys.exit("Inconsistent Dockerfile, config.yaml or VERSIONS.md")
    verify_checksums(current)
    for arch in ("amd64", "arm64"):
        single(rf"^ +--arg browser_{arch} ([0-9a-f]{{64}}) ", docker)
    return current, app


def generated(current, app, latest, checksums, read):
    """Render the five candidate files from the checkout or a parent commit."""
    new = f"{latest}-1"
    versions = read(VERSIONS).replace(f"`stablyai/orca` | `{current}`", f"`stablyai/orca` | `{latest}`")
    notes = read(CHANGELOG)
    if not notes.startswith("# Changelog\n") or f"\n## {new}\n" in notes:
        sys.exit("Invalid changelog or duplicate release")
    entry = f"\n## {new}\n\n- Update to [Orca {latest}](https://github.com/stablyai/orca/releases/tag/v{latest}).\n"
    notes = notes.replace("# Changelog\n", "# Changelog\n" + entry, 1)
    server = {key: checksums[key] for key in ("version", *ARCHES)}
    manifest = read(CONFIG).replace(f'version: "{app}"', f'version: "{new}"', 1)
    docker = read(DOCKERFILE).replace(f"ARG ORCA_VERSION={current}", f"ARG ORCA_VERSION={latest}", 1)
    for arch, digest in checksums["browser"].items():
        docker = re.sub(rf"(--arg browser_{arch} )[0-9a-f]{{64}}", r"\g<1>" + digest, docker)
    return {CHANGELOG: notes, CHECKSUMS: json.dumps(server, indent=2) + "\n",
            VERSIONS: versions, CONFIG: manifest, DOCKERFILE: docker}


def apply(current: str, app: str, latest: str, checksums: dict) -> None:
    for path, data in generated(current, app, latest, checksums, pathlib.Path.read_text).items():
        path.write_text(data)
    new = f"{latest}-1"
    if pins() != (latest, new):
        sys.exit("Failed to update all pins")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true", help="Check local pins without network access")
    mode.add_argument("--app-version", action="store_true", help="Verify local pins and print only the app version")
    parser.add_argument("--expected-checksums", help="Require the exact JSON checksums used for smoke tests")
    args = parser.parse_args()
    if args.expected_checksums is not None and not args.apply:
        parser.error("--expected-checksums requires --apply")
    current, app = pins()
    tag = TARGET.read_text().removesuffix("\n")
    if not re.fullmatch("v" + VERSION, tag):
        sys.exit("Expected a stable Orca release tag in .github/orca-version")
    latest = tag.removeprefix("v")
    if tuple(map(int, latest.split("."))) < tuple(map(int, current.split("."))):
        sys.exit("Refusing to downgrade the Orca release")
    if args.verify or args.app_version:
        print(app if args.app_version else f"version={app}\norca={current}")
        return
    if latest == current:
        if args.apply:
            sys.exit("Refusing to reset the current app revision")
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
