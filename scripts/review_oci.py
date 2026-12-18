"""Bind a native Docker smoke test to an OCI export and its BuildKit SBOM."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile

from collect_sources import sha256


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
    config = read(image)["config"]
    if config["digest"] != config_id or read(config)["architecture"] != arch:
        raise ValueError("The tested Docker image differs from the OCI export")
    sbom, = [read(layer) for layer in read(attestation)["layers"]
             if layer["annotations"].get("in-toto.io/predicate-type") == "https://spdx.dev/Document"]
    if (not sbom["predicate"]["packages"] or
            not any(s["digest"].get("sha256") == image["digest"][7:] for s in sbom["subject"])):
        raise ValueError("Unbound or empty SPDX inventory")
    return root["digest"], image["digest"], sbom["predicate"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("arch", choices=("amd64", "arm64"))
    parser.add_argument("config")
    parser.add_argument("commit")
    args = parser.parse_args()
    with tarfile.open(args.archive) as tar:
        root, image, sbom = select_image(tar, args.arch, args.config)
    report = args.report
    inventory = json.loads((report / "inventory.json").read_text())
    (report / "debian.tsv").write_text("\n".join(inventory["debian"]) + "\n")
    (report / "sbom.spdx.json").write_text(json.dumps(sbom, indent=2) + "\n")
    metadata = dict(arch=args.arch, commit=args.commit, config=args.config, image=image, index=root,
                    archive_sha256=sha256(args.archive), inventory_sha256=sha256(report / "inventory.json"),
                    sbom_sha256=sha256(report / "sbom.spdx.json"), debian_sha256=sha256(report / "debian.tsv"))
    (report / "image.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    print(f"Verified {args.arch} manifest {image} with {len(sbom['packages'])} SPDX entries")


if __name__ == "__main__":
    main()
