"""Run inside a fresh, offline candidate container and report license evidence."""
import hashlib
import json
from pathlib import Path
import subprocess

DOC = Path("/usr/share/doc/orca-ade")
NPM = Path("/usr/local/lib/node_modules/npm")
# Packages with the attribution supplied in the wrapper's notice directory.
SUPPLEMENT = {
    "@npmcli/agent": ("4.0.2", "ISC", "npm-agent-ISC"),
    "@sigstore/verify": ("3.1.1", "Apache-2.0", "Apache-2.0"),
    "spdx-license-ids": ("3.0.23", "CC0-1.0", "README.md"),
    "spdx-exceptions": ("2.5.0", "CC-BY-3.0", "README.md"),
}


def checksum(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing notice or empty file: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def js_package(path, index):
    pkg = json.loads((path / "package.json").read_text())
    name, version = pkg["name"], pkg["version"]
    license_id = pkg.get("license") or pkg.get("licenses")
    if not license_id:
        raise ValueError(f"Unknown license for {name} {version}")
    notices = [p for p in path.iterdir() if p.is_file() and
               p.name.lower().startswith(("licen", "copying", "copyright", "notice"))]
    if not notices:
        expected = SUPPLEMENT.get(name)
        if not expected or expected[:2] != (version, license_id) or f"{name} {version}]" not in index:
            raise ValueError(f"Review missing notice for {name} {version}")
        notices = [DOC / expected[2]]
    return dict(name=name, version=version, license=license_id, path=str(path),
                notices={str(p): checksum(p) for p in notices})


def inventory():
    fmt = "\\t".join("${" + field + "}" for field in
                      ("db:Status-Status", "binary:Package", "Version", "source:Package", "source:Version"))
    rows = subprocess.check_output(["dpkg-query", "-W", "-f=" + fmt + "\\n"], text=True)
    debian = [line.split("\t", 1)[1] for line in rows.splitlines() if line.startswith("installed\t")]
    if not debian or sorted(debian) != sorted((DOC / "debian-packages.tsv").read_text().splitlines()):
        raise ValueError("Installed Debian packages differ from the build inventory")
    notices = [Path("/usr/share/doc") / line.split("\t")[0].split(":")[0] / "copyright" for line in debian]
    notices += [p for p in DOC.iterdir() if p.is_file()]
    notices += [Path("/usr/local/LICENSE"), DOC / "docker-node-LICENSE", DOC / "npm-agent-ISC"]
    notices += [Path("/usr/share/common-licenses") / name for name in ("GPL-2", "GPL-3", "LGPL-2.1")]
    yarn, = Path("/opt").glob("yarn-v*")
    paths = [NPM, NPM.parent / "corepack", yarn]
    for meta in sorted((NPM / "node_modules").rglob("package.json")):
        parent = meta.parent.parent
        if parent.name == "node_modules" or (parent.name.startswith("@") and parent.parent.name == "node_modules"):
            paths.append(meta.parent)
    if len(paths) == 3:
        raise ValueError("No npm dependencies found")
    index = (DOC / "README.md").read_text()
    return dict(node=subprocess.check_output(["node", "--version"], text=True).strip(),
                entrypoint=checksum(Path("/usr/local/bin/docker-entrypoint.sh")),
                ha_cli=checksum(Path("/usr/local/bin/ha")),
                notices={str(p): checksum(p) for p in notices},
                javascript=[js_package(path, index) for path in paths], debian=debian)


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2, sort_keys=True))
