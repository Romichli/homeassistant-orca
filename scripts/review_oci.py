"""Bind a native Docker smoke test to an OCI export and its BuildKit SBOM."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile

from scripts.collect_sources import sha256


def check_coverage(inventory, sbom):
    """Reconcile the independent scan with dpkg, installed JS metadata and HA CLI notices."""
    app = Path(__file__).resolve().parents[1] / "orca_ade"
    expected = {(p["name"], p["version"]) for p in inventory["javascript"]}
    expected.add(("node", inventory["node"].removeprefix("v")))
    for row in inventory["debian"]:
        binary, version, _, _ = row.split("\t")
        expected.add((binary.split(":")[0], version))
    notices = (app / "licenses/README.md").read_text()
    modules = re.findall(r"^\| ([^ |]+/[^ |]+) \| (v[\d.]+) \|", notices, re.M)
    if not modules:
        raise ValueError("Missing HA CLI module notices")
    expected.update(modules)
    go = re.search(r"^\| Go runtime and standard library \| ([\d.]+) \|", notices, re.M)
    expected.add(("stdlib", "go" + go[1]))
    actual = {(p["name"], p.get("versionInfo", "")) for p in sbom["packages"]}
    if expected - actual:
        raise ValueError(f"Missing from SPDX inventory: {sorted(expected - actual)}")
    # Debian's gh and the HA CLI also contribute Go executable records.
    return sorted(actual - expected)


def layer_packages(archive, layers):
    """Include packages that later apt operations may have replaced or removed."""
    rows = set()
    for desc in layers:
        digest = desc["digest"]
        if not re.fullmatch("sha256:[a-f0-9]{64}", digest):
            raise ValueError("Invalid layer digest")
        blob = "blobs/sha256/" + digest[7:]
        # OCI blobs are seekable. Use tarfile's buffered decompressor for large package layers.
        with archive.extractfile(blob) as stream, tarfile.open(fileobj=stream, mode="r:*") as layer:
            for entry in layer:
                if entry.name.removeprefix("./") != "var/lib/dpkg/status" or not entry.isfile():
                    continue
                status = layer.extractfile(entry).read().decode()
                for block in status.strip().split("\n\n"):
                    fields = dict(re.findall(r"^([A-Za-z-]+): (.+)$", block, re.M))
                    if fields.get("Status") != "install ok installed":
                        continue
                    name, version = fields["Package"], fields["Version"]
                    source, _, revision = fields.get("Source", name).partition(" ")
                    if revision and not re.fullmatch(r"\([^)]+\)", revision):
                        raise ValueError("Unexpected dpkg source version")
                    rows.add("\t".join((name, version, source, revision[1:-1] or version)))
    if not rows:
        raise ValueError("No dpkg inventory found in image layers")
    return rows


def docker_config(path):
    # The daemon's local image ID may represent a manifest instead of the config.
    with tarfile.open(path) as saved:
        entry, = json.load(saved.extractfile("manifest.json"))
        raw = saved.extractfile(entry["Config"]).read()
        return "sha256:" + hashlib.sha256(raw).hexdigest()


def select_image(archive, arch, config_id):
    def read(desc):
        digest = desc["digest"]
        if not re.fullmatch("sha256:[a-f0-9]{64}", digest):
            raise ValueError("Invalid OCI descriptor")
        data = archive.extractfile("blobs/sha256/" + digest[7:]).read()
        if len(data) != desc["size"] or hashlib.sha256(data).hexdigest() != digest[7:]:
            raise ValueError("Damaged OCI descriptor")
        return json.loads(data)

    root, = json.load(archive.extractfile("index.json"))["manifests"]
    descriptors = read(root)["manifests"]
    if len(descriptors) != 2:
        raise ValueError("Expected one native manifest and one attestation manifest")
    image, = [d for d in descriptors if d["platform"]["os"] == "linux"
              and d["platform"]["architecture"] == arch]
    attestation, = [d for d in descriptors if d != image]
    annotations = attestation["annotations"]
    if (annotations["vnd.docker.reference.type"] != "attestation-manifest"
            or annotations["vnd.docker.reference.digest"] != image["digest"]):
        raise ValueError("Attestation targets a different image")
    manifest = read(image)
    config = manifest["config"]
    if config["digest"] != config_id or read(config)["architecture"] != arch:
        raise ValueError(f"Docker config {config_id} differs from {arch} OCI config {config['digest']}")
    sbom, = [read(layer) for layer in read(attestation)["layers"]
             if layer["annotations"].get("in-toto.io/predicate-type") == "https://spdx.dev/Document"]
    if (not sbom["predicate"]["packages"] or
            not any(s["digest"].get("sha256") == image["digest"][7:] for s in sbom["subject"])):
        raise ValueError("Unbound or empty SPDX inventory")
    return root["digest"], image["digest"], attestation["digest"], sbom["predicate"], manifest["layers"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("arch", choices=("amd64", "arm64"))
    parser.add_argument("docker_id")
    parser.add_argument("saved", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    config = docker_config(args.saved)
    with tarfile.open(args.archive) as tar:
        root, image, attestation, sbom, layers = select_image(tar, args.arch, config)
        history = layer_packages(tar, layers)
    report = args.report
    inventory = json.loads((report / "inventory.json").read_text())
    additional = check_coverage(inventory, sbom)
    (report / "debian.tsv").write_text("\n".join(sorted(history.union(inventory["debian"]))) + "\n")
    (report / "sbom.spdx.json").write_text(json.dumps(sbom, indent=2) + "\n")
    metadata = dict(arch=args.arch, commit=args.commit, config=config, image=image, index=root,
                    docker_id=args.docker_id, attestation=attestation, additional_packages=additional,
                    archive_sha256=sha256(args.archive), inventory_sha256=sha256(report / "inventory.json"),
                    sbom_sha256=sha256(report / "sbom.spdx.json"), debian_sha256=sha256(report / "debian.tsv"))
    (report / "image.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    print(f"Verified {args.arch} manifest {image} with {len(sbom['packages'])} SPDX entries")


if __name__ == "__main__":
    main()
