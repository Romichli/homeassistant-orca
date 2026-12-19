"""Run inside a fresh, offline candidate container and report license evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

DOC = Path("/usr/share/doc/orca-ade")
NPM = Path("/usr/local/lib/node_modules/npm")
# Review the complete upstream distributions and bundled credits together.
# See RELEASING.md before changing these pins.
REVIEWED_BUNDLES = {
    "corepack": ("0.37.0", "7ab2f15b1c1f54b9a8c0a2cb2f1fc8770e6d8853ad233e63e74f821e7fef724d"),
    "yarn": ("1.22.22", "2477a8028e08395c73aed4a3430b29f576119023319408601ac7bbc93aabbf9b"),
}
REVIEWED_NOTICES = {
    "javascript-notices.txt": "960b11ee260f1c3182dd277be325b9febc28a2aa77788fb25365e0a4fbda8a21",
    "Apache-2.0": "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
}
# Packages with the attribution supplied in the wrapper's notice directory.
SUPPLEMENT = {
    "@npmcli/agent": ("4.0.2", "ISC", "npm-agent-ISC"),
    "@sigstore/verify": ("3.1.1", "Apache-2.0", "Apache-2.0"),
    "spdx-license-ids": ("3.0.23", "CC0-1.0", "README.md"),
    "spdx-exceptions": ("2.5.0", "CC-BY-3.0", "README.md"),
}


def checksum(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty file: {path}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bundle_files(directory):
    """Include new files, shims and upstream notices even at the same version."""
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"Expected a bundle directory: {directory}")
    files = {}
    for path in directory.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink in bundle: {path}")
        if not path.is_dir():
            files[path.relative_to(directory).as_posix()] = checksum(path)
    return files


def verify_notices(directory):
    for name, expected in REVIEWED_NOTICES.items():
        path = directory / name
        if path.is_symlink() or checksum(path) != expected:
            raise ValueError(f"Review changed JavaScript license notice: {name}")


def verify_bundles(corepack, yarn):
    verify_notices(DOC)
    evidence = {}
    for name, directory in (("corepack", corepack), ("yarn", yarn)):
        version, expected = REVIEWED_BUNDLES[name]
        files = bundle_files(directory)
        metadata = json.loads((directory / "package.json").read_bytes())
        digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
        if metadata["name"] != name or metadata["version"] != version or digest != expected:
            raise ValueError(f"Unreviewed {name} distribution. Review bundled licenses per RELEASING.md")
        evidence[name] = dict(version=version, sha256=digest, files=files)
    return evidence


def bundle_paths():
    yarn = list(Path("/opt").glob("yarn-v*"))
    if len(yarn) != 1:
        raise ValueError("Expected exactly one Yarn distribution")
    return NPM.parent / "corepack", yarn[0]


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
    corepack, yarn = bundle_paths()
    bundles = verify_bundles(corepack, yarn)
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
    paths = [NPM, corepack, yarn]
    for meta in sorted((NPM / "node_modules").rglob("package.json")):
        parent = meta.parent.parent
        if parent.name == "node_modules" or (parent.name.startswith("@") and parent.parent.name == "node_modules"):
            paths.append(meta.parent)
    if len(paths) == 3:
        raise ValueError("No npm dependencies found")
    index = (DOC / "README.md").read_text()
    return dict(bundles=bundles, node=subprocess.check_output(["node", "--version"], text=True).strip(),
                entrypoint=checksum(Path("/usr/local/bin/docker-entrypoint.sh")),
                ha_cli=checksum(Path("/usr/local/bin/ha")),
                notices={str(p): checksum(p) for p in notices},
                javascript=[js_package(path, index) for path in paths], debian=debian)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundles-only", action="store_true")
    if parser.parse_args().bundles_only:
        verify_bundles(*bundle_paths())
        print("Verified Corepack, Yarn and bundled JavaScript notices")
    else:
        print(json.dumps(inventory(), indent=2, sort_keys=True))
